---
description: Review the queue of tailored jobs, then apply to the ones you approve in your own Chrome.
argument-hint: "[max number of applications]"
---
Run the job-hunt **apply** mode. Read `${CLAUDE_PLUGIN_ROOT}/skills/job-hunt/SKILL.md` and `references/applying.md`, and follow the hard rules.

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`.
Nobody here to answer (scheduled or headless run)? Show the queue and stop; nothing is submitted.
1. `JH queue`. Show a numbered table: title, company, platform, fit, ATS after, apply type, resume PDF. Show today's count and cap left, platforms that are resting (`platform_health`) and jobs that broke off last time
   (`interrupted`: check the site first, see applying.md → Picking up where it stopped). Empty queue: say so and suggest `/job-hunt:daily`.
2. If profile.yaml has `applying.ask_before_submit: false`, take every queued job at or above `shortlist_fit`, up to $ARGUMENTS and the caps, and go to step 3. Otherwise ask which to apply to ("all", numbers, or none). Max $ARGUMENTS if given, never more than cap left. Wait for the answer: no submissions before it. "Approved" on the
   dashboard puts a job first in the list; it still needs this yes.
3. For each approved job (or each job taken in step 2), one at a time: `JH gate <id> --approved` → apply per applying.md → `JH applied` only after the site's confirmation. Pause 45–120 s between applications.
4. Stop a platform at the first CAPTCHA, verification, limit or login page; continue with other platforms.
5. Report: applied (with confirmation text), needs you (with reason and link), failed, skipped. Mention new questions waiting on the dashboard.
