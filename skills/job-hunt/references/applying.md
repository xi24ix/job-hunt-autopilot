# Applying

Only in `apply` mode, after the user's go-ahead in this conversation for the listed jobs.

## Per job
1. `JH gate <id>` (JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`) — if not ok, report the reasons, skip, next job. Never bypass.
2. `JH show <id>` for url, apply_type, resume path (relative to the data folder, `JH where`), fit reasons.
3. Open the job URL in the Chrome tab. If the job is closed ("No longer accepting applications", 404): `JH status <id> closed`.
4. Fill the form (rules below). Attach the tailored PDF with `mcp__claude-in-chrome__file_upload`
   (absolute path: data folder + `/` + resume_path). Never click file inputs (that opens a native dialog).
5. Before the final submit, read back every field on the review step and compare with answers.yaml / profile.
   Wrong or unknown → fix it, or stop: `JH status <id> needs_you '<why>'`.
6. Click Submit. Wait for the confirmation. Save a screenshot (`computer` screenshot with save_to_disk) and copy the confirmation text.
7. `JH applied <id> '<confirmation text>' '<screenshot path>'`.
8. Log any question you answered: `JH question <id> '<question>' '<answer>' bank|learned|drafted`.
9. Wait 45–120 s, next job.

If anything fails mid-way: `JH status <id> failed '<what happened>'` (or `needs_you` if a human can finish it), close any open modal (discard draft) and continue.

## Answering questions (all platforms)
Source order: `answers.yaml` (identity, work_authorization, availability, compensation, education, experience, languages, learned)
→ facts in facts.yaml → otherwise stop.
- Contact fields: identity block exactly (phone country code from `identity.phone_country_code`).
- Years of experience with X: `experience.years_by_skill` (nearest matching key). Total years: `experience.total_years`.
  Dropdown ranges: pick the range containing the number. Never round up beyond the bank.
- Work authorization / sponsorship: separate the three kinds before answering —
  "authorized to work in <country>?", "require sponsorship/visa?", "citizen/national of <country>?".
  Use `work_authorization`. Any value `ASK` → needs_you.
- Salary: `compensation.expected_*`. If `ASK` and the field is required → needs_you. Never enter a number below profile.yaml floors.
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
- New question you answered from facts.yaml → log as `drafted` so the user can confirm it on the dashboard.

## LinkedIn Easy Apply
- Button: "Easy Apply" in the job top card (not "Apply" with external icon → that is external).
- Modal steps: Contact info → Resume → (Additional questions)… → Review → "Submit application".
- Resume step: upload the tailored PDF ("Upload resume"); make sure the uploaded file is the selected one.
- Uncheck "Follow <company>" on the review step.
- Confirmation: "Your application was sent to <company>" (or "Application sent"). That text is the evidence.
- "You've reached today's Easy Apply limit" / security check → stop all LinkedIn applying today, mark the job `needs_you`.

## Bayt
- "Apply" / "Easy Apply" on the job page. Bayt uses the profile CV by default: choose "upload a new CV" and attach the tailored PDF when offered; otherwise note in the run summary that Bayt used the profile CV.
- Screening questions may appear in a modal. Confirmation page/message "You have successfully applied" or the job showing "Applied".

## GulfTalent / Naukri Gulf
- Easy Apply uses the profile CV; attach the tailored PDF when an upload field exists. Answer questionnaires per rules above.
- Confirmation: "applied successfully" message or "Applied" badge on the job.

## Indeed
- "Apply now" (Indeed Apply) → multi-step; "Apply on company site" → external.
- Any verification/CAPTCHA → needs_you, stop Indeed for the day.

## External ATS
| ATS | Notes |
|---|---|
| Greenhouse (`boards.greenhouse.io`, `job-boards.greenhouse.io`) | Single page. Resume upload + fields + custom questions. Submit → "Thank you for applying". |
| Lever (`jobs.lever.co`) | "Apply for this job" → single page; resume upload auto-parses — re-check every field after parsing. |
| Ashby (`jobs.ashbyhq.com`) | Single page, autofill from resume; re-check parsed values. |
| Workable (`apply.workable.com`) | Single/multi page, no account. |
| SmartRecruiters, Recruitee, Teamtailor, BambooHR, Zoho Recruit | Usually no account; proceed if no login wall. |
| Workday, Taleo, SuccessFactors, iCIMS, Oracle | Require an account → needs_you ("create account on <site>"). |
| Email apply ("send CV to …") | Do not send email. needs_you with the address. |
| Any login, CAPTCHA, phone/OTP verification | needs_you. |
