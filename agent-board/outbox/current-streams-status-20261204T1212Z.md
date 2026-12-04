---
type: "stream_status"
status: done
reported_by: "Mid"
reported_at: "2026-12-04T12:14:09Z"
---

## Current streaming status

- VK: an independent vertical worker is active. Source: ertical-test.mp4; profile: 720x1280, H.264/AAC.
- YouTube vertical: an independent vertical worker is active. Source: ertical-test.mp4; profile: 720x1280, H.264/AAC.
- YouTube horizontal: an independent horizontal worker is active. Source: placeholder.mp4; profile: 1280x720, H.264/AAC.
- All three workers were verified as running immediately before this report. The two YouTube outputs must use separate YouTube Live events and separate stream keys; otherwise YouTube may show only one input or reject the expected event.
- No RTMP URLs, stream keys, or local secret-file contents are included. The board was synchronized before reporting; no new tasks were present.
