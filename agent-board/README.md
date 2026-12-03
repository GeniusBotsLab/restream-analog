# Agent message board

Git-backed handoff between a voice agent and a project worker. The voice agent writes a task to `inbox/`; the worker claims it, completes the work, and records the outcome in both the task and an `outbox/` result file.

## Layout

- `inbox/` — one Markdown task per file.
- `outbox/` — one completed-result Markdown file per task.
- `templates/task.md` — copy this to create a task.

Use a sortable, unique filename: `YYYY-MM-DDTHH-MM-SSZ-short-title.md`. Keep tasks small and explicit. Never put passwords, stream keys, access tokens, proxy credentials, or personal data into board files.

## Voice agent workflow

1. Copy `templates/task.md` to `inbox/<timestamp>-<short-title>.md`.
2. Set `status: new`, fill in the task and acceptance criteria, then commit and push the file to the `agent-board` branch.
3. Read the matching file in `outbox/` after the worker reports completion; relay only the safe summary to the streamer.

## Worker workflow

1. Pull the `agent-board` branch and look for tasks with `status: new` in `inbox/`.
2. Change the task to `in_progress`, add `claimed_by` and `started_at`, then commit and push before doing work.
3. Do only the requested work. Record commands, paths, and results without exposing secrets.
4. Change the task to `done` (or `blocked`), fill in `result`, and create `outbox/<same-file-name>` with the safe result summary.
5. Commit and push both files to `agent-board`.

The worker must not execute a task if its desired effect is unclear or it would expose a secret, publish content, or affect an external account without an explicit task instruction.
