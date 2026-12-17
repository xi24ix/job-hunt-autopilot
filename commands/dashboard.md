---
description: Open the local job-hunt dashboard (applied jobs, pipeline, metrics, questions waiting for you).
argument-hint: "[port]"
---
Port: "$ARGUMENTS" if a number was given, else 8787.
Start the dashboard in the background: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py" dashboard <port>` (it serves only on 127.0.0.1).
Then open http://127.0.0.1:<port> for the user (browser pane if available, otherwise `open` on macOS / `xdg-open` on Linux) and give them the link.
If the port is busy, try the next one.
