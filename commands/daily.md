---
description: Daily job run - find jobs from the last 24 hours, filter, score, tailor resumes, ATS-check and queue them. Never submits.
argument-hint: "[platforms, e.g. linkedin bayt | remote-only]"
---
Run the job-hunt **daily** mode. Read `${CLAUDE_PLUGIN_ROOT}/skills/job-hunt/SKILL.md` and follow its hard rules.

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`.
1. `JH doctor`. If it fails because setup isn't done, stop and tell the user to run `/job-hunt:setup`.
2. `JH run-start daily` (keep the run_id).
3. Discover per `references/discovery.md` for each enabled platform in profile.yaml (limit to $ARGUMENTS if given). Also `JH collect-remote 2` if remote boards are enabled.
4. Score everything waiting (`JH next-to-score`, repeat until empty) per `references/scoring.md`.
5. Tailor and ATS-check shortlisted jobs per `references/tailoring.md`.
6. `JH run-end <run_id> '<stats json>' '<one-line note>'`, including platforms that were blocked or logged out.
7. Report: new jobs found, filtered (top reasons), shortlisted, tailored and ready (title, company, fit, ATS after), needs-you items, and blocked platforms. End with: "Run /job-hunt:apply to review and submit."

Do not submit any application in this mode.
