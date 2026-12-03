---
task: "Проверить текущий статус restream-analog"
status: done
created_at: "2026-12-03T17:56:01Z"
completed_at: "2026-12-03T17:56:01Z"
---

## Result

- Relay is running locally: MediaMTX and one FFmpeg placeholder publisher have been running since the current test session started. MediaMTX listens on RTMP TCP 1935; FFmpeg is connected locally and continuously publishes placeholder.mp4 to /live.
- The local input is healthy: a read probe identified H.264 video at 1280x720 and AAC audio at 48 kHz from /live. MediaMTX and FFmpeg binaries, placeholder.mp4, and the local secrets file are present.
- Deployment is a Windows local relay, not a VPS service and not a scheduled service. It consists of MediaMTX plus FFmpeg; no external platform fanout process is running.
- Additional platforms are not connected. The current FFmpeg process only publishes the local placeholder into MediaMTX; it has no external destination URL.
- For YouTube, first create or select a YouTube Live event, then place its complete RTMP destination URL (including the stream key) only in the ignored local secrets file and run an explicit private test. Do not put the URL or key in Git or this board.
- Blockers/issues: the current MediaMTX configuration listens on all interfaces at port 1935, so the host firewall/network exposure should be reviewed before remote use. The checked-in start script also uses call secrets.env, which Windows cmd does not load by extension; this should be corrected before restarting the relay. No secrets were inspected or disclosed.
