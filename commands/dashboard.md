---
description: Open the local job-hunt dashboard (applied jobs, pipeline, metrics, questions waiting for you).
argument-hint: "[port]"
---
1. Run in the background: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py" dashboard`, adding the port only if "$ARGUMENTS" is a
   number (on Windows use `python` if `python3` is missing). It serves only on this computer (127.0.0.1) and, without a port,
   picks 8787 or the next free one.
2. Read its first output: `Dashboard on http://127.0.0.1:<port>` = started; `already_running` with a `url` = use that one (after
   a plugin update, stop the old one and start again); `error` = tell the user what it says (no data folder yet: `/job-hunt:setup`).
3. Open that address for the user (browser pane if available, otherwise `open` on macOS, `xdg-open` on Linux, `start` on
   Windows) and give them the link. Say it stays available until Claude or the computer is closed.
