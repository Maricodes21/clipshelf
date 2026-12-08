"""Install local dependencies. No administrator permissions required."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import venv
import zipfile

ROOT = Path(__file__).resolve().parent

def setup(update=False):
    env = ROOT / '.venv'
    python = env / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    if not python.exists():
        print('Creating the local Python environment...', flush=True)
        venv.create(env, with_pip=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '--upgrade', '-r', str(ROOT / 'requirements.txt')], check=True)
    bin_dir = ROOT / 'bin'
    bin_dir.mkdir(exist_ok=True)
    if sys.platform == 'win32' and not all((bin_dir / name).exists() for name in ('ffmpeg.exe', 'ffprobe.exe')):
        url = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
        archive = bin_dir / 'ffmpeg.zip'
        print('Downloading FFmpeg (this can take a few minutes)...', flush=True)
        urllib.request.urlretrieve(url, archive)
        with urllib.request.urlopen(url + '.sha256', timeout=60) as response:
            expected = response.read().decode().strip().split()[0].lower()
        actual = hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest()
        if actual != expected:
            archive.unlink()
            raise RuntimeError('FFmpeg checksum did not match. Please run setup again.')
        with zipfile.ZipFile(archive) as package:
            for name in ('ffmpeg.exe', 'ffprobe.exe'):
                member = next(n for n in package.namelist() if n.endswith('/bin/' + name))
                with package.open(member) as source, (bin_dir / name).open('wb') as target:
                    shutil.copyfileobj(source, target)
            for name in package.namelist():
                if name.endswith('/LICENSE'):
                    (bin_dir / 'FFmpeg-LICENSE.txt').write_bytes(package.read(name))
        archive.unlink()
    print('ClipShelf is ready.', flush=True)

if __name__ == '__main__':
    setup('--update' in sys.argv)
