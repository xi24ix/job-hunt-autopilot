---
description: Show follow-ups that are due (after applying, thank-yous after interviews, check-ins), draft them for you to send, mark them done.
argument-hint: "[company or job id]"
---
Read `${CLAUDE_PLUGIN_ROOT}/skills/career/SKILL.md` and follow its rules: drafts only, the user sends every message themselves.

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`.
1. `JH followups-refresh`, then `JH followups --due` (all open ones with `JH followups`; one job with `--job <id>` when "$ARGUMENTS" names a company or job id).
2. Show a numbered table: kind (follow-up / thank-you / check-in), company, role, due (or days overdue), channel, drafted yes/no.
   Nothing due: say so and when the next one is due. A thank-you for an interview that has not taken place yet is not due.
3. Ask which to draft ("all", numbers, or none). For each: the skill's **kind: followup** steps (`followup-draft` → write → `followup-save`). Show each draft ready to copy, with the channel and who to send it to.
4. When the user says they sent one: `JH followup-done <id>` (the next follow-up is planned automatically). Not needed: `JH followup-dismiss <id>`
   (this also stops further follow-ups for that job). Heard back? Record it instead (`JH stage <id> <stage>`): the open follow-ups close themselves.
