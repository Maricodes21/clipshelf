# Verification

Checked on Windows on 10 November 2026.

- 17 automated tests passed across API validation, supported-host checks, timestamp parsing, request protection, job creation, active-process cancellation, file serving, and the real media pipeline.
- Generated six-second media was downloaded whole and trimmed to two seconds. FFprobe verified output duration and stream types for MP4 video, MP3 clips, M4A, WAV, and a silent video with unknown resolution.
- Live two-second clips downloaded successfully from YouTube (video + audio, 2.000 seconds), TikTok (MP3 audio, 1.997 seconds), and Instagram (silent source video, 2.000 seconds).
- The live tests used public samples from the Blender Foundation and yt-dlp's extractor tests. These are point-in-time checks, not a guarantee that every platform link will work.
- The interface was reviewed at 1440 × 1000 and 390 × 844. Checked form labels, keyboard focus, audio mode, clipping controls, invalid range feedback, long titles, queue states, and horizontal overflow.
- UI success/loading/restricted-link states were also checked with explicitly synthetic browser fixtures. Fixture downloads were not added to the user's history.
- Python dependency checks and JavaScript syntax checks passed. FFmpeg/FFprobe 9.0.2 was verified against the distributor's SHA-256. Installed Python versions are recorded in `requirements-tested.txt`.

Limitations: no authenticated account testing, cookie import, DRM support, live streams, playlist downloads, or multi-item post downloads. Platform behavior and extractors can change; run Update ClipShelf when needed. Visual checks are manual, not a full assistive-technology audit.
