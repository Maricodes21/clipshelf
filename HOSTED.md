# ClipShelf mobile cloud preview

Deploy this branch as a private-use cloud preview. The Windows launcher and main branch stay unchanged.

- Create a Docker web service (e.g. Render Free) from this private repository using this branch. The supplied render.yaml provides a free web service Blueprint.
- Set CLIPSHELF_HOSTED_PASSWORD in the provider's secret environment settings to a unique random password of at least 20 characters. Do not commit it. The Blueprint generates one automatically.
- Open the provider's HTTPS URL in Safari. Sign in with username `clipshelf` and the generated password. In Safari, tap Share > Add to Home Screen, enable Open as Web App if shown, then tap Add. The ClipShelf icon is included; reopening may prompt for the private password. The app needs internet access; offline mode is intentionally not offered.
- Keep the tab open during a job and use Save file to store the result in Files. No Windows PC is required. The free host can sleep after inactivity, and history/downloads can disappear on restarts. Cloud IPs may be blocked by source platforms; no login, DRM, anti-bot or access-control bypass is provided.
- Preview bounds: one running job, up to 1080p, clips up to five minutes, full media up to 15 minutes, 200 MB downloader file-size guard, 750 MB workspace threshold. Download only content you own or have permission to save.

## Local verification
Install requirements and ensure FFmpeg/FFprobe and Node are on PATH. Run `python -m unittest discover -s tests -v`. To simulate the hosted entry point, set the password as a temporary environment variable and start `python hosted.py`; visit http://localhost:8765 on the test computer, never use HTTP for remote deployment. Production must be served over HTTPS.

No remote data or secret is included in the repository.
