"""Core behavior and local API boundary tests; no external requests."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

TEST_DIR = tempfile.TemporaryDirectory()
os.environ['CLIPSHELF_DATA'] = str(Path(TEST_DIR.name) / 'data')
os.environ['CLIPSHELF_DOWNLOADS'] = str(Path(TEST_DIR.name) / 'downloads')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from spotify import rank_matches

SPOTIFY_TRACK = 'https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT'
YOUTUBE_MATCH = 'https://www.youtube.com/watch?v=-aIiQj79b6Q'

class ValidationTests(unittest.TestCase):
    def test_spotify_tracks_are_canonicalized_and_ranked(self):
        self.assertEqual(app.validate_url(SPOTIFY_TRACK.replace('/track/', '/intl-en/track/') + '?si=share'), (SPOTIFY_TRACK, 'Spotify'))
        with self.assertRaises(ValueError):
            app.validate_url(SPOTIFY_TRACK.replace('/track/', '/playlist/'))
        track = dict(title='Sample Song', creator='The Artist', duration=200)
        def entry(video_id, title, channel, duration):
            return dict(id=video_id, title=title, channel=channel, duration=duration)
        results = rank_matches(track, [
            entry('aaaaaaaaaaa', 'The Artist - Sample Song', 'Other channel', 200),
            entry('bbbbbbbbbbb', 'Sample Song', 'The Artist - Topic', 200),
            entry('ccccccccccc', 'The Artist - Sample Song (Cover)', 'Other channel', 200),
            entry('ddddddddddd', 'Sample Song', 'Another Artist', 200),
            entry('eeeeeeeeeee', 'Sample Song', 'The Artist', 360),
        ])
        self.assertEqual([m['url'].split('=')[1] for m in results], ['bbbbbbbbbbb', 'aaaaaaaaaaa'])

    def test_supported_hosts_and_short_links(self):
        for url, expected in [('https://youtu.be/abc','YouTube'), ('https://m.youtube.com/shorts/abc','YouTube'), ('https://vm.tiktok.com/abc','TikTok'), ('https://www.instagram.com/reel/abc/','Instagram')]:
            self.assertEqual(app.validate_url(url)[1], expected)

    def test_rejects_malicious_or_non_video_links(self):
        for url in ['file:///etc/passwd','http://127.0.0.1/private','https://youtube.com.evil.example/watch?v=a','https://evil-youtube.com/watch?v=a','https://user:pass@youtube.com/a','https://youtube.com:9090/a','https://youtube.com/','--exec calc',None]:
            with self.subTest(url=url), self.assertRaises(ValueError): app.validate_url(url)

    def test_timestamps(self):
        self.assertEqual(app.timestamp('1:02:03.5'),3723.5)
        self.assertEqual(app.timestamp('75'),75)
        self.assertEqual(app.timestamp('01:15'),75)
        self.assertIsNone(app.timestamp(''))
        for value in ['-1','1:99','NaN','1:2:3:4','1.5:20','0; calc','999999999999999999']:
            with self.subTest(value=value), self.assertRaises(ValueError): app.timestamp(value)

    def test_clip_validation(self):
        body = dict(url='https://youtu.be/test',clip=True,start='01:15',end='01:45')
        result = app.validate_options(body)
        self.assertEqual((result['start'],result['end']),(75,105))
        for end in ['01:15','01:14','']:
            with self.assertRaises(ValueError): app.validate_options({**body,'end':end})

    def test_video_and_audio_clip_commands(self):
        video = app.validate_options(dict(url='https://youtu.be/test',clip=True,start='10',end='20'))
        cmd = app.download_command(video,Path(TEST_DIR.name))
        self.assertIn('*10.0-20.0',cmd)
        self.assertIn('--force-keyframes-at-cuts',cmd)
        self.assertEqual(cmd[-2:],['--',video['url']])
        self.assertIn('--merge-output-format',cmd)
        audio = app.download_command({**video,'mode':'audio','audio_format':'mp3'},Path(TEST_DIR.name))
        self.assertIn('-x',audio)
        self.assertEqual(audio[audio.index('--audio-format')+1],'mp3')

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.base = f'http://127.0.0.1:{app.PORT}'
        self.headers = {'X-ClipShelf-Token':app.TOKEN}

    def test_host_and_token_guards(self):
        self.assertEqual(self.client.get('/api/status',base_url='http://attacker.example').status_code,403)
        self.assertEqual(self.client.post('/api/jobs',base_url=self.base,json={}).status_code,403)
        self.assertEqual(self.client.get('/api/status',base_url=self.base).status_code,200)

    def test_spotify_download_uses_reviewed_source_and_retry_keeps_it(self):
        track = dict(title='Song', creator='Artist', duration=214, thumbnail=None)
        match = dict(url=YOUTUBE_MATCH, title='Song', creator='Artist', duration=214)
        payload = dict(url=SPOTIFY_TRACK, mode='video', clip=True, audio_format='m4a')
        def post(path, body):
            return self.client.post(path, base_url=self.base, headers=self.headers, json=body)
        with patch.object(app, 'read_track', return_value=track), patch.object(app, 'find_matches', return_value=[match]), patch.object(app.queue, 'submit'), patch.object(app, 'ffmpeg_dir', return_value='bin'):
            self.assertEqual(post('/api/inspect', {'url': SPOTIFY_TRACK}).json['matches'], [match])
            self.assertEqual(post('/api/jobs', payload).status_code, 400)
            self.assertEqual(post('/api/jobs', {**payload, 'source_url': 'https://youtu.be/unreviewed'}).status_code, 400)
            response = post('/api/jobs', {**payload, 'source_url': YOUTUBE_MATCH})
            self.assertEqual(response.status_code, 202)
            job = response.json
            self.assertEqual((job['mode'], job['clip'], job['audio_format']), ('audio', False, 'm4a'))
            self.assertEqual(app.download_command(job, Path(TEST_DIR.name))[-1], YOUTUBE_MATCH)
            post(f"/api/jobs/{job['id']}/cancel", {})
            app.spotify_matches.clear()
            retry = post('/api/jobs', {**payload, 'retry_id': job['id']})
            self.assertEqual(retry.status_code, 202)
            self.assertEqual(retry.json['source_url'], YOUTUBE_MATCH)

    def test_metadata_and_error(self):
        with patch.object(app,'inspect_media',return_value={'title':'Sample','duration':20}):
            response = self.client.post('/api/inspect',base_url=self.base,headers=self.headers,json={'url':'https://youtu.be/test'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['title'],'Sample')
        with patch.object(app,'inspect_media',side_effect=ValueError('Platform refused this link')):
            response = self.client.post('/api/inspect',base_url=self.base,headers=self.headers,json={'url':'https://youtu.be/test'})
            self.assertEqual(response.status_code,400)

    def test_job_creation_cancel_and_validation(self):
        with patch.object(app.queue,'submit'),patch.object(app,'ffmpeg_dir',return_value='bin'):
            response = self.client.post('/api/jobs',base_url=self.base,headers=self.headers,json={'url':'https://youtu.be/test'})
            self.assertEqual(response.status_code,202)
            job_id = response.json['id']
            self.client.post(f'/api/jobs/{job_id}/cancel',base_url=self.base,headers=self.headers,json={})
            self.assertEqual(app.jobs[job_id]['status'],'cancelled')
            response = self.client.post('/api/jobs',base_url=self.base,headers=self.headers,json={'url':'https://youtu.be/test','clip':True,'start':'10','end':'5'})
            self.assertEqual(response.status_code,400)
            response = self.client.post('/api/jobs',base_url=self.base,headers=self.headers,json=[])
            self.assertEqual(response.status_code,400)

    def test_file_serving_and_missing_file(self):
        job_id = 'testfile'
        folder = app.DOWNLOADS / job_id
        folder.mkdir(exist_ok=True)
        (folder / 'sample.mp3').write_bytes(b'test audio')
        app.jobs[job_id] = dict(status='complete',filename='sample.mp3')
        response = self.client.get(f'/api/jobs/{job_id}/file',base_url=self.base)
        self.assertEqual(response.status_code,200)
        self.assertIn('attachment',response.headers['Content-Disposition'])
        response.close()
        (folder / 'sample.mp3').unlink()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}/file',base_url=self.base).status_code,404)

    def test_active_process_cancellation(self):
        job_id = 'canceltest'
        options = app.validate_options({'url':'https://youtu.be/test'})
        app.jobs[job_id] = dict(id=job_id,**options,status='queued',title='Test',progress=None)
        command = [sys.executable,'-u','-c','import time; print("CLIPSHELF_PROGRESS:1%"); time.sleep(30)']
        with patch.object(app,'inspect_media',return_value={'title':'Test','duration':30}),patch.object(app,'download_command',return_value=command):
            worker = threading.Thread(target=app.run_job,args=(job_id,))
            worker.start()
            deadline = time.monotonic() + 5
            while job_id not in app.processes and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertIn(job_id,app.processes)
            proc = app.processes[job_id]
            response = self.client.post(f'/api/jobs/{job_id}/cancel',base_url=self.base,headers=self.headers,json={})
            self.assertEqual(response.status_code,200)
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(app.jobs[job_id]['status'],'cancelled')
            self.assertIsNotNone(proc.poll())

if __name__ == '__main__':
    unittest.main()
