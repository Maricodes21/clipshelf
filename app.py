"""ClipShelf: a loopback-only media downloader with a bounded job queue."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import atexit
import copy
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser

from flask import Flask, abort, jsonify, request, send_file
from spotify import find_matches, read_track

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('CLIPSHELF_DATA', ROOT / 'data'))
DOWNLOADS = Path(os.environ.get('CLIPSHELF_DOWNLOADS', ROOT / 'downloads')).resolve()
DATA.mkdir(parents=True, exist_ok=True)
DOWNLOADS.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get('CLIPSHELF_PORT', '8765'))
TOKEN = secrets.token_urlsafe(32)
app = Flask(__name__, static_folder='static')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024
lock = threading.RLock()
queue = ThreadPoolExecutor(max_workers=1, thread_name_prefix='download')
probes = threading.BoundedSemaphore(2)
jobs = {}
processes = {}
metadata_cache = {}
spotify_matches = {}
TERMINAL = {'complete', 'failed', 'cancelled'}
CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0

def save_jobs():
    with lock:
        temp = DATA / 'history.tmp'
        temp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(DATA / 'history.json')

def load_jobs():
    global jobs
    try:
        jobs = json.loads((DATA / 'history.json').read_text(encoding='utf-8'))
        for job in jobs.values():
            if job['status'] not in TERMINAL:
                job.update(status='failed', message='App closed before this download finished. Try again.')
    except (OSError, ValueError, TypeError, KeyError):
        jobs = {}

load_jobs()

def validate_url(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError('Paste a valid video link.')
    parts = urlsplit(value.strip())
    host = (parts.hostname or '').lower()
    if parts.scheme not in ('https', 'http') or parts.username or parts.password or parts.port not in (None, 80, 443):
        raise ValueError('Use an http or https video link.')
    if host == 'open.spotify.com':
        match = re.fullmatch(r'/(?:intl-[a-zA-Z-]+/)?track/([A-Za-z0-9]{22})/?', parts.path)
        if not match:
            raise ValueError('Paste a Spotify song link using Share → Copy song link.')
        return f'https://open.spotify.com/track/{match[1]}', 'Spotify'
    platforms = {'youtube.com': 'YouTube', 'youtu.be': 'YouTube', 'tiktok.com': 'TikTok', 'instagram.com': 'Instagram'}
    for domain, label in platforms.items():
        if host == domain or host.endswith('.' + domain):
            if not parts.path or parts.path == '/':
                raise ValueError('Paste a link to an individual video, reel, or post.')
            return urlunsplit(('https', parts.netloc, parts.path, parts.query, '')), label
    raise ValueError('Paste a YouTube, TikTok, Instagram, or Spotify link.')

def timestamp(value):
    if value is None or str(value).strip() == '':
        return None
    value = str(value).strip()
    if not re.fullmatch(r'\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?', value):
        raise ValueError('Use seconds, MM:SS, or HH:MM:SS for timestamps.')
    parts = [float(p) for p in value.split(':')]
    if len(parts) > 1 and any(p >= 60 for p in parts[1:]):
        raise ValueError('Minutes and seconds after a colon must be below 60.')
    result = 0
    for part in parts:
        result = result * 60 + part
    if not math.isfinite(result) or result > 604800:
        raise ValueError('Timestamp is too large.')
    return result

def validate_options(body):
    url, platform = validate_url(body.get('url'))
    mode = body.get('mode', 'video')
    quality = str(body.get('quality', '1080'))
    audio_format = body.get('audio_format', 'mp3')
    if mode not in ('video', 'audio') or quality not in ('720', '1080', '2160', 'best') or audio_format not in ('mp3', 'm4a', 'wav'):
        raise ValueError('Choose one of the available output formats and qualities.')
    clip = body.get('clip', False)
    if not isinstance(clip, bool):
        raise ValueError('Invalid clip selection.')
    if platform == 'Spotify':
        mode, clip = 'audio', False
    start = timestamp(body.get('start')) if clip else None
    end = timestamp(body.get('end')) if clip else None
    if clip:
        start = start or 0
        if end is None or end <= start:
            raise ValueError('Set an end timestamp later than the start timestamp.')
    return dict(url=url, platform=platform, mode=mode, quality=quality, audio_format=audio_format, start=start, end=end, clip=clip)

def ffmpeg_dir():
    configured = os.environ.get('CLIPSHELF_FFMPEG')
    if configured:
        suffix = '.exe' if sys.platform == 'win32' else ''
        if all((Path(configured) / (name + suffix)).is_file() for name in ('ffmpeg', 'ffprobe')):
            return configured
    local = ROOT / 'bin'
    if (local / 'ffmpeg.exe').exists() and (local / 'ffprobe.exe').exists():
        return str(local)
    return str(Path(shutil.which('ffmpeg')).parent) if shutil.which('ffmpeg') and shutil.which('ffprobe') else None

def base_command():
    cmd = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--encoding', 'utf-8', '--no-playlist', '--no-colors', '--no-warnings', '--socket-timeout', '25', '--retries', '3', '--fragment-retries', '3']
    if shutil.which('node'):
        cmd += ['--js-runtimes', 'node']
    if ffmpeg_dir():
        cmd += ['--ffmpeg-location', ffmpeg_dir()]
    return cmd

def nice_error(raw):
    lower = raw.lower()
    if any(s in lower for s in ('sign in', 'login', 'log in', 'cookies', 'private', 'not a bot')):
        return 'This link requires sign-in or is restricted by the platform. Try a publicly accessible video. ClipShelf does not import your browser login.'
    if '429' in lower or 'too many requests' in lower:
        return 'The platform is limiting requests. Wait a few minutes and try again.'
    if '403' in lower:
        return 'The platform refused this download. Run Update ClipShelf, then try again or use another public link.'
    if 'unsupported url' in lower:
        return 'This link type is not supported. Use a direct video, reel, or post link.'
    if 'timed out' in lower or 'timeout' in lower:
        return 'The platform took too long to respond. Check your connection and try again.'
    lines = [line for line in raw.splitlines() if 'ERROR:' in line]
    return lines[-1][-700:] if lines else 'Download failed. Check the job’s download.log for details and try again.'

def inspect_media(url, job_id=None):
    with lock:
        cached = metadata_cache.get(url)
        if cached and time.monotonic() - cached[0] < 600:
            return cached[1]
    proc = subprocess.Popen(base_command() + ['--dump-single-json', '--skip-download', '--', url], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', creationflags=CREATE_FLAGS, start_new_session=sys.platform != 'win32')
    if job_id:
        with lock:
            processes[job_id] = proc
            if jobs[job_id]['status'] == 'cancelled':
                kill_process(proc)
    try:
        stdout, stderr = proc.communicate(timeout=100)
    except subprocess.TimeoutExpired:
        kill_process(proc)
        proc.communicate()
        raise ValueError('The platform took too long to respond. Try again.') from None
    finally:
        if job_id:
            with lock:
                processes.pop(job_id, None)
    if proc.returncode:
        raise ValueError(nice_error(stderr))
    try:
        info = json.loads(stdout)
    except ValueError:
        raise ValueError('The platform returned an unreadable response.') from None
    if info.get('_type') in ('playlist', 'multi_video') or info.get('entries') is not None:
        raise ValueError('Use a link to one video. Playlists and multi-item posts are not supported.')
    if info.get('is_live') or info.get('live_status') == 'is_live':
        raise ValueError('Live streams are not supported. Try the recorded video after the stream ends.')
    result = dict(title=info.get('title') or 'Untitled video', creator=info.get('uploader') or info.get('channel') or 'Unknown creator', duration=info.get('duration'), thumbnail=info.get('thumbnail'), id=info.get('id'))
    with lock:
        if len(metadata_cache) >= 64:
            metadata_cache.pop(next(iter(metadata_cache)))
        metadata_cache[url] = (time.monotonic(), result)
    return result

def download_command(job, folder):
    cmd = base_command() + ['--newline', '--no-quiet', '--progress', '--progress-delta', '0.5', '--no-simulate', '--windows-filenames', '--trim-filenames', '140', '-o', str(folder / '%(title).100s [%(id)s].%(ext)s'), '--print', 'after_move:CLIPSHELF_FILE:%(filepath)j', '--progress-template', 'download:CLIPSHELF_PROGRESS:%(progress._percent_str)s']
    if job['mode'] == 'audio':
        cmd += ['-f', 'bestaudio/best', '-x', '--audio-format', job['audio_format'], '--audio-quality', '192K']
    else:
        cap = '' if job['quality'] == 'best' else '[height<=?%s]' % job['quality']
        fmt = f'bv*{cap}[ext=mp4]+ba[ext=m4a]/b{cap}[ext=mp4]/bv*{cap}+ba/b{cap}/bv{cap}[ext=mp4]/bv{cap}'
        cmd += ['-f', fmt, '--merge-output-format', 'mkv']
    if job['clip']:
        cmd += ['--download-sections', f"*{job['start']}-{job['end']}", '--force-keyframes-at-cuts']
    return cmd + ['--', job.get('source_url') or job['url']]

def premiere_command(source, target):
    ffmpeg = Path(ffmpeg_dir()) / ('ffmpeg.exe' if sys.platform == 'win32' else 'ffmpeg')
    return [
        str(ffmpeg), '-nostdin', '-hide_banner', '-loglevel', 'error',
        '-i', str(source), '-map', '0:V:0', '-map', '0:a:0?',
        '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', '-fps_mode', 'cfr',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-profile:a', 'aac_low', '-b:a', '192k', '-ar', '48000', '-ac', '2',
        '-movflags', '+faststart', '-n', str(target),
    ]

def update_job(job_id, **fields):
    with lock:
        jobs[job_id].update(fields)
        save_jobs()

def kill_process(proc):
    if proc.poll() is not None:
        return
    if sys.platform == 'win32':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_FLAGS)
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

def run_job(job_id):
    folder = DOWNLOADS / job_id
    proc = None
    timer = None
    preserve_output = False
    timed_out = threading.Event()
    try:
        with lock:
            job = copy.deepcopy(jobs[job_id])
            if job['status'] == 'cancelled':
                return
            update_job(job_id, status='downloading', message='Connecting to the platform…', progress=None)
        folder.mkdir(exist_ok=True)
        info = inspect_media(job.get('source_url') or job['url'], job_id)
        with lock:
            if jobs[job_id]['status'] == 'cancelled':
                return
        if job['clip'] and info['duration'] is not None and job['end'] > info['duration']:
            raise ValueError(f"The end timestamp exceeds this video's length ({info['duration']:g} seconds).")
        update_job(job_id, title=job['title'] if job.get('source_url') else info['title'], message='Starting download…')
        proc = subprocess.Popen(download_command(job, folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=CREATE_FLAGS, start_new_session=sys.platform != 'win32')
        with lock:
            processes[job_id] = proc
            if jobs[job_id]['status'] == 'cancelled':
                kill_process(proc)
        def expire():
            timed_out.set()
            kill_process(proc)
        timer = threading.Timer(7200, expire)
        timer.daemon = True
        timer.start()
        final_path = None
        tail = []
        with (folder / 'download.log').open('w', encoding='utf-8') as log:
            for line in proc.stdout:
                log.write(line)
                tail.append(line)
                tail = tail[-35:]
                with lock:
                    if jobs[job_id]['status'] == 'cancelled':
                        continue
                    if line.startswith('CLIPSHELF_FILE:'):
                        try:
                            final_path = Path(json.loads(line.split(':', 1)[1])).resolve()
                        except (ValueError, TypeError, OSError):
                            final_path = None
                    elif line.startswith('CLIPSHELF_PROGRESS:'):
                        match = re.search(r'(\d+(?:\.\d+)?)%', line)
                        progress = min(100, float(match[1])) if match else None
                        jobs[job_id].update(progress=progress, message='Downloading clip…' if job['clip'] else 'Downloading media…')
                    elif any(s in line for s in ('[Merger]', '[ExtractAudio]', '[VideoConvertor]', '[Fixup')):
                        update_job(job_id, status='processing', message='Preparing your file…', progress=None)
        proc.stdout.close()
        code = proc.wait()
        with lock:
            if jobs[job_id]['status'] == 'cancelled':
                return
            if timed_out.is_set():
                raise ValueError('Download exceeded the two-hour limit. Try a shorter clip.')
            if code:
                raise ValueError(nice_error(''.join(tail)))
            preserve_output = True
            if final_path is None or not final_path.is_relative_to(folder.resolve()) or not final_path.is_file():
                raise ValueError('The download finished, but ClipShelf could not locate the file. Check this job’s folder under Downloads.')
            if job['mode'] == 'video':
                update_job(job_id, status='processing', message='Encoding a Premiere-compatible MP4…', progress=None)
        if job['mode'] == 'video':
            temporary = final_path.with_name(f'{uuid.uuid4().hex}.encoding.mp4')
            target = final_path.with_suffix('.mp4')
            try:
                with lock:
                    if jobs[job_id]['status'] == 'cancelled':
                        return
                    proc = subprocess.Popen(premiere_command(final_path, temporary), stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                            encoding='utf-8', errors='replace', creationflags=CREATE_FLAGS,
                                            start_new_session=sys.platform != 'win32')
                    processes[job_id] = proc
                    if timed_out.is_set():
                        kill_process(proc)
                _, errors = proc.communicate()
                with lock:
                    if jobs[job_id]['status'] == 'cancelled':
                        return
                    if timed_out.is_set():
                        raise ValueError('The download and conversion exceeded the two-hour limit. Try a shorter clip.')
                    if proc.returncode or not temporary.is_file():
                        with (folder / 'download.log').open('a', encoding='utf-8') as log:
                            log.write(errors)
                        raise ValueError('Could not encode the Premiere-compatible MP4. The source file is in the job folder.')
                    temporary.replace(target)
                    if final_path != target:
                        final_path.unlink(missing_ok=True)
                    final_path = target
            finally:
                temporary.unlink(missing_ok=True)
        with lock:
            if jobs[job_id]['status'] == 'cancelled':
                return
            update_job(job_id, status='complete', message='Ready to save', progress=100, filename=final_path.name, size=final_path.stat().st_size)
    except Exception as exc:
        with lock:
            if jobs[job_id]['status'] != 'cancelled':
                update_job(job_id, status='failed', message=str(exc)[:800], progress=None)
    finally:
        if timer:
            timer.cancel()
        if proc is not None and proc.stdout is not None:
            proc.stdout.close()
        with lock:
            processes.pop(job_id, None)
            status = jobs[job_id]['status']
        if status in ('failed', 'cancelled') and not preserve_output and folder.exists():
            # Each job owns only its UUID-named directory under DOWNLOADS.
            for path in folder.iterdir():
                if path.is_file() and path.name != 'download.log':
                    try:
                        path.unlink()
                    except OSError:
                        pass

@app.before_request
def protect_local_app():
    if request.host not in (f'127.0.0.1:{PORT}', f'localhost:{PORT}'):
        abort(403)
    if request.method != 'GET' and not secrets.compare_digest(request.headers.get('X-ClipShelf-Token', ''), TOKEN):
        abort(403)

@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' https: data:; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def http_error(error):
    return jsonify(error=error.description), error.code

@app.get('/')
def index():
    return app.send_static_file('index.html')

@app.get('/api/status')
def status():
    import yt_dlp.version
    return jsonify(token=TOKEN, ready=bool(ffmpeg_dir()), version=yt_dlp.version.__version__, folder=str(DOWNLOADS), js_runtime=bool(shutil.which('node') or shutil.which('deno')))

@app.post('/api/inspect')
def inspect_route():
    if not probes.acquire(blocking=False):
        return jsonify(error='Already checking two links. Please wait a moment.'), 429
    try:
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError('Send a video link.')
        url, platform = validate_url(body.get('url'))
        if platform == 'Spotify':
            info = read_track(url)
            try:
                info['matches'] = find_matches(info, base_command(), CREATE_FLAGS)
            except ValueError as exc:
                info.update(matches=[], match_error=str(exc))
            with lock:
                if len(spotify_matches) >= 64:
                    spotify_matches.pop(next(iter(spotify_matches)))
                spotify_matches[url] = (time.monotonic(), info)
        else:
            info = inspect_media(url)
        return jsonify(**info, url=url, platform=platform)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    finally:
        probes.release()

@app.get('/api/jobs')
def list_jobs():
    with lock:
        return jsonify(list(reversed(list(jobs.values()))))

@app.post('/api/jobs')
def create_job():
    try:
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError('Send valid download options.')
        options = validate_options(body)
        if not ffmpeg_dir():
            raise ValueError('FFmpeg is missing. Close the app and run Start ClipShelf again.')
        with lock:
            if sum(j['status'] not in TERMINAL for j in jobs.values()) >= 20:
                return jsonify(error='The queue is full. Wait for a download to finish.'), 429
            job_id = uuid.uuid4().hex
            title = str(body.get('title') or options['platform'] + ' download')[:300]
            if options['platform'] == 'Spotify':
                retry_id = body.get('retry_id')
                previous = jobs.get(retry_id) if isinstance(retry_id, str) else None
                if previous and previous['status'] in ('failed', 'cancelled') and previous['url'] == options['url'] and previous.get('source_url'):
                    options['source_url'] = previous['source_url']
                    title = previous['title']
                else:
                    cached = spotify_matches.get(options['url'])
                    source = body.get('source_url')
                    if not cached or time.monotonic() - cached[0] > 600 or not any(source == item['url'] for item in cached[1]['matches']):
                        raise ValueError('Check the Spotify link and choose a YouTube match before downloading.')
                    options['source_url'] = source
                    title = f"{cached[1]['creator']} — {cached[1]['title']}"[:300]
            job = dict(id=job_id, **options, title=title, status='queued', message='Waiting in queue…', progress=None, created=datetime.now(timezone.utc).isoformat())
            jobs[job_id] = job
            save_jobs()
            queue.submit(run_job, job_id)
            return jsonify(job), 202
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

@app.post('/api/jobs/<job_id>/cancel')
def cancel_job(job_id):
    with lock:
        if job_id not in jobs:
            abort(404)
        if jobs[job_id]['status'] not in TERMINAL:
            update_job(job_id, status='cancelled', message='Download cancelled', progress=None)
            proc = processes.get(job_id)
            if proc:
                kill_process(proc)
    return jsonify(ok=True)

@app.get('/api/jobs/<job_id>/file')
def get_file(job_id):
    with lock:
        job = jobs.get(job_id)
        if not job or job['status'] != 'complete':
            abort(404)
        path = (DOWNLOADS / job_id / job['filename']).resolve()
        if not path.is_relative_to(DOWNLOADS / job_id) or not path.is_file():
            abort(404, 'This file has been moved or deleted from the downloads folder.')
    return send_file(path, as_attachment=True, download_name=path.name)

def shutdown():
    with lock:
        for job in jobs.values():
            if job['status'] not in TERMINAL:
                job.update(status='cancelled', message='App closed. Use Try again to restart this download.', progress=None)
        save_jobs()
        running = list(processes.values())
    for proc in running:
        kill_process(proc)

atexit.register(shutdown)

if __name__ == '__main__':
    import urllib.request
    from waitress import serve
    url = f'http://127.0.0.1:{PORT}'
    # Reuse an existing ClipShelf instance when the launcher is double-clicked twice.
    try:
        with urllib.request.urlopen(url + '/api/status', timeout=1) as response:
            existing = json.load(response)
        if 'token' in existing and 'folder' in existing:
            atexit.unregister(shutdown)
            if '--open' in sys.argv:
                webbrowser.open(url)
            sys.exit(0)
    except (OSError, ValueError):
        pass
    if '--open' in sys.argv:
        threading.Timer(1, lambda: webbrowser.open(url)).start()
    print(f'ClipShelf is running at {url}\nKeep this window open while downloading. Press Ctrl+C to stop.', flush=True)
    try:
        serve(app, host='127.0.0.1', port=PORT, threads=8)
    except KeyboardInterrupt:
        shutdown()
        queue.shutdown(wait=False, cancel_futures=True)
