# ClipShelf

A local Windows tool for saving videos, timestamp clips, and audio.

## Start

Double-click **Start ClipShelf.cmd**. It opens http://127.0.0.1:8765 in your browser. Keep the launcher window open while downloading. Closing the browser tab does not stop the queue.

On a new computer, install Python 3.11+ and Node.js 22+ (with PATH enabled). Clone this repository or download and extract its ZIP, then run the launcher:

```powershell
git clone https://github.com/Maricodes21/clipshelf.git
cd clipshelf
& '.\Start ClipShelf.cmd'
```

First launch installs Python packages in `.venv` and downloads FFmpeg/FFprobe into `bin`. No administrator access is required by ClipShelf's setup. Internet access is required. Windows x64 is the packaged target. Downloads, local history, and installed dependencies are not included in the repository.

## Use

1. Paste an individual YouTube video/Short, TikTok video, or Instagram video/Reel link.
2. Optionally select **Check link** to see the title, creator, and duration.
3. Choose **Video** (MP4) or **Audio only** (MP3, M4A, or WAV).
4. For a clip, enable **Just a section?** and enter start/end timestamps. `01:15` to `01:45` saves 30 seconds. Seconds and `HH:MM:SS` also work, with up to three decimal places.
5. Click **Download**. Progress appears in **Your downloads**. Jobs run one at a time; up to 20 can be queued. Cancel or retry a job from its row.
6. Finished files are already saved inside `downloads/<job-id>/`. **Save file** also downloads a copy through your browser. History survives restarts.

Quality targets your selected maximum when the platform reports a resolution. Streams with unknown resolution remain eligible. The app never upscales. MP4 is a container: playback support also depends on the source codec and your player. Audio conversion does not improve source quality. Clips request a time range through yt-dlp/FFmpeg; platform behavior may require transferring more than the selected segment. Video clips are re-encoded for cleaner cuts and can take longer. Progress can restart when separate video/audio streams download; conversion may not report a percentage.

## Access and troubleshooting

### Spotify tracks

In Spotify, choose **Share → Copy song link** and paste the link into ClipShelf. Click **Find matching audio** to identify the track and search YouTube. Choose a result and use **Listen to selected source on YouTube** to check the recording before downloading it in MP3, M4A, or WAV. If no close match appears, you can paste a known YouTube link into ClipShelf directly.

ClipShelf reads public track metadata from the Spotify link and searches YouTube using the artist and title. The audio comes from the selected YouTube upload. Search results can differ from the Spotify release, so verify the version and your permission to download it. Spotify support is for individual songs and full-length audio.

Only download content you own or have permission to save. Public videos can still be blocked by a platform, region, rate limit, or sign-in requirement. The app does not import browser cookies or bypass login, DRM, or other access controls. Live streams, playlists, and multi-item posts are rejected. TikTok audio means the audio track of a linked video, not a sound-library page.

- **Link stopped working:** close the app and run **Update ClipShelf.cmd**, then retry. Platform compatibility relies on yt-dlp and can change.
- **Sign-in required:** try another publicly accessible video. Cookie import is not implemented.
- **No connection:** leave the launcher open and refresh the browser.
- **Port busy:** close the other process on port 8765, or set `CLIPSHELF_PORT` before starting `app.py`.
- **Missing file:** files manually moved out of `downloads` cannot be retrieved from history.
- **Failed download:** a technical `download.log` is kept in that job's folder if the download stage began. Partial media is removed after failure or cancellation.
- **Long jobs:** downloads have a two-hour execution limit; link inspection has a 100-second timeout.

No user media is sent to a ClipShelf cloud service. The app contacts the source platform and its media/thumbnail servers. Links, titles, and job history are stored locally in `data/history.json`; logs may contain source media URLs. The server binds only to loopback and checks host names and a per-session request token. Do not expose it to the internet.

## Development

Backend: Python, Flask, Waitress, yt-dlp, FFmpeg/FFprobe. Frontend: vanilla HTML/CSS/JavaScript, no build step. Run `.venv\Scripts\python.exe -m unittest discover -s tests -v` for validation and API tests. `CLIPSHELF_DATA`, `CLIPSHELF_DOWNLOADS`, and `CLIPSHELF_PORT` can isolate test instances.

Main files: `app.py` (validation, local API, worker queue), `static/` (interface), `setup_app.py` (installation), `tests/` (tests).

The Windows FFmpeg build is downloaded from [Gyan](https://www.gyan.dev/ffmpeg/builds/) and checked against its published SHA-256. Dependencies retain their own licenses. See the FFmpeg license in `bin` and the [FFmpeg build/source information](https://www.gyan.dev/ffmpeg/builds/). Download and cut behavior follows the [yt-dlp documentation](https://github.com/yt-dlp/yt-dlp#usage-and-options) and [YouTube runtime setup](https://github.com/yt-dlp/yt-dlp/wiki/EJS).
