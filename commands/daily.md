---
description: Daily job run - find jobs posted since the last run, filter, score, tailor resumes, ATS-check and queue them. Submits only if you switched that on in profile.yaml.
argument-hint: "[platforms, e.g. linkedin bayt | remote-only]"
---
Run the job-hunt **daily** mode. Read `${CLAUDE_PLUGIN_ROOT}/skills/job-hunt/SKILL.md` and follow its hard rules.

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"` (on Windows use `python` if `python3` is missing).
1. `JH doctor`. If `ok` is false, read `problems`: data folder not found, setup not done, or a file with a mistake → stop and say
   in plain words what to do (`/job-hunt:setup` fixes setup and file problems). Only poppler or the PDF browser missing → go on,
   skip step 5's tailoring, and put the fix at the top of the report.
2. `JH run-start daily` (keep the run_id).
3. Discover per `references/discovery.md` for each enabled platform in profile.yaml (limit to "$ARGUMENTS" if given;
   `remote-only` = just the remote boards and remote searches). No Claude in Chrome → skip the sites that need it and say so.
   a. `JH lookback` gives the days to search per platform; `JH health <platform>` says which ones to skip.
   b. Agent tool available → start one helper per platform, all in one message, each with the brief in
      `references/platform-helper.md`. Never two on one platform. Not available → search platform by platform yourself.
   c. Meanwhile `JH collect-remote` (no number: it picks its own window) if remote boards are enabled.
   d. As each platform comes back: `JH add <its file>`, then `JH health-event` for a stop or `ok_session`. First search with
      fewer than `min_jobs` in `to_score`, and no stop or page limit: search that platform once more with `widen_to` days.
   e. Read to the end → `JH searched <platform> <days> [jobs found]`, with the widest window searched. Not after a CAPTCHA, login
      wall, limit message or page limit, and not when only part of its searches ran (`remote-only`): the next run catches up.
4. Score everything waiting (`JH next-to-score`, repeat until empty) per `references/scoring.md`.
5. Tailor and ATS-check shortlisted jobs per `references/tailoring.md`.
   Then `JH followups-refresh` (plans follow-ups and thank-yous for applied jobs; nothing is sent) and note its `due` count.
   Then `JH learn --due`. Only when `due` is true (≥ 14 days since the last suggestions and ≥ 15 applications):
   `JH learn`, keep its `suggestions` (3–5 lines) for the report, then `JH learn --mark-shown`. Never change a setting
   from them: the user decides (Settings page).
   **Submitting (only when profile.yaml has `applying.daily_run_submits: true`, the user's standing yes):** before step 6, while the
   run is open, take `JH queue` in its order, jobs at or above `shortlist_fit` only, and apply to them one at a time per
   `references/applying.md`: `JH gate <id> --approved`, fill, check every field, submit, receipt, `JH applied`. Nobody is there to
   answer: a question with no known answer, a sign-in, a take-home task or an email application → `needs_you` with the reason, next
   job. Stop a platform at its limit or any stop signal. Submit nothing after `run-end`.
6. `JH run-end <run_id> '<stats json>' '<one-line note>'`, including platforms that were blocked, logged out or not read to the end.
7. Report: new jobs found, days searched per platform, filtered (top reasons), shortlisted, tailored and ready (title, company, fit, ATS after), needs-you items, blocked platforms, and follow-ups due ("/job-hunt:followups drafts them"). If the learning step ran, add "Targeting suggestions (every two weeks)" with its lines. If nothing new was found, say so plainly with the likely cause (strict filters, narrow queries, sites logged out). End with: "Run /job-hunt:apply to review and submit."

Do not submit any application in this mode, unless profile.yaml has `applying.daily_run_submits: true` (see before step 6). Then list what was
sent, with each confirmation, at the top of the report instead of the `/job-hunt:apply` line.
