---
description: Daily job run - find jobs from the last 24 hours, filter, score, tailor resumes, ATS-check and queue them. Never submits.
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
   Also `JH collect-remote 2` if remote boards are enabled.
4. Score everything waiting (`JH next-to-score`, repeat until empty) per `references/scoring.md`.
5. Tailor and ATS-check shortlisted jobs per `references/tailoring.md`.
   Then `JH followups-refresh` (plans follow-ups and thank-yous for applied jobs; nothing is sent) and note its `due` count.
   Then `JH learn --due`. Only when `due` is true (≥ 14 days since the last suggestions and ≥ 15 applications):
   `JH learn`, keep its `suggestions` (3–5 lines) for the report, then `JH learn --mark-shown`. Never change a setting
   from them: the user decides (Settings page).
6. `JH run-end <run_id> '<stats json>' '<one-line note>'`, including platforms that were blocked or logged out.
7. Report: new jobs found, filtered (top reasons), shortlisted, tailored and ready (title, company, fit, ATS after), needs-you items, blocked platforms, and follow-ups due ("/job-hunt:followups drafts them"). If the learning step ran, add "Targeting suggestions (every two weeks)" with its lines. If nothing new was found, say so plainly with the likely cause (strict filters, narrow queries, sites logged out). End with: "Run /job-hunt:apply to review and submit."

Do not submit any application in this mode.
