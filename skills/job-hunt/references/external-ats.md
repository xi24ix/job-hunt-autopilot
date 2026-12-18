# Assisted external ATS

For jobs whose "Apply" leads to an employer's applicant-tracking system (ATS) instead of an Easy Apply / Quick Apply
form. Only in `apply` mode, in the user's own Chrome, after `JH gate <id> --approved` passed (see `applying.md`).
JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`.

## Rules
1. **Accounts are the user's.** Many ATS portals need an account. Claude never creates an account, never types a
   password or one-time code, and never clicks "Sign in with Google/LinkedIn" for the user. When a login or sign-up
   wall appears, stop and ask: "This job uses <ATS> at <employer>. Please sign in or create the account in this tab,
   then tell me to continue." If the user is not in the conversation: `JH status <id> needs_you 'sign in to <ATS> at
   <employer>'` and move on.
2. **Fill only from facts.** Every value comes from answers.yaml, facts.yaml or saved answers (`JH answer-lookup`), as
   in `applying.md` → Answering questions. Unknown → `needs_you`, never a guess.
3. **Check what the ATS parsed.** Most portals parse the uploaded resume into fields (name, contact, work history,
   education). Parsers make mistakes: wrong dates, merged jobs, a title from one role on another, invented degrees.
4. **Show a field diff, then stop before Submit** unless the user approved this job in this conversation (the apply
   go-ahead for the listed jobs counts) and the diff is clean or fixed. When in doubt, show the diff and wait.
5. **No workarounds.** Social security, bank and card numbers are typed by the user only. CAPTCHA, phone/SMS verification, identity checks or assessments → stop; `needs_you`.

## Procedure
1. Open the apply link. Identify the ATS from the URL (table below). If a login or sign-up wall appears → rule 1.
2. Upload the tailored PDF (`mcp__claude-in-chrome__file_upload`, absolute path = data folder + `/` + resume_path).
   Prefer "upload resume" over "apply with LinkedIn/Indeed" (those import a profile that may differ from the facts).
3. Read back every parsed field (`get_page_text` / `read_page` on each step), including repeating sections
   (work experience, education). Build the JSON:
   `{"First Name": "...", "Last Name": "...", "Email": "...", "Phone": "...", "City": "...",
     "Work Experience": [{"title": "...", "company": "...", "start": "...", "end": "..."}],
     "Education": [{"school": "...", "degree": "...", "end": "..."}]}`
4. `JH ats-diff <id> --json '<that json>'` (or `--json @<file>` when names contain apostrophes) → `mismatches` (parsed vs facts, with `fix`), `missing` (contact fields
   and roles from your facts that the form does not list), `unchecked`.
   Exit code 2 = there are mismatches.
5. Fix every mismatch in the form (edit the field to the `expected` value; delete work-history entries that are not
   in facts.yaml). Fill the remaining questions from the answer bank, logging each with `JH receipt-field` and
   `JH question` as in `applying.md`.
6. Show the user a short diff before submitting:
   ```
   <employer> · <title> (<ATS>)
   Fixed: Last name "Candidat" → "Candidate"; Contoso start "2016-06" → "Jun 2017"
   Removed: "CTO at Invented Corp" (not in your facts)
   Left for you: "Desired start date" (no saved answer)
   ```
   Run `ats-diff` again on the corrected values; it should report `ok: true`.
7. Submit only when rule 4 allows it. Then follow `applying.md` steps 6–9 (confirmation, `JH applied`, receipt).
   Otherwise leave the form filled (do not submit), `JH status <id> needs_you 'review ATS form: <what is left>'`.

## ATS notes
| ATS | How to recognise | Account | Notes |
|---|---|---|---|
| Workday | `*.myworkdayjobs.com`, `wd1/wd3/wd5` | Yes, per employer | Multi-step: My Information → My Experience (parsed from resume) → Questions → Voluntary Disclosures → Review. Work history parsing often splits or merges roles; dates are month/year pickers. |
| iCIMS | `careers-<employer>.icims.com` | Usually | Resume parse fills a profile; check every section; frames inside the page. |
| Taleo (Oracle) | `*.taleo.net` | Yes | Long multi-page forms; some fields reset on "Back". Save and continue on each page. |
| SuccessFactors (SAP) | `career*.successfactors.com`, `jobs.sap.com`-style | Yes | Profile import from resume; check education and languages. |
| Oracle Recruiting Cloud | `*.oraclecloud.com/hcmUI/CandidateExperience` | Email + one-time code | The user enters the code. |
| Greenhouse | `boards.greenhouse.io`, `job-boards.greenhouse.io` | No | Single page; custom questions at the end. |
| Lever | `jobs.lever.co` | No | Resume upload auto-fills name, email, phone, current company: re-check them. |
| Ashby | `jobs.ashbyhq.com` | No | Autofill from resume; re-check parsed values. |
| SmartRecruiters | `jobs.smartrecruiters.com` | Optional | "Apply with resume" parses work history; check dates. |
| Workable | `apply.workable.com` | No | Single or multi page; resume parse fills summary and experience. |

`ats-diff` compares: names, email, phone (digits), city/country, LinkedIn/website, current title and company, total
years (the parsed number may not exceed answers.yaml), work history (title, company, start, end) and education (school,
degree, end year). Fields it cannot check are listed under `unchecked`: fill those from the answer bank as usual.
