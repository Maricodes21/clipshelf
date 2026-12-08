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

class ValidationTests(unittest.TestCase):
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
        self.assertIn('--recode-video',cmd)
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
