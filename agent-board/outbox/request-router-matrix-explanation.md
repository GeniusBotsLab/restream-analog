---
type: "clarification_response"
status: done
responded_by: "Mid"
---

## Result

1. `inputs` lists sources. A file source has an `id`, `type: "file"`, a local `path`, and optional `loop: true`. `outputs` lists destinations, each with an `id`, a local-secret variable name in `destinationVar`, and an encoding `profile`. `routes` links one source `input` id to one or more output ids.
2. A vertical file source uses `vertical-test.mp4`. A route names that input and includes the `youtube-vertical` output. The `vertical-720` profile scales/crops to 720x1280 and produces H.264/AAC; its destination is read only from the local secret variable.
3. To add VK, add an output with id `vk-vertical`, `destinationVar: "VK_URL"`, and `profile: "vertical-720"`. Then include `vk-vertical` in the same vertical route output list beside `youtube-vertical`. Each output starts its own FFmpeg worker.
4. Enter VK details only in the ignored local file `C:\estream-analog\secrets.env`, using this placeholder form: `set "VK_URL=rtmp://VK_SERVER/STREAM_KEY"`. Do not place a real URL or key in Git, a board file, or chat.
5. Before any external start, run: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File router.ps1 -Action validate -Route vertical-test-to-platforms`. It checks configuration and that required local variables are nonempty; it does not start FFmpeg.
