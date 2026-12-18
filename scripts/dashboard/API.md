# Dashboard API (local, 127.0.0.1 only)

Server: `scripts/dashboard/server.py` (stdlib). All JSON. Errors: `{"error": "..."}`, a plain sentence to show as is:
400 bad request, 404 not found, 409 the job changed since the page loaded (reload it), 503 setup problem or tracker busy, 500 anything else.
The page polls; nothing pushes. Suggested: `/api/pulse` every 4 s, the rest on demand or when `pulse.version` changes.

## Live
`GET /api/pulse` → cheap heartbeat for the "live" feel
```json
{"version": "2026-12-18T10:02:11+03:00#412",   // changes whenever anything changes (last event id + task state)
 "now": "2026-12-18T10:02:15+03:00",
 "run": {"id": 7, "kind": "daily", "started": "...", "finished": null} ,   // latest run; finished null = running now
 "tasks_running": 1,
 "counts": {"ready": 4, "needs_you": 2, "applied_today": 3, "cap_left": 17, "questions": 1},
 "setup": null}
```
`setup` is null when all is well, else `{"kind", "file", "home", "text"}`: show `text` as a banner. `file` is null when the whole
data folder is missing; the counts are then all 0.
`GET /api/events?since=<event id>&limit=50` → newest first
```json
[{"id": 412, "ts": "...", "kind": "status", "job_id": "linkedin:123", "title": "AI Product Manager", "company": "Acme",
  "detail": {"from": "shortlisted", "to": "tailored"}}]
```
kinds: `found`, `status`, `scored`, `tailored`, `ats`, `applied`, `outcome`, `task` (resume studio), `run`.

## Overview
`GET /api/stats` → existing shape: `scope`, `kpi` {applied_today, applied_week, applied_total, response_rate,
interview_rate, avg_fit, avg_ats_after, avg_ats_before, needs_you, queued, daily_cap, acknowledged}, `funnel` {found, passed_filters,
good_fit, tailored, applied, responded, interviews}, `by_platform` [], `by_family` [], `by_mode` [], `daily` [{day, found, applied}],
`status_counts` {}, `runs` [], `filtered_reasons` [{reason, n}].

## Jobs
`GET /api/queue` → the apply-now list (tailored/queued, best first, within caps)
```json
{"applied_today": 3, "cap_left": 17, "per_platform_today": {"linkedin": 2},
 "jobs": [{"id","platform","title","company","location","work_mode","fit_score","ats_before","ats_after","apply_type","url",
           "resume_url": "/files/out/linkedin_123/Name-Resume.pdf", "family", "found_at", "salary_text"}],
 "no_link": []}
```
`no_link` has the same row shape: jobs without a web link, which an apply session cannot open ("Apply to these yourself").
`GET /api/jobs?status=<status|group>&q=<search>&limit=500&offset=0` groups: `applied`, `needs_you`, `pipeline` (shortlisted, maybe, tailored),
`closed` (skipped, failed, closed, low_fit, filtered_out). Rows: id, platform, title, company, location, work_mode, fit_score,
ats_after, status, status_reason, outcome, applied_at, found_at, url, resume_url.
`GET /api/job/<id>` → full row + `fit_reasons` (object), `ats` (before/after reports with `terms`, `gaps`, `parse_checks`), `events`, `questions`, `resume_url`.
`POST /api/job/<id>/action` `{"action": "skip"|"restore"|"done_by_me"|"outcome"|"blacklist"|"approve"|"note"|"undo", "value": "..."}`
(`approve` marks status `queued` = "user wants this applied next session"; 400 for a job without a link).
`undo` puts back exactly what the last skip, restore, done_by_me, approve or blacklist on that job changed, including the company's
other jobs and the block list. It is kept in memory, so it is gone after a server restart. 409 when the job has changed since.
`skip`, `approve`, `restore` and `done_by_me` also answer 409 when the job's status no longer allows them (e.g. already applied).
`GET /api/questions` → open questions grouped by meaning (reworded duplicates merged), newest first:
`[{id, question, source: "needs_you"|"drafted", suggestion (drafted answer to confirm, or null), options: ["Yes","No"]|null,
   field_type, blocking (jobs stuck on it), jobs_waiting, jobs: [{job_id, title, company, status}], ts}]`
`POST /api/question/<id>` `{"answer": "..."}` → saves to answers.yaml `learned` (replacing an older wording), answers every
open question with the same meaning, and moves jobs that were waiting only on these back to Ready:
`{"ok": true, "answered_questions": 3, "unblocked_jobs": ["linkedin:1"]}`. Show that result ("Saved. 2 jobs back in Ready").

## Resume Studio
`GET /api/claude-status` → `{"ok": bool, "method": "claude.ai"|"api_key"|null, "detail": "plain-language fix or null"}`
(cached 60 s). Show a calm banner in Studio when not ok: generation needs Claude Code signed in with a Claude subscription;
the fix is `claude auth login --claudeai` in a terminal (copy button).

`GET /api/templates` →
`[{"key": "classic", "name": "Classic", "description": "...", "ats": "safe", "preview": "/assets/templates/classic.png", "photo": false}]`

`GET /api/resumes` → every resume document, newest first
```json
[{"id": 12, "kind": "base"|"improved"|"role"|"tailored", "name": "PM", "title": "Senior Product Manager",
  "template": "classic", "job_title": null, "company": null, "job_id": null, "ats_score": 72,
  "pages": 2, "pdf_url": "/files/resumes/Name-PM.pdf", "created_at": "...", "task_id": 5}]
```
`GET /api/profile-sources` → what the studio knows: `{"has_facts": true, "name": "...", "variants": ["PM", ...],
"links": {"linkedin": "...", "website": "...", "portfolio": "..."}, "uploads": [{"name": "old.pdf", "url": "/files/uploads/old.pdf"}]}`

`POST /api/upload` `{"name": "resume.pdf", "data": "<base64>"}` → `{"name": "resume.pdf", "path": "uploads/resume.pdf"}`
(pdf, docx, txt, md; max 10 MB; saved in `<data folder>/uploads/`).

`POST /api/tasks` → start a Claude task (runs `claude -p` on the user's own Claude subscription)
```json
{"kind": "improve", "template": "modern", "uploads": ["uploads/old.pdf"],
 "links": {"linkedin": "https://linkedin.com/in/x", "website": "https://x.dev", "portfolio": ""}, "notes": "free text"}
{"kind": "role", "template": "classic", "role": "Product Manager", "notes": ""}
{"kind": "tailor", "template": "classic", "job_title": "AI PM", "company": "Acme", "job_description": "...", "job_url": "", "base": "PM"}
{"kind": "ats", "job_title": "AI PM", "job_description": "...", "resume_id": 12}          // or "upload": "uploads/x.pdf"
{"kind": "render", "template": "minimal", "resume_id": 12}                                 // re-render in another template, no Claude needed
```
→ `{"task_id": 5}`

`GET /api/tasks` → recent tasks; `GET /api/tasks/<id>` →
```json
{"id": 5, "kind": "tailor", "status": "queued"|"running"|"done"|"failed"|"cancelled", "created_at", "started_at", "finished_at",
 "request": {...}, "steps": [{"ts": "...", "text": "Reading the job description"}],   // live progress lines
 "result": {"resume_id": 13, "pdf_url": "...", "ats": {"score": 78, "before": 61, "gaps": [...], "terms": [...]},
            "notes": "what changed", "warnings": []},
 "error": null}
```
`POST /api/tasks/<id>/cancel`.

Files: `GET /files/<path relative to data folder>` serves only `out/`, `resumes/`, `uploads/`. `GET /assets/<path>` serves `scripts/dashboard/assets/`.

## Receipts & platform health
From `scripts/features/apply_safety.py`.

`GET /api/job/<id>/receipt` (alias `GET /api/receipt/<id>`) → what was sent for one application; 404 when there is none.
Note: server.py matches `/api/job/` before feature routes, so the `/api/job/<id>/receipt` form needs feature routes
tried first (or a `/receipt` suffix check); the alias works as-is.
```json
{"job_id": "linkedin:123", "status": "in_progress"|"complete", "started_at": "...", "finished_at": "...", "applied_at": "...",
 "dir": "out/linkedin_123/receipt",
 "job": {"title", "company", "url", "apply_url", "apply_type", "location", "work_mode", "salary", "posted_at", "found_at",
         "fit_score", "ats_after", "snapshot_at", "description": "full text as it was at apply time"},
 "fields": [{"label": "Email", "value": "...", "source": "bank"|"learned"|"drafted"|"facts"|"profile"|"upload"|"other",
             "type": "select", "ts": "..."},
            {"label": "Password", "value": "[redacted]", "redacted": true, "source": "other", "ts": "..."}],
 "confirmation_text": "Your application was sent to Acme", "screenshot_path": "/original/path.png",
 "files": {"resume": "out/.../receipt/Name-Resume.pdf", "cover_letter": "...", "confirmation": "...", "screenshot": "...",
           "job": "...", "fields": "..."},
 "urls": {"resume": "/files/out/.../receipt/Name-Resume.pdf", "screenshot": "/files/out/.../receipt/screenshot.png", ...}}
```
Suggested UI: a "Receipt" tab on the job detail for applied jobs (posting snapshot, field table with source chips,
resume/cover letter/screenshot links).

`GET /api/health` → every platform group (keys of `caps.per_platform_per_day` plus any with events)
```json
{"linkedin": {"platform": "linkedin", "status": "ok"|"ramping"|"cooling_down"|"paused"|"needs_login", "blocked": false,
              "until": "2026-12-19T00:00:00+03:00"|null, "reason": "captcha at ...: puzzle shown"|null,
              "blocks": [{"status", "until", "reason"}],      // all active blocks, most serious first
              "cap_today": 3, "cap": 3, "configured_cap": 10, "applied_today": 1, "left_today": 2,
              "ramp_day": 2, "first_applied": "...", "cap_halved_until": null, "notes": ["trust ramp day 2: 3/day until day 14"],
              "last_event": {"ts", "kind", "detail"}}}
```
`cap_today` is 0 while blocked. Badge suggestion: ok = green, ramping = blue ("new: 3/day"), cooling_down = amber
("rests until midnight"), paused = red ("paused until <until>"), needs_login = red with a "I signed in" button.
`jh.py queue` (and so `/api/queue` if it passes it through) carries the short form as `platform_health`
{platform: {status, until, reason, cap_today, applied_today, left_today}}.

`POST /api/health/<platform>/resume` `{}` → records `ok_session` (the user signed in again; clears needs_login).
`{"all": true, "note": "..."}` → records `resume`, which also clears cool-downs and the 48 h pause (the halved cap stays
for its 7 days). Returns the platform's new health object. Ask for confirmation in the UI before `all`.

## Follow-ups, interview prep, warm paths
Drafts only: nothing here sends an email, message or connection request. The user copies a draft and sends it.
Event kinds added: `followup`, `interview_prep`, `warm_path`, `profile_view`.

`GET /api/followups?due=1&all=1&job=<id>` → plans any follow-ups that became due (idempotent), then lists open ones
(`due=1`: due now only; `all=1`: include done/dismissed), soonest first:
```json
{"due": 2, "config": {"enabled": true, "after_days": 7, "second_after_days": 14, "max": 2, "min_fit": 65},
 "items": [{"id": 4, "job_id": "linkedin:123", "kind": "follow_up"|"thank_you"|"check_in",
            "status": "due"|"drafted"|"done"|"dismissed", "due_at": "...", "is_due": true, "overdue_days": 1,
            "channel": "email"|"linkedin"|"other", "draft": "Subject: ...\n\nHi ...", "created_at", "done_at",
            "title", "company", "url", "platform", "outcome", "applied_at",
            "task": {"id": 9, "status": "running", "error": null, "created_at", "finished_at"} | null}]}
```
Rules: applied + no reply (`no_response`/`received`) + fit ≥ `min_fit` → follow-up 7 days after applying, a second at 14
(planned after the first is marked done), max 2; dismissing stops that job's follow-ups. Outcome `interview` → a
thank-you due the same day; `interview`/`assessment` → a check-in 7 days later. Other outcomes dismiss open follow-ups.

`POST /api/followups/<id>/done` `{}` → `{"ok": true, "followup": {...}, "next": [<new follow-up ids>]}` (the user sent it).
`POST /api/followups/<id>/dismiss` `{}` → same shape, status `dismissed`.
`POST /api/followups/<id>/draft` `{"notes": "optional hint"}` → `{"ok": true, "task_id": 9, "already_queued": false}`:
a Studio task (`kind: followup`) where Claude writes the draft; it appears in `draft` (status `drafted`) when the task is done.
Poll `/api/tasks/<id>` as for other Studio tasks.

### Prepare for interview
Nothing is generated when a job moves to interview (profile.yaml `interview_prep: {auto_generate: false}`; `true` queues
the full pack automatically, the old behaviour). The status is `not_started` until the user clicks "Prepare for interview".

`GET /api/job/<id>/interview` →
```json
{"job_id", "title", "company",
 "status": "not_started"|"queued"|"running"|"ready"|"failed",          // the questions task (mode questions)
 "task_id": 21 | null, "error": "..." | null,                          // error only when the latest questions task failed
 "based_on": {"resume_url": "/files/out/linkedin_123/Name-Resume.pdf", "resume_label": "Tailored for Acme (PM)", "template": "classic"},
 "questions": [{"id": 7, "n": 7, "question", "category": "behavioral"|"technical"|"role"|"culture"|"motivation"|"background"|
                "situational"|"salary"|"logistics"|"curveball", "why", "answer", "points": ["..."], "follow_ups": ["..."],
                "sources": [{"type": "resume"|"facts"|"answers"|"notes"|"memory", "ref": "northwind.wallet.launch", "text": "..."}],
                "gap": false, "gap_note": null, "practiced": false, "user_answer": null, "batch": 1}],
 "batches": [{"n": 1, "at": "...", "count": 10, "focus": null, "task_id"?: 21}],
 "company": null | {"status": "ready"|"partial"|"unavailable", "as_of", "name", "one_liner", "industry",
     "size": {"employees": 1200|null, "range": "1,001-5,000"|null, "source": "url"|null}, "founded", "hq", "locations": [],
     "ownership": {"type": "public"|"private"|"government"|"subsidiary"|"nonprofit"|"unknown", "ticker", "source"} | null,
     "funding_or_revenue", "products": [], "sources": {"one_liner": "url", "founded": "url", ...},
     "leadership": [{"name", "role", "source"}], "recent_news": [{"date": "2026-10-02", "title", "summary", "url", "source"}],
     "culture": [{"text", "source"}],
     "links": {"website", "careers", "linkedin", "x", "instagram", "facebook", "youtube", "glassdoor", "crunchbase",
               "other": [{"label", "url"}]},
     "talking_points": ["..."], "unknowns": ["funding_or_revenue", "links.x", ...]},
 "pack": {"status": "not_started"|"queued"|"running"|"failed"|"draft"|"ready", "html_url", "md_url"}}
```
`company` is null until a brief was saved. Every URL in it is a validated http(s) link; render them as external links
(`rel="noopener noreferrer"`). Unknown fields stay null and are listed in `unknowns`.

`POST /api/job/<id>/interview/prepare` `{"more": false, "count": 10, "focus": null, "regenerate": false, "refresh_brief": false}`
(`count` 5–15; `focus` null|behavioral|technical|role|culture|salary|curveball; 400 otherwise) → queues a Studio task
(`kind: interview_prep`, `mode: questions`): `{"task_id": 21, "queued": true}` (`queued: false` = an identical task was
already queued/running and its id is returned). When questions exist and neither `more`, `regenerate` nor
`refresh_brief` is set, nothing is queued and the full GET payload is returned with `"queued": false`.
The company brief is built in the first run only (and with `refresh_brief`; alone, it refreshes just the brief);
`more` batches never redo it. `regenerate` replaces the questions (the old set is kept in questions.prev.json).
`POST /api/job/<id>/interview/pack` `{"force": false}` → the full prep pack (mode `pack`): `{"ok": true, "queued": true, "task_id": 22}`
(or `queued: false` with the pack status when it is already ready/queued). `POST /api/job/<id>/interview` is an alias.
`POST /api/job/<id>/interview/questions/<qid>` `{"practiced"?: true, "user_answer"?: "..."}` → the updated question.
`GET /api/job/<id>/interview/export?format=md|json` → file download: company brief + questions (+ pack link).
`prep.html` (pack) is a standalone page (escaped text, no scripts, CSP); open it in a new tab or an iframe.
Pack sections: company brief, the role, how your experience maps (table), likely questions, tell me about yourself,
STAR stories (each cites facts.yaml bullet ids), questions to ask them, 30-60-90 outline, logistics checklist.

`GET /api/job/<id>/warm-paths` →
```json
{"job_id": "linkedin:123", "company": "Acme",
 "items": [{"id": 3, "name": "Dana Example" | "Sample University alumni at Acme", "role": "Head of Product",
            "relation": "alumni"|"ex_colleague"|"hiring_manager"|"recruiter"|"team_member"|"other",
            "profile_url": "https://www.linkedin.com/in/..." | "<LinkedIn people-search link to open yourself>",
            "note": "why this is a warm path", "connect_note": "≤ 300 chars draft", "message": "≤ 120 words draft",
            "created_at"}],
 "searches": [{"relation": "alumni", "label": "Sample University alumni at Acme", "url": "https://www.linkedin.com/search/results/people/?keywords=..."}],
 "views": {"job": 0, "job_max": 10, "today": 0, "day_max": 25, "left": 10},
 "task": {"id", "status", ...} | null}
```
`POST /api/job/<id>/outreach` `{"notes": "optional"}` → `{"ok": true, "task_id": 14, "already_queued": false}`:
a Studio task (`kind: outreach`, facts only: headless runs have no Chrome and never browse LinkedIn) that saves who to
look for (with search links) and drafts the notes. Person-level lookups happen in chat, in the user's Chrome
("who do I know at Acme"). Show drafts with a copy button and "You send this yourself".

Studio task kinds added to `POST /api/tasks`: `{"kind": "followup", "followup_id": 4}`,
`{"kind": "interview_prep", "job_id": "...", "mode": "questions"|"pack", ...}`, `{"kind": "outreach", "job_id": "..."}`.
Their `result`: `{"job_id", "notes", "warnings", "followup_id" | "prep_url" | "warm_paths": 3}` (no `resume_id`).

## Settings, career audit, scoring language

### Settings (`scripts/features/settings.py`)
`GET /api/settings` → profile.yaml as typed, ready-to-render fields:
```json
{"profile_version": "6f4bc8e47f57", "path": "/Users/x/JobHunt/profile.yaml",
 "sections": [{"key": "caps", "title": "Caps", "help": "How many applications, and how fast.",
   "fields": [{"key": "caps.per_day_total", "label": "Most applications per day", "help": "...", "type": "number",
               "value": 15, "min": 1, "max": 40},
              {"key": "caps.per_platform_per_day.linkedin", "label": "LinkedIn per day", "type": "number", "value": 10,
               "min": 0, "max": 40, "group": "Per platform"}]}]}
```
Sections: `locations`, `salary`, `caps`, `thresholds`, `platforms`, `role_families`, `filters`.
Field `type`: `text` | `number` | `list` (array of strings; `item_type: "number"` for `[min, max]` pairs) | `select` (pick
from `options`) | `toggle` | `money` (`{"currency": "KWD", "monthly": 800}`, `options` = currencies the salary filter reads).
Optional: `options`, `min`, `max`, `required` (non-empty), `group` (sub-heading inside a section: a platform, a role family).
`list` fields with `options` (`remote_families`, `platform_order`) should render as multi-select / sortable chips.
Role families use indexed keys (`role_families.0.queries`); to add or remove a family send the whole list as `role_families`.

`POST /api/settings` `{"changes": {"caps.per_day_total": 12, "salary_floor.onsite.monthly": 900}, "profile_version": "..."}`
→ `{"ok": true, "warnings": ["LinkedIn cap 25 is above 20/day: ..."], "profile_version": "<new>", "changed": [...],
"backup": "profile.backup-20261218-101500.yaml" | null}` or `{"ok": false, "errors": [{"key": "caps.per_day_total",
"error": "Most applications per day: must be between 1 and 40"}], "warnings": [], "profile_version": "<current>"}`.
All-or-nothing; comments and layout of profile.yaml are kept. Pass the `profile_version` you loaded: if the file changed
since, the save is refused (reload). Show `warnings` after a successful save (they don't block). The first save of a
session writes a backup next to profile.yaml (last 5 kept).

### Career audit (`scripts/features/career_audit.py`)
`GET /api/audit[?days=60]` → requirements that recur across scored jobs (fit ≥ maybe_fit, last 60 days):
```json
{"window_days": 60, "min_fit": 55, "jobs_considered": 42, "jobs_with_keywords": 30, "terms_seen": 180,
 "gaps": [{"term": "Kubernetes", "slug": "kubernetes", "jobs": 14, "required": 12, "preferred": 2,
           "examples": [{"job_id": "linkedin:1", "title": "AI PM", "company": "Acme", "fit": 72}],
           "status": "open" | "asked" | "confirmed" | "declined", "avoid": false, "can_confirm": true}],
 "maybe_have": [{"term": "Large language models", "jobs": 9, "closest": "LLMs", "...": "same fields as gaps"}],
 "strengths": [{"term": "Roadmap", "jobs": 25, "required": 20, "preferred": 5, "examples": []}],
 "actions": ["three plain-language suggestions"], "generated_at": "..."}
```
Top 15 gaps, top 15 maybe-have, top 10 strengths. Show "I have this" only when `can_confirm`.
`POST /api/audit/gap` `{"term": "Kubernetes"}` → `{"ok": true, "question_id": 31, "question": "Do you have experience with
Kubernetes? It appeared in 14 matched jobs. ..."}`. The question appears in `GET /api/questions` (source `drafted`,
`answer_key: "facts_gap.kubernetes"`, no suggestion). Answering it with the existing `POST /api/question/<id>`:
"No" records a decline; a short description is appended to `<data>/data/facts_additions.md` for the user to merge into
facts.yaml (`{"ok": true, "saved_as": "data/facts_additions.md", "note": "..."}`); a bare "Yes" returns 400 asking for a
description. Nothing is ever written to facts.yaml.

### Scoring language
Show the resume score as **Requirement coverage** (with "parse check"), never "ATS score". Every score report
(`ats` in `/api/job/<id>`, task results, `ats_report`) now carries `label: "Requirement coverage"` and `explain` (one
paragraph for a tooltip), plus `parse_ok`. Keys and DB columns keep their old names (`score`, `ats_before`, `ats_after`,
`ats_score`, `min_ats_after`). `parse_checks` gains `no_ai_instructions` and (for PDFs) `no_hidden_text`; when either fails
the report has `score: 0`, `coverage_ignoring_hidden_text`, `blocked` (a sentence), `hidden_text`
(`{ok, method, issues: [{kind: "invisible_text"|"tiny_text"|"off_page"|"ai_instructions", page, words, sample}], summary}`)
and/or `ai_instructions` (the phrases). Rendering refuses such PDFs (`render.HiddenTextError`), so tailored resumes never have them.

## Job quality
`scripts/features/job_quality.py`. Runs on every `jh.py add` (after the hard filters) and on `jh.py recheck [--all]`.
New columns on job rows (`GET /api/job/<id>` returns them; JSON columns are strings there, parsed in the route below):
- `risk`: `low` | `medium` | `high`. `risk_flags` (JSON): `[{code, text, evidence, severity: "low"|"medium"|"high", kind: "scam"|"ghost"}]`.
  codes: `off_platform_interview` (high), `off_platform_chat`, `fee_requested` (high), `bank_details` (high), `id_documents`,
  `free_mail_recruiter` (medium for an established company, else low), `salary_outlier`, `vague_urgent`, `stale`,
  `ghost_repost`, `not_on_careers_page`. High = any high flag or two medium scam flags → status `filtered_out`,
  `status_reason` "possible scam: …". Medium: kept; show a warning chip with the flag texts.
- `eligibility`: `ok` | `unknown` | `fail`. `knockouts` (JSON): `[{kind, requirement, status: "met"|"unmet"|"unknown",
  source_text, strict, blocking, why}]`; kinds `nationals_only`, `citizenship`, `work_authorization`, `clearance`, `license`,
  `degree`, `certification`, `language`, `years`, `location`. Fail → `filtered_out`, reason "not eligible: …".
  Unknown: kept; show "check: <requirement>" (it becomes a question only if a form asks it).
- `dupe_of`: canonical job id when this row is the same posting on another board (status `duplicate`).
- `sources` (JSON, on the canonical job): `[{job_id, platform, url, apply_url, apply_type, route}]`, route
  `employer` | `regional` | `indeed` | `board` | `linkedin`. `apply_url` on the canonical job is the best route
  (employer site/ATS > Bayt/GulfTalent/Naukri Gulf > Indeed > other boards > LinkedIn).
- `careers_url`, `careers_status` (`listed` | `not_listed`): set with `jh.py careers <id> <url> [--not-listed]`.

`GET /api/queue` rows (order shared with `jh.py queue` via `rules.queue_order`): approved first, then
`rank = fit − 3 × (family priority − 1) − 0.25 × min(hours since posting, 96) − 5 if risk is medium`. Each row adds
`posted_hours` (from `posted_at`, else `found_at`), `apply_by` (posting time + 48 h, or 24 h after it was found if that is later; ISO), `age_basis`
(`posted_at` | `found_at`), `rank`, `risk`, `eligibility`. Suggested UI: "posted 5 h ago · apply by Thu 20:00", red when past.

`GET /api/job/<id>/quality[?live=1]` →
```json
{"id": "linkedin:1", "title": "...", "company": "...", "status": "new", "status_reason": null,
 "risk": "medium", "risk_flags": [{"code": "off_platform_chat", "severity": "medium", "kind": "scam", "text": "...", "evidence": "..."}],
 "eligibility": "unknown", "knockouts": [{"kind": "nationals_only", "requirement": "nationals only: kuwait", "status": "unknown",
   "source_text": "Kuwaiti nationals only.", "strict": true, "blocking": false, "why": "nationality not set in answers.yaml"}],
 "computed": "stored",                        // "live" = computed now (older rows, or ?live=1), not saved
 "posted_hours": 7.5, "apply_by": "2026-12-19T20:00+03:00", "age_basis": "posted_at",
 "dupe_of": null, "duplicates": ["bayt:123"], "sources": [...], "url": "...", "apply_url": "...", "apply_route": "regional",
 "careers_url": null, "careers_status": null}
```

## Pipeline, answer bank, export

### Pipeline (features/pipeline.py)
Stages in board order: `applied → screening → interview → final → offer → accepted`; closed: `rejected | withdrawn | ghosted`.
`ghosted` is only suggested (applied, no reply for `pipeline.ghost_after_days` in profile.yaml, default 30, no pending
interview), never set automatically. New job columns: `stage`, `stage_at`, `next_step`, `next_step_at`, `contact`
(also in `GET /api/job/<id>`).

Outcome compatibility: moving a stage sets `outcome` when it disagrees (applied/ghosted → `no_response`, screening →
`assessment`, interview/final → `interview`, offer/accepted → `offer`, rejected → `rejected`; withdrawn leaves it). An
outcome recorded later than the stage (`jh.py outcome`, the `outcome` job action) shows as its stage (no_response/received
→ applied, assessment → screening, interview, offer, rejected) unless it agrees with the stored stage. Every move logs an
event `stage` `{"from", "to", "note"?, "outcome"?}`; when the outcome changes, or the job enters `interview`, feature
`after_outcome` hooks run (follow-ups, interview prep pack) and their results come back under `hooks`.

`GET /api/pipeline[?q=text&ghost_days=N]` →
```json
{"columns": [{"stage": "applied", "label": "Applied", "closed": false, "count": 2,
              "jobs": [{"id", "title", "company", "platform", "location", "url", "status", "applied_at",
                        "stage", "stage_at", "days_in_stage": 4, "outcome", "next_step", "next_step_at", "contact",
                        "interviews_count": 1, "fit": 82, "resume_url": "/files/out/...pdf", "suggest_ghosted": false}]}],
 "counts": {"applied": 2, "screening": 0, ...}, "total": 5, "active": 3, "ghost_after_days": 30,
 "suggest_ghosted": ["linkedin:123"], "stages": [...], "closed_stages": [...], "labels": {"final": "Final round", ...},
 "kinds": ["phone", "video", "onsite", "take_home", "other"], "results": ["pending", "passed", "failed", "cancelled"]}
```
Open columns sort by `next_step_at` (soonest first), then longest in stage; closed columns newest first.

`POST /api/job/<id>/stage` `{"stage": "interview", "note"?, "next_step"?, "next_step_at"?, "contact"?}` →
`{"ok": true, "id", "from": "screening", "stage": "interview", "outcome": "interview", "hooks"?: {...}}`
(`{"ok": true, "unchanged": true}` when already there; `"undone": true` when it takes back a move made in the last 24 hours:
stage date, outcome, next step and automatic follow-ups return to what they were). Unknown stage → 400. Aliases accepted ("Final round", "screen", "hired").
`POST /api/job/<id>/next-step` `{"next_step"?, "next_step_at"?, "contact"?}` (empty string clears) → `{"ok", "next_step", "next_step_at", "contact"}`.
`GET /api/job/<id>/interviews` → `{"job_id", "title", "company", "stage", "stage_at", "next_step", "next_step_at", "contact",
"interviews": [{"id", "job_id", "round", "kind", "at", "with_whom", "notes", "result", "created_at", "updated_at", "label": "Round 1: Video"}]}`.
`POST /api/job/<id>/interviews` `{"at": "2027-01-05T10:00", "kind": "video", "with_whom"?, "round"?, "notes"?}` →
`{"ok": true, "interview": {...}, "suggested_stage"?: "interview"}`. `at` is ISO date or date/time (stored with the local
offset); `round` defaults to the next number. The earliest upcoming pending interview becomes the job's
`next_step`/`next_step_at` unless the user set a later-dated next step by hand.
`POST /api/interviews/<iid>` `{"at"?, "kind"?, "with_whom"?, "round"?, "notes"?, "result"?}` → `{"ok": true, "interview": {...}}`.
`POST /api/interviews/<iid>/delete` `{}` → `{"ok": true, "deleted": iid}`. Interview changes log event `interview` `{"action", "interview_id", ...}`.

### Answer bank (features/qa.py)
`GET /api/answers` →
```json
{"sections": [{"key": "work_authorization", "label": "Work authorization",
               "items": [{"key": "work_authorization.us_authorized", "label": "Work authorization in US",
                          "value": "ASK", "type": "text"|"long_text"|"list"|"number"|"bool", "is_ask": true, "empty": false,
                          "hint": "comment from answers.yaml" | null,
                          "source": {"source": "you", "evidence": "...", "at": "..."} | null}]}],
 "learned": [{"id": "<norm>", "norm": "<norm>", "question", "answer", "options": ["Yes", "No"] | null,
              "source": "you"|"form"|"imported", "created_at", "updated_at", "uses": 3}],
 "open_questions": [<same rows as GET /api/questions>],
 "counts": {"structured": 52, "ask": 30, "learned": 4, "open_questions": 1},
 "labels": {"sections": {"work_authorization": "Work authorization", ...}, "leaves": {"notice_period": "notice period", ...}},
 "threshold": 0.72}
```
Labels are computed in Python (`qa.label(key)`, `qa.LABELS`); `GET /api/answers/labels` returns just the label maps, so the
"Saves to: …" text can use the same wording. `uses` = form questions with the same meaning. `source`: `you` (written on the
dashboard/chat), `form` (answered from a form question), `imported` (already in the file).

`POST /api/answers` `{"question", "answer", "options"?}` → `{"ok": true, "entry": {...}, "answered_open"?: {"answered_questions", "unblocked_jobs"}}`
(open form questions with the same meaning are answered too), or, when a saved question means the same
(`answers.similarity ≥ threshold`: the same meaning in other words, never just alike): `{"ok": false, "duplicate_of": {<learned entry>}, "score": 0.8, "message"}` → offer to update that one.
`POST /api/answers/update` `{"key": "availability.notice_period", "answer": "30 days"}` (structured; comments kept) or
`{"norm": "<id>", "answer", "question"?, "options"?}` (learned; a new wording that collides returns `duplicate_of`).
`POST /api/answers/clear` `{"key"}` → sets a structured key back to `ASK`. `POST /api/answers/delete` `{"norm"}` removes a
learned entry; `{"key"}` → 400 (structured answers are cleared, never deleted).
`POST /api/questions` `{"question", "answer"?, "job_id"?, "options"?, "field_type"?}` logs a question by hand → `{"ok", "id", "open": true}`
(with a job it is `needs_you` for that job, else a non-blocking open question), or with an answer it is saved to the
bank at once → `{"ok", "id", "saved_as", "answered_questions", "unblocked_jobs"}`. Answer open ones with the existing
`POST /api/question/<id>` `{"answer"}`.

### Export (features/export.py)
`GET /api/export?view=<view>&format=md|json[&filters]` → a file download (`Content-Disposition: attachment;
filename="<view>-YYYY-MM-DD.<md|json>"`). Use a plain link / `window.location`, not `fetch` + JSON. Bad view/format → 400.
Feature routes can return `{"__download__": {"filename", "mime", "body": "<text>"}}`; the server sends it as an attachment.

| view | filters | items |
|---|---|---|
| `applied` | since, until (applied_at), platform, q, stage, outcome | id, applied_at, title, company, platform, location, work_mode, url, fit, ats, resume, resume_template, stage, stage_at, outcome, outcome_at, next_step, next_step_at, contact |
| `pipeline` | q, stage | {stage, label, closed, count, jobs[]} |
| `jobs` | status (also groups applied/needs_you/pipeline/closed, comma list), platform, q, since, until (found_at), limit | id, status, status_reason, title, company, platform, location, work_mode, salary_text, posted_at, found_at, fit_score, ats_after, applied_at, outcome, url |
| `questions` | state=open\|answered\|all, job, q | id, state (open/answered/logged), question, answer, source, options, job_id, title, company, answer_key, ts |
| `answers` | – | section, section_label, key, label, question, answer, type, is_ask, source, updated_at (+ options, uses for learned) |
| `resumes` | kind, job | id, kind, name, title, template, pdf_path, path (absolute), exists, pages, ats_score, ats_before, job_id, job_title, company, created_at |
| `followups` | all=1, job | id, job_id, title, company, kind, status, due_at, channel, draft, done_at, created_at (empty when the feature is absent) |
| `receipts` | job (one; 404 if none) | job_id, status, started_at, finished_at, applied_at, job (posting snapshot), fields[], confirmation_text, files (absolute paths) |
| `insights` | – | tables: {name, title, columns, rows} for kpi, funnel, by_platform, by_family, by_mode, daily, status_counts, filtered_reasons, pipeline |
| `activity` | since, until, kind, job, limit (default 2000) | id, ts, kind, job_id, title, company, detail |

JSON (version 1): `{"view", "version": 1, "exported_at": "<ISO local>", "filters": {<applied filters>}, "count", "items": [...]}`;
item keys always appear in the order above; timestamps stay ISO 8601. Markdown: `# <Title>`, an "Exported … · N items"
line, then headings and tables with dates in local time (`2026-12-18 14:05`); receipts read as an application record
(details, fields sent, confirmation, the posting's description).
CLI: `jh.py export <view> [--format md|json] [--out file] [--<filter> value]` writes `<home>/exports/<view>-<date>.<ext>`.

## Learning, regions, nationalization, salary, privacy, cost

`GET /api/learning?days=<optional window>` → reply and interview rates by segment, and targeting suggestions
```json
{"applications": 20, "waiting": 3 (sent under 7 days ago, no answer yet: not in the rates), "days": null,
 "overall": {"replies": 10, "interviews": 5, "reply_rate": 50.0, "interview_rate": 25.0},
 "segments": {"platform": {"label": "Source", "segments": [{"value": "bayt", "n": 10, "replies": 10, "interviews": 5,
     "reply_rate": 100.0, "interview_rate": 50.0, "rest_reply_rate": 0.0, "rest_interview_rate": 0.0,
     "reply_flag": "better"|"worse"|null, "interview_flag": "better"|"worse"|null}]},
   "family": {...}, "variant": {...}, "template": {...}, "fit_band": {...}, "coverage_band": {...},
   "age_band": {...}, "weekday": {...}},
 "flagged": [{"dimension": "platform", "label": "Source", "value": "bayt", "n": 10, "metric": "interview",
              "flag": "better", "rate": 50.0, "rest_rate": 0.0}],
 "suggestions": [{"text": "Interviews come mostly from Bayt and fit >= 85 (...); consider raising shortlist_fit to 80 (now 65).",
                  "segments": ["fit_band", "platform"], "setting": "thresholds.shortlist_fit", "current": 65, "proposed": 80}],
 "thresholds": {"min_segment": 5, "min_applications": 15, "min_diff_points": 10, "min_ratio": 1.5},
 "schedule": {"due": true, "applications": 20, "days_since_last": null, "reason": "ready"},
 "note": "Suggestions only: nothing is changed automatically..."}
```
Bands: fit `>= 85` | `75-84` | `< 75`; coverage (ats_after) `>= 80` | `60-79` | `< 60`; age at apply `< 24 h` | `1-3 days` |
`> 3 days`. Reply = rejected/assessment/interview/offer (or pipeline stage screening and later); interview =
assessment/interview/offer (stage screening, interview, final, offer, accepted). `suggestions` is empty below 15
applications. A suggestion with `setting` can be offered as a one-click change through `POST /api/settings`, only on
the user's click. CLI: `learn [--days N] [--due] [--mark-shown]`.

Country packs: `examples/profile-<uk|germany|india|australia|uae|saudi-arabia|singapore|netherlands|us-remote|kuwait-gulf>.yaml`,
notes in `skills/job-hunt/references/regions.md` (no API; setup copies one).

`GET /api/nationalization` → `{"file", "countries": [{"key": "saudi_arabia", "name", "scheme", "authority",
"rules": [{"id", "family", "percent", "min_staff", "level": "high"|"medium"|"low"|"note", "note", "as_of", "source", "verified"?}]}],
"warnings": ["... last checked 2026-12-18 (200 days ago); re-check <source> ..."], "your_nationality": "Indian"|null,
"nationality_known": true, "note"}`.
`GET /api/job/<id>/nationalization` → `{"id", "nat_status": "ok"|"soft"|"unknown"|"restricted"|"eligible",
"flags": [{"code": "nationals_only"|"quota"|"preferred", "severity": "filter"|"ask"|"info"|"soft", "text", "evidence"?,
"countries"?, "rule"?, "percent"?, "note"?, "as_of"?, "source"?, "stale"?}], "computed": "stored"|"live", "warnings"}`.
Job rows gain `nat_status`, `nat_flags` (JSON). `restricted` jobs are `filtered_out` with reason `nationals only (<Country>)`;
`unknown` = a nationals-only post while the user's nationality is not set (profile.yaml `candidate.nationality` or
answers.yaml `identity.nationality`): show "Set your nationality" rather than hiding the job. CLI: `nationalization`,
`nat-check <id> | --all`.

`GET /api/job/<id>/salary?period=month|year` → `{"id", "salary_check": "below_floor"|"near_floor"|"ok"|"above_market"|"unknown",
"salary_note", "salary": {"text", "currency", "period", "min", "max", "monthly_min", "monthly_max", "period_assumed"?} | null,
"expected": {"answer": "18,000 AED" | null, "needs_you": false, "source": "answers.yaml compensation.expected_onsite_monthly",
"period", "amount_monthly"?, "currency"?, "warning"?, "note"?}}`. Job rows gain `salary_check`, `salary_note` (set on add).
CLI: `salary-check <id> | --all`, `salary-parse '<text>'`, `expected-salary [<id>] [--period year] [--mode remote|onsite]`.

`POST /api/job/<id>/ats-diff` `{"parsed": {"First Name": "...", "Work Experience": [{"title", "company", "start", "end"}], ...}}`
→ `{"id", "ok", "mismatches": [{"field", "parsed", "expected", "source", "fix"}], "matches": [...], "missing": [...],
"unchecked": [{"field", "parsed", "why"}], "summary"}`. CLI: `ats-diff <id> --json '<parsed fields>'` (exit 2 on mismatches).

Studio task kind `profile_align`: `POST /api/tasks {"kind": "profile_align", "linkedin_url"?: "...", "linkedin_text"?: "...",
"families"?: ["product"]}` → result `{"notes", "path": "studio/profile_align/2026-12-18.md", "mismatches": 3,
"linkedin_read": true|false, "warnings"}` (no `resume_id`; open the file at `/files/studio/profile_align/...`).

`GET /api/privacy` →
```json
{"home": "/Users/x/JobHunt", "total": {"files": 120, "bytes": 5400000},
 "stored": [{"kind": "jobs"|"events"|"receipts"|"job_files"|"resumes"|"uploads"|"studio"|"answers"|"facts"|"exports"|"trash",
             "label", "path", "files", "bytes", "count"?, "part_of"?: "jobs", "questions"?}],
 "leaves": [{"what": "Prompts and files Claude reads when you run tasks", "detail"}, ...],
 "retention": "Everything stays on this computer until you remove it ...",
 "wipe": [{"what": "receipts", "confirm": "WIPE RECEIPTS", "moves": "out/<job>/receipt/ folders"}, ...]}
```
`POST /api/privacy/wipe` `{"what": "receipts"|"studio"|"uploads"|"jobs"|"all", "confirm": "WIPE RECEIPTS"}` →
`{"ok": true, "what", "moved": ["out/linkedin_1/receipt"], "trash": "<home>/.trash/20261218-101500", "note"}`; a wrong
phrase → 400 and nothing moves. Wipe moves to `<home>/.trash/<timestamp>/` (recoverable; never deletes). Ask the user to
type the phrase; never pre-fill it. `all` moves everything except `.trash/` and `exports/` (setup must run again).
`POST /api/privacy/export-all` `{}` → `{"ok": true, "path", "url": "/files/exports/job-hunt-export-20261218-101500.zip",
"files", "bytes", "excluded": [".trash", "exports"]}`. CLI: `privacy`, `wipe --what W --confirm "WIPE W"`, `export-all`.

`GET /api/cost?days=30` →
```json
{"days": 30, "since": "2026-11-19",
 "totals": {"tasks": 3, "input_tokens": 4800, "output_tokens": 1200, "cache_read_tokens": 300, "cache_creation_tokens": 30,
            "cost_usd": 1.0, "duration_ms": 3000, "runs": 2},
 "by_day": [{"day": "2026-12-18", "tasks": 3, "input_tokens", "output_tokens", "cost_usd", "runs": {"daily": 2}}],
 "by_kind": [{"kind": "tailor", "tasks": 2, "cost_usd": 0.4, "avg_cost_usd": 0.2, "avg_tokens": 1050, ...}],
 "runs_by_kind": {"daily": 2}, "studio_tasks": {"tailor": 2, "improve": 1}, "unmeasured_tasks": 0,
 "avg_cost_per_task_usd": 0.3333,
 "note": "Costs are what the same usage would cost at Anthropic API prices ... With a Claude subscription you are not billed per token ..."}
```
Measured from each Studio task's `claude -p` result event (`usage`, `total_cost_usd`); daily/apply runs in the user's own
Claude Code session are counted, not measured. CLI: `cost [days]`.
