# Applying

Only in `apply` mode, after the user's go-ahead in this conversation for the listed jobs.

Before the first job on each platform: `JH health <platform>`. If its status is `cooling_down`, `paused` or `needs_login`,
skip that platform's jobs this session and tell the user why and until when (`until`). `ramping` = new on this platform:
the gate allows only `cap_today` applications today.

## Per job
1. `JH gate <id>` (JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`) — if not ok, report the reasons, skip, next job. Never bypass.
2. `JH show <id>` for url, apply_url, apply_type, resume path (relative to the data folder, `JH where`), fit reasons,
   `risk_flags` and `knockouts`. Knockouts with status `unknown` are not questions yet: if the form asks one, answer it
   from answers.yaml or log it as `needs_you` like any other unknown question.
3. Open `apply_url` if it is set (the preferred route: the employer's own site/ATS, chosen across boards), else the job URL, in the Chrome tab. If the job is closed ("No longer accepting applications", 404): `JH status <id> closed`.
4. Fill the form (rules below). Attach the tailored PDF with `mcp__claude-in-chrome__file_upload`
   (absolute path: data folder + `/` + resume_path). Never click file inputs (that opens a native dialog).
5. Before the final submit, read back every field on the review step and compare with answers.yaml / profile.
   Wrong or unknown → fix it, or stop: `JH status <id> needs_you '<why>'`.
   **Receipt:** a passing gate already saved the job snapshot and a copy of the resume in `out/<job>/receipt/`
   (gate output `receipt`; if it is missing, run `JH receipt-start <id>`). As you fill the form, log every field you
   set: `JH receipt-field <id> '<label as shown>' '<value sent>' --source bank|learned|drafted|facts`
   (or all at once on the review step: `JH receipt-field <id> --json '[{"label":..,"value":..,"source":..}]'`).
   Never log passwords or one-time codes (you never type them; such labels are stored as `[redacted]` anyway).
6. Click Submit. Wait for the confirmation. Save a screenshot (`computer` screenshot with save_to_disk) and copy the confirmation text.
7. `JH applied <id> '<confirmation text>' '<screenshot path>'`. This also finishes the receipt (confirmation, screenshot,
   cover letter, logged questions); `JH receipt <id>` shows it.
8. Make sure every question on the form was logged (see below).
9. Wait 45–120 s, next job.

**Platform signals.** A CAPTCHA, "verify it's you", security check, rate-limit or "unusual activity" notice, an Easy Apply
limit, an account warning or a login wall → stop that platform at once (never try to solve or bypass it), record it with
`JH health-event <platform> <captcha|verification|rate_limit|easy_apply_limit|warning|login_wall> '<what the page said>'`,
mark the current job `needs_you`, and move on to other platforms. The gate then keeps the platform cooling down until
midnight (48 h and a halved cap after two signals in 7 days; until the user signs in again for a login wall).
After the user signs in again, `JH health-event <platform> ok_session`.

If anything fails mid-way: `JH status <id> failed '<what happened>'` (or `needs_you` if a human can finish it), close any open modal (discard draft) and continue.

## Answering questions (all platforms)
Source order: `answers.yaml` (identity, work_authorization, availability, compensation, education, experience, languages)
→ saved answers (`JH answer-lookup '<question>' --options '<json list of choices, if any>'`: matches reworded questions
the user answered before) → facts in facts.yaml → otherwise stop.

**Log every question** that isn't a plain contact field, so the answer bank grows:
`JH question <id> '<question exactly as shown>' '<answer>' <bank|learned|drafted|needs_you> --options '<choices json>' --type <select|radio|text|number|checkbox|textarea>`.
- Answered from answers.yaml → `bank`; from `answer-lookup` → `learned`; written by you from facts.yaml → `drafted` (the user confirms it later).
- Unknown → `needs_you` with an empty answer. If the response has `already_answered`, use that answer and keep going.
  Otherwise set the job `JH status <id> needs_you 'question: <short question>'` and move to the next job.
  When the user answers it (dashboard or chat: `JH answer <question_id> '<answer>'`), it's saved for all future forms and
  the jobs waiting on it return to the ready queue automatically.
- Contact fields: identity block exactly (phone country code from `identity.phone_country_code`).
- Years of experience with X: `experience.years_by_skill` (nearest matching key). Total years: `experience.total_years`.
  Dropdown ranges: pick the range containing the number. Never round up beyond the bank.
- Work authorization / sponsorship: separate the three kinds before answering —
  "authorized to work in <country>?", "require sponsorship/visa?", "citizen/national of <country>?".
  Use `work_authorization`. Any value `ASK` → needs_you.
- Salary: `JH expected-salary <id> [--period year]` gives the user's own expectation from `compensation.expected_*`
  (yearly = monthly × 12 when the form asks per year). `needs_you: true` and the field is required → needs_you; never
  invent or estimate a number, and never enter one below profile.yaml floors (`warning` in the output).
- Notice period / start date: `availability`. `ASK` + required → needs_you.
- Education: exactly as in facts.yaml / answers.yaml `education` (e.g. a diploma is not a bachelor's degree).
- Certifications: only those in facts.yaml; anything else = No.
- Languages: answers.yaml `languages`.
- Yes/No about skills: Yes only if facts.yaml clearly supports it; otherwise No. Never default to Yes.
- Match dropdown/radio options by whole words; check you did not land on a negated option ("No", "Not authorized").
- Free-text "Why are you interested / Tell us about yourself": 2–4 sentences from the tailored summary and the job's needs. Facts only.
- Cover letter field: per answers.yaml `cover_letter.policy` (default: required, or optional with fit ≥ 80) → write per tailoring.md §4; otherwise leave empty.
- EEO / gender / ethnicity / disability / veteran: "Prefer not to say"/"Decline" when available; if required with no decline option → needs_you.
- Consent: privacy-notice acknowledgements Yes; marketing opt-ins No; "I certify the information is accurate" only after all answers came from the bank.

## LinkedIn Easy Apply
- Button: "Easy Apply" in the job top card (not "Apply" with external icon → that is external).
- Modal steps: Contact info → Resume → (Additional questions)… → Review → "Submit application".
- Resume step: upload the tailored PDF ("Upload resume"); make sure the uploaded file is the selected one.
- Uncheck "Follow <company>" on the review step.
- Confirmation: "Your application was sent to <company>" (or "Application sent"). That text is the evidence.
- "You've reached today's Easy Apply limit" / security check → stop all LinkedIn applying today, mark the job `needs_you`,
  `JH health-event linkedin easy_apply_limit` (or `verification`).

## Bayt
- "Apply" / "Easy Apply" on the job page. Bayt uses the profile CV by default: choose "upload a new CV" and attach the tailored PDF when offered; otherwise note in the run summary that Bayt used the profile CV.
- Screening questions may appear in a modal. Confirmation page/message "You have successfully applied" or the job showing "Applied".

## GulfTalent / Naukri Gulf
- Easy Apply uses the profile CV; attach the tailored PDF when an upload field exists. Answer questionnaires per rules above.
- Confirmation: "applied successfully" message or "Applied" badge on the job.

## Indeed
- "Apply now" (Indeed Apply) → multi-step; "Apply on company site" → external.
- Any verification/CAPTCHA → needs_you, stop Indeed for the day, `JH health-event indeed captcha`.

## External ATS
Employer portals (Workday, iCIMS, Taleo, SuccessFactors, Greenhouse, Lever, Ashby, SmartRecruiters, Workable):
follow `external-ats.md`: the user signs in or creates the account, Claude fills from facts, checks what the ATS
parsed with `JH ats-diff`, shows the user the field diff and stops before Submit unless the user approved this job here.

| ATS | Notes |
|---|---|
| Greenhouse (`boards.greenhouse.io`, `job-boards.greenhouse.io`) | Single page. Resume upload + fields + custom questions. Submit → "Thank you for applying". |
| Lever (`jobs.lever.co`) | "Apply for this job" → single page; resume upload auto-parses — re-check every field after parsing. |
| Ashby (`jobs.ashbyhq.com`) | Single page, autofill from resume; re-check parsed values. |
| Workable (`apply.workable.com`) | Single/multi page, no account. |
| SmartRecruiters, Recruitee, Teamtailor, BambooHR, Zoho Recruit | Usually no account; proceed if no login wall. |
| Workday, Taleo, SuccessFactors, iCIMS, Oracle | Require an account: the user signs in or creates it (never Claude), then `external-ats.md`. User not here → needs_you ("sign in to <site>"). |
| Email apply ("send CV to …") | Do not send email. needs_you with the address. |
| Any login, CAPTCHA, phone/OTP verification | needs_you. |
