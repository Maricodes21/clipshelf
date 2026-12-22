"""Private, separately deployed ClipShelf server. Desktop app remains untouched."""
import os
import hmac

PASSWORD = os.environ.get('CLIPSHELF_HOSTED_PASSWORD', '')
if len(PASSWORD) < 20:
    raise RuntimeError('Set CLIPSHELF_HOSTED_PASSWORD to a strong, unique password (at least 20 characters).')

import app as core
from flask import request, jsonify, Response, abort

app = core.app
# Only the explicit hosted entry point replaces the desktop loopback guard.
app.before_request_funcs[None].remove(core.protect_local_app)

@app.before_request
def private_access():
    # Public branding only: iOS may fetch home-screen icons without credentials.
    if request.method in ('GET', 'HEAD') and request.path in ('/static/manifest.webmanifest','/static/icon-180.png','/static/icon-192.png','/static/icon-512.png'):
        return None
    auth = request.authorization
    valid = auth is not None and auth.type == 'basic' and hmac.compare_digest(
        (auth.username or '').encode(), b'clipshelf') and hmac.compare_digest(
        (auth.password or '').encode(), PASSWORD.encode())
    if not valid:
        return Response('ClipShelf private access required.', 401, {
            'WWW-Authenticate': 'Basic realm="ClipShelf private", charset="UTF-8"',
            'Cache-Control': 'no-store'
        })
    if request.method not in ('GET','HEAD') and not hmac.compare_digest(
        request.headers.get('X-ClipShelf-Token','').encode(), core.TOKEN.encode()):
        abort(403)

# Conservative bounds for the free hosted preview. The local app keeps its original limits.
original_create_job = app.view_functions['create_job']
def hosted_create_job():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error='Send valid download options.'), 400
    try:
        opts = core.validate_options(body)
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400
    if opts['mode'] == 'video' and opts['quality'] not in ('720','1080'):
        return jsonify(error='The cloud preview supports up to 1080p.'), 400
    if opts['clip'] and opts['end'] - opts['start'] > 300:
        return jsonify(error='The cloud preview supports clips up to five minutes.'), 400
    with core.lock:
        if any(job['status'] not in core.TERMINAL for job in core.jobs.values()):
            return jsonify(error='Wait for your current download to finish.'), 429
        used = sum(p.stat().st_size for p in core.DOWNLOADS.rglob('*') if p.is_file())
        if used >= 750 * 1024**2:
            return jsonify(error='Cloud workspace is full. Save your files before restarting the instance.'), 429
        return original_create_job()
app.view_functions['create_job'] = hosted_create_job

original_inspect = core.inspect_media
def hosted_inspect(url, job_id=None):
    info = original_inspect(url, job_id)
    if job_id:
        with core.lock:
            job = core.jobs[job_id]
        if not job['clip'] and (not info.get('duration') or info['duration'] > 900):
            raise ValueError('Cloud full-length downloads are limited to 15 minutes. Choose a shorter section.')
    return info
core.inspect_media = hosted_inspect

original_download = core.download_command
def hosted_download(job, folder):
    cmd = original_download(job, folder)
    return cmd[:-2] + ['--max-filesize','200M'] + cmd[-2:]
core.download_command = hosted_download

original_encode = core.premiere_command
# Avoid truncating a completed export with ffmpeg's -fs cap; use the normal
# encoding path with fewer threads instead, and keep the downloader size limit.
def hosted_encode(source, target):
    cmd = original_encode(source, target)
    return cmd[:-1] + ['-threads','2'] + cmd[-1:]
core.premiere_command = hosted_encode

def hosted_index():
    html = (core.ROOT/'static'/'index.html').read_text(encoding='utf-8')
    html = html.replace('</head>', '<link rel="manifest" href="/static/manifest.webmanifest"><link rel="apple-touch-icon" sizes="180x180" href="/static/icon-180.png"><meta name="apple-mobile-web-app-title" content="ClipShelf"><meta name="apple-mobile-web-app-capable" content="yes"></head>')
    html = html.replace('>LOCAL<','>CLOUD<')
    html = html.replace('<option value="2160">Up to 4K · Ultra HD</option><option value="best">Best available</option>','')
    html = html.replace('Files stay on this computer. No uploads to a third-party app.', 'Private cloud preview. Save files to your iPhone before the server sleeps; history and outputs may reset.')
    html = html.replace('Saved locally','Save to your device')
    html = html.replace('ClipShelf / downloads','Temporary cloud workspace')
    html = html.replace('Keep the launcher window open during downloads. Use <strong>Save file</strong> for a browser copy; the original is already in the local downloads folder.', 'Keep this page open during downloads. Tap <strong>Save file</strong> and save to Files on iPhone. Cloud storage is temporary; clips up to 5 minutes and full media up to 15 minutes.')
    html = html.replace('close the app and run <strong>Update ClipShelf.cmd</strong>.','try again later. Cloud IP addresses may be refused by source platforms.')
    return Response(html, mimetype='text/html')
app.view_functions['index'] = hosted_index
original_static = app.view_functions['static']
def hosted_static(filename):
    if filename == 'manifest.webmanifest':
        return app.send_static_file(filename)
    if filename == 'app.js':
        code = (core.ROOT/'static'/'app.js').read_text(encoding='utf-8')
        code = code.replace('Running on your computer','Private cloud connected').replace('Disconnected · keep the launcher open','Disconnected · reopen this page').replace('Open Start ClipShelf to connect to the local app.','Refresh the web app to reconnect.').replace('FFmpeg is missing. Close this app and run Start ClipShelf again.','Cloud media tools are unavailable. Please try again later.')
        return Response(code, mimetype='application/javascript')
    if filename == 'style.css':
        css = (core.ROOT/'static'/'style.css').read_text(encoding='utf-8')
        return Response(css + '\n@media(max-width:850px){input[type=url],input[type=text],select{font-size:16px!important}}', mimetype='text/css')
    return original_static(filename=filename)
app.view_functions['static'] = hosted_static
original_status = app.view_functions['status']
def hosted_status():
    response = original_status()
    data = response.get_json()
    data['folder'] = 'Temporary cloud storage · Save file to Files'
    return jsonify(data)
app.view_functions['status'] = hosted_status

if __name__ == '__main__':
    from waitress import serve
    serve(app, host='0.0.0.0', port=int(os.environ.get('PORT','8765')), threads=6)
