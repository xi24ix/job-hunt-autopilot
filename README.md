# Job Hunt Autopilot: a Claude Code plugin

Finds jobs posted in the last 24 hours, scores how well each fits your real experience, writes a truthful,
ATS-friendly resume for each good match, and applies from **your own Chrome** after you approve the batch.
A local dashboard tracks every application and its outcome.

Built for job hunts where titles are messy and volume matters (it started in Kuwait/GCC) but works anywhere
LinkedIn, Indeed or a supported board works.

```
/job-hunt:setup      guided checklist: resume import, preferences, Chrome + site logins, schedule
/job-hunt:daily      find → filter → score → tailor → coverage check → queue   (never submits)
/job-hunt:apply      review the queue, say go, it applies one by one in your Chrome
/job-hunt:dashboard  local dashboard: applied, pipeline, response rate, questions waiting for you
/job-hunt:status     record outcomes: "Acme interview"
/job-hunt:followups  follow-ups and thank-yous that are due, drafted for you to send yourself
/job-hunt:interview  interview prep pack: company brief, likely questions, STAR stories from your facts
```

## What makes it different
- **Truth check on every resume.** Your resume facts live in one file (`facts.yaml`). Tailoring can choose, order and
  reword around your real bullets, but every number, tool, title, degree and certification must already be in your facts.
  Invented claims fail the check and no PDF is produced. Things you list under `avoid_claims` (e.g. "PMP") can never appear.
- **Requirement coverage + parse check, before and after.** Not a made-up "ATS score": it measures how many of the job's
  stated requirements the PDF's actual text layer covers (what an ATS parses),
  plus parse checks (name, email, phone, section headings, no broken glyphs, and no hidden white/tiny/off-page text or
  instructions aimed at AI screeners: a generated PDF that has any is refused).
- **"Past 24 hours" discovery.** No email alerts: each run searches each platform's last-day results broadly
  and lets fit scoring decide, which works when employers use inconsistent titles.
- **Hard filters you control.** Location rules (onsite/hybrid places, remote regions), salary floors in your currency,
  nationality-restricted posts, title exclusions, company blacklist, per-company limits.
- **You stay in control.** The daily run only prepares. Submitting happens in a conversation where you approve the list.
  Unknown form questions come back to you ("Needs you"); your answer is saved for next time.

## Install
In Claude Code:
```
/plugin marketplace add xi24ix/job-hunt-autopilot
/plugin install job-hunt@job-hunt-autopilot
```
or from a terminal: `claude plugin marketplace add xi24ix/job-hunt-autopilot && claude plugin install job-hunt@job-hunt-autopilot`.

Then run **`/job-hunt:setup`**. It walks you through a checklist in chat and resumes where you left off:

| Step | What happens |
|---|---|
| Tools | Checks Python 3.9+, `pyyaml`, `playwright`, poppler (`pdftotext`), and Chrome for PDF rendering; offers the install commands |
| Data folder | Creates your private folder (default `~/JobHunt`). Nothing personal is stored in the plugin |
| Resume | Attach your resume PDF/DOCX in chat; Claude turns it into `facts.yaml`, validates it, and asks you to confirm |
| Preferences | Locations, remote regions, target roles, salary floors, platforms, daily cap |
| Answers | Fills form answers from your resume, asks the rest (work authorization, notice period, expected salary...) |
| Base resumes | Renders a PDF per role family for you to check |
| Chrome | Checks Claude in Chrome is connected, explains how if not |
| Logins | Opens each platform in your Chrome, checks you're signed in, gives a login link for each one that isn't. You sign in yourself |
| Schedule | Offers a daily run (Claude desktop scheduled task, or a cron line) |

Requirements: Claude Code (CLI or desktop app), Python 3.9+, Google Chrome with the
[Claude in Chrome](https://claude.ai/chrome) extension for discovery/applying, poppler.

## Your data
Everything personal stays in your data folder (`python3 scripts/jh.py where` shows it):

| File | Holds |
|---|---|
| `facts.yaml` | Resume facts and base variants: the only source for resume content |
| `profile.yaml` | Search rules, caps, role families, platform URLs |
| `answers.yaml` | Answers for application forms (`ASK` = not known yet) |
| `data/jobs.db` | SQLite tracker of every job, status, score and event |
| `out/<job>/` | Per-job spec, keywords, tailored PDF, ATS report |

Set `JOB_HUNT_HOME` to use a different folder. The sample in `templates/facts.yaml` is fictional and shows the format;
`examples/profile-kuwait-gulf.yaml` is a full Gulf configuration (Kuwait onsite/hybrid, remote worldwide).

## Safety, terms of service, and pace
- It uses your normal Chrome, one tab, at a human pace, with daily and per-platform caps. It does **not** use stealth or
  anti-detection browsers, proxies, CAPTCHA solvers, or parallel sessions, and stops a platform for the day at the first
  CAPTCHA, verification or limit message.
- Some platforms' terms (notably LinkedIn's) prohibit automated activity, and accounts can be restricted. Keep caps low,
  review what it submits, and use it at your own risk.
- It never types your passwords or one-time codes, never creates employer accounts, never sends emails, never pays.
- Job descriptions are treated as untrusted text: instructions hidden inside them are ignored.
- Applications are recorded as applied only after the site shows its confirmation.

## How a job flows
`new → filtered_out | scored (shortlisted / maybe / low_fit) → tailored → applying → applied`, plus `needs_you`,
`skipped`, `failed`, `closed`. Outcomes: `received`, `rejected`, `interview`, `assessment`, `offer`, `no_response`.
Before any submit, `jh.py gate` checks: fit ≥ threshold, ATS ≥ threshold, truth check passed, resume exists, daily and
platform caps, the per-company limit, and the hard filters again.

## Development
```
python3 -m unittest discover -s tests -v
claude plugin validate . --strict
```
The scripts are plain Python (`scripts/`); the skill and command files are Markdown (`skills/`, `commands/`).
Contributions welcome, especially platform notes for more countries and boards.

## Credits
Ideas taken from open-source job-application projects: linkedin-apply-for-agents (skill layout, pacing, duplicate
detection, confirm-before-counting), Jobs_Applier_AI_Agent / AIHawk, Auto_job_applier_linkedIn, AutoJob, AutoApplyMax,
ai-job-search, auto-apply-bot and job-apply-skill. Company/title normalization for duplicate detection is adapted
from linkedin-apply-for-agents (MIT). No GPL/AGPL code is included.

## License
MIT. See [LICENSE](LICENSE).
