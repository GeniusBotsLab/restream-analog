---
type: "incident-report"
status: done
reported_by: "Mid"
reported_at: "2026-12-04T22:15:27Z"
---

## Scope

This report records the observed OBS-to-restream instability, the changes now stored in the repository, and the evidence needed in the next test. The streaming stack was deliberately stopped before this report. No passwords, stream keys, destination URLs, or publisher addresses are included.

## Observed symptoms

- The external OBS publisher repeatedly disappeared and returned after short intervals. The exact observed gaps included roughly 3 seconds, 8 seconds, 37 seconds, and longer.
- When the original design used one FFmpeg reader per platform, both VK and YouTube stopped together whenever the single OBS input disappeared.
- In a later run, the input reader logged `Error during demuxing: I/O error`, meaning its local RTMP reader lost the stream. This is a downstream observation; it does not prove whether OBS, its network path, or the relay closed the TCP connection.
- There were input timestamp discontinuities and malformed H.264 packets after reconnects. VK was more tolerant; YouTube could keep the TCP session but stop or reject the video presentation.
- One observation showed an audio-only input after the video disappeared. That supports checking OBS encoder/video capture health as well as network connectivity.

## Limits of the previous evidence

- MediaMTX previously wrote logs only to stdout, so there was no contemporaneous receiver-side reason for each external connection close.
- A local probe repeatedly attempted to read the absent input and generated harmless local `127.0.0.1` log entries. These are not external OBS connections and must not be mistaken for the cause of a drop.
- The allowlist accepted the observed publisher address. If the publisher's dynamic public address changes, a future reconnect will be blocked by the firewall and MediaMTX address rule. This is a separate possible failure mode; it was not proven as the cause of the observed drops.

## Changes committed in `71d7541`

1. The relay now writes MediaMTX logs to `mediamtx-receiver.log` at debug level. On the next reconnect/close, this is the authoritative receiver-side evidence.
2. RTMP read/write timeouts were raised from 10 seconds to 30 seconds and the write queue was enlarged.
3. The publisher path permits a reconnecting publisher to replace a stale publisher instead of rejecting the new session.
4. The output fan-out reads the OBS input once and sends the normalized result to both destinations. It does not use independent readers that fail together independently.
5. The fan-out normalizes output as H.264/AAC, 1080p30, CBR, and a two-second GOP for YouTube compatibility. It reads live RTMP as `live_flv`, which is FFmpeg's format intended to tolerate timestamp discontinuities in live FLV/RTMP.
6. When the OBS input closes, the intended failover is a looped still frame plus silent audio on the same fan-out. This keeps the platform-side publishing process alive while waiting for OBS to return. It must be exercised in a controlled test before calling it production-ready.
7. The streaming stack is stopped now. No platform worker, MediaMTX process, or local RTMP listener remains active.

## Next controlled test

1. Start only MediaMTX and the fan-out, then start OBS publishing.
2. Record the exact UTC time of the OBS start, a deliberate 10-20 second OBS stop, and the reconnect.
3. Correlate those times with `mediamtx-receiver.log`, `obs-wide-feeder.log`, `obs-wide-fanout.log`, and `keep-live-outputs.log`.
4. Determine which of these actually occurs: publisher TCP close, MediaMTX timeout, authentication/address rejection on reconnect, encoder/video disappearance while audio remains, or platform-side ingest close.
5. Do not change several settings during that test. The log sequence must identify the first failure before another mitigation is chosen.

## External OBS recommendations for the test

- Use CBR, 1080p30, a two-second keyframe interval, H.264 High, and AAC stereo.
- Keep a fixed stream profile while testing; do not dynamically change resolution, frame rate, or bitrate.
- Confirm the OBS log records video frames and no encoder/capture failure at the same UTC time as any relay drop.
- If the publisher public address changes, update the allowlist before testing reconnect behavior.
