"""Exercise the real yt-dlp + FFmpeg pipeline with generated local media.

Network extractors are intentionally replaced with a controlled media manifest.
This verifies conversion and cutting, not current platform availability.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch
import app

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

@unittest.skipUnless(app.ffmpeg_dir(), 'FFmpeg/FFprobe must be installed first')
class MediaPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.ffmpeg = str(Path(app.ffmpeg_dir()) / ('ffmpeg.exe' if app.sys.platform == 'win32' else 'ffmpeg'))
        cls.ffprobe = str(Path(app.ffmpeg_dir()) / ('ffprobe.exe' if app.sys.platform == 'win32' else 'ffprobe'))
        subprocess.run([cls.ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=25','-f','lavfi','-i','sine=frequency=440:sample_rate=44100','-t','6','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(cls.root/'source.mp4')],check=True,creationflags=app.CREATE_FLAGS)
        cls.server = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietHandler,directory=str(cls.root)))
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        info = dict(id='fixture',title='日本語 — café',extractor='generic',extractor_key='Generic',webpage_url='http://127.0.0.1',duration=6,formats=[dict(format_id='fixture',url=f'http://127.0.0.1:{cls.server.server_port}/source.mp4',ext='mp4',vcodec='h264',acodec='aac',height=180,width=320)])
        cls.manifest = cls.root/'info.json'
        cls.manifest.write_text(json.dumps(info),encoding='utf-8')
        subprocess.run([cls.ffmpeg,'-hide_banner','-loglevel','error','-i',str(cls.root/'source.mp4'),'-an','-c:v','copy','-movflags','+faststart',str(cls.root/'silent.mp4')],check=True,creationflags=app.CREATE_FLAGS)
        info['formats'][0].update(url=f'http://127.0.0.1:{cls.server.server_port}/silent.mp4',acodec='none',height=None,width=None)
        cls.silent_manifest=cls.root/'silent.json'
        cls.silent_manifest.write_text(json.dumps(info),encoding='utf-8')

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.temp.cleanup()

    def execute(self, mode, clip, audio_format='mp3', silent=False):
        job_id = uuid.uuid4().hex
        job = app.validate_options(dict(url='https://youtu.be/fixture',mode=mode,audio_format=audio_format,clip=clip,start='1',end='3'))
        app.jobs[job_id] = dict(id=job_id,**job,status='queued',title='Sample',message='',progress=None)
        original = app.download_command
        def local_command(job,folder):
            return original(job,folder)[:-2] + ['--load-info-json',str(self.silent_manifest if silent else self.manifest)]
        with patch.dict(app.os.environ, {'PYTHONIOENCODING': 'cp1252'}), patch.object(app,'inspect_media',return_value={'title':'日本語 — café','duration':6}),patch.object(app,'download_command',side_effect=local_command):
            app.run_job(job_id)
        result = app.jobs[job_id]
        detail = (app.DOWNLOADS/job_id/'download.log').read_text(encoding='utf-8') if (app.DOWNLOADS/job_id/'download.log').exists() else result['message']
        self.assertEqual(result['status'],'complete',detail[-5000:])
        file = app.DOWNLOADS/job_id/result['filename']
        self.assertIn('日本語 — café', file.name)
        probe = subprocess.run([self.ffprobe,'-v','error','-show_format','-show_streams','-of','json',str(file)],capture_output=True,text=True,check=True,creationflags=app.CREATE_FLAGS)
        media = json.loads(probe.stdout)
        duration = float(media['format']['duration'])
        self.assertAlmostEqual(duration,2 if clip else 6,delta=.25)
        kinds = [s['codec_type'] for s in media['streams']]
        self.assertEqual('audio' in kinds,not silent)
        self.assertEqual('video' in kinds,mode=='video')
        if mode == 'video':
            stream = next(s for s in media['streams'] if s['codec_type'] == 'video')
            self.assertEqual((stream['codec_name'], stream['pix_fmt']), ('h264', 'yuv420p'))
            self.assertEqual(stream['avg_frame_rate'], stream['r_frame_rate'])
            if not silent:
                audio = next(s for s in media['streams'] if s['codec_type'] == 'audio')
                self.assertEqual((audio['codec_name'], audio['sample_rate']), ('aac', '48000'))
        self.assertEqual(file.suffix,'.mp4' if mode=='video' else '.'+audio_format)

    def test_full_video(self): self.execute('video',False)
    def test_video_clip(self): self.execute('video',True)
    def test_mp3_audio_clip(self): self.execute('audio',True)
    def test_m4a_audio(self): self.execute('audio',False,'m4a')
    def test_wav_audio(self): self.execute('audio',False,'wav')
    def test_silent_video_unknown_resolution(self): self.execute('video',True,silent=True)

    def test_end_beyond_duration_fails(self):
        job_id = uuid.uuid4().hex
        options = app.validate_options(dict(url='https://youtu.be/fixture',clip=True,start='1',end='9'))
        app.jobs[job_id] = dict(id=job_id,**options,status='queued',title='Sample')
        with patch.object(app,'inspect_media',return_value={'title':'Generated sample','duration':6}): app.run_job(job_id)
        self.assertEqual(app.jobs[job_id]['status'],'failed')
        self.assertIn('exceeds',app.jobs[job_id]['message'])

if __name__ == '__main__': unittest.main()
