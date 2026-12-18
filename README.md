<div align="center">

<img src=".claude-plugin/icon.png" width="112" alt="Job Hunt Autopilot icon">

# Job Hunt Autopilot

**Your job hunt on autopilot, without the spam.**<br>
A Claude Code plugin that finds fresh jobs, writes a truthful resume for each good match, applies from your own
Chrome after you approve, and gets you ready for the interview.

[![Version](https://img.shields.io/badge/version-0.4.0-1f3a5f)](CHANGELOG.md)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-d97757)](https://docs.claude.com/en/docs/claude-code/plugins)
[![License: MIT](https://img.shields.io/badge/license-MIT-2e7d5b)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-335%20passing-2e7d5b)](tests)
[![Local first](https://img.shields.io/badge/data-stays%20on%20your%20machine-555)](#-your-data-stays-yours)

[Install](#-install) · [Features](#-features) · [How it works](#%EF%B8%8F-how-it-works) · [Interview prep](#-prepare-for-interview) · [Resume Studio](#-resume-studio) · [Safety](#%EF%B8%8F-safety-and-honesty) · [Roadmap](docs/ROADMAP.md)

<img src="docs/screenshots/dashboard-overview-light.png" alt="Dashboard: Apply now queue, key figures and live activity" width="100%">

</div>

---

## Why this exists

Auto-apply tools send hundreds of generic applications and get poor results; some invent experience. The evidence
points the other way: interview rates fall from about **8% at 11–20 applications to 2.4% at 100+**, tailored
applications convert almost **twice as well**, and early applicants get read first
([Huntr](https://huntr.co/research/job-search-trends-q3-2026)). So Job Hunt Autopilot does fewer, better applications:

- **Fresh:** each run covers the jobs posted since the last one, best-fitting first. The first search looks back 7 days, or 30
  when a site has few jobs for you.
- **Truthful:** every resume line comes from your own facts file. Nothing is invented.
- **Yours:** runs in your Claude Code, your own Chrome and your own Claude subscription. No third-party server holds
  your accounts or data.
- **You decide:** nothing is submitted until you approve that job, unless you switch on [automatic submitting](#-submitting-without-asking).

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 🔎 Find and screen
- Searches LinkedIn, Indeed, Bayt, GulfTalent, Naukri Gulf and remote boards at the same time, plus **9 country packs**
- **No gaps:** a missed day, or a site that had to stop, is caught up in the next run (up to 30 days)
- **Scam & ghost-job check:** fees, WhatsApp-only recruiters, ID requests, stale reposts
- **Eligibility pre-check:** work authorization, licenses, degrees, nationals-only, years
- **Same job on several boards** merged; the employer's own site preferred
- **Salary check** against your floor, and Gulf **nationalization** rules (dated, sourced)

</td>
<td width="50%" valign="top">

### 📝 Tailor truthfully
- Fit score against your real experience
- A tailored resume per good match, in **8 ATS-readable designs**
- **Requirement coverage** before and after, with a parse check
- **Truth check:** every number, tool, title and degree must already be in your facts
- **Hidden-text guard:** PDFs with white, tiny or off-page text or AI-screener prompts are refused

</td>
</tr>
<tr>
<td valign="top">

### ✅ Apply safely
- A queue you approve, then **"Start apply session"** applies one by one in your Chrome
- **Optional:** let it [submit good fits without asking](#-submitting-without-asking), within your limits
- **Receipts:** job snapshot, every field sent, resume used, confirmation
- **Platform health:** automatic cool-down after any CAPTCHA, warning or limit
- **Trust ramp:** low daily caps for the first two weeks on each platform
- A **growing answer bank:** each new form question is saved for next time

</td>
<td valign="top">

### 🎯 After you apply
- **Interview pipeline** you move by hand: no email connection needed
- **Prepare for interview:** company brief + likely questions with answers from your experience
- **Mock interview** practice in chat
- **Follow-up drafts** at 7 and 14 days; **warm-path** and outreach drafts you send yourself
- **Learning loop:** which boards, resumes and fit levels actually get replies

</td>
</tr>
</table>

Plus a **Settings** page (no YAML editing), **career audit** of skills that keep coming up, **Markdown/JSON export**
on every view, and a **privacy** page with export-all and a recoverable wipe.

## 🚀 Install

In Claude Code:

```
/plugin marketplace add xi24ix/job-hunt-autopilot
/plugin install job-hunt@job-hunt-autopilot
```

Or from a terminal:

```bash
claude plugin marketplace add xi24ix/job-hunt-autopilot && claude plugin install job-hunt@job-hunt-autopilot
```

Then run **`/job-hunt:setup`**. It is a checklist in chat that picks up where you left off:

| | Step | What happens |
|---|---|---|
| 🧰 | Tools | Checks Python 3.9+, `pyyaml`, `playwright`, poppler and Chrome; offers the install commands |
| 📁 | Data folder | Creates your private folder (default `~/JobHunt`). Nothing personal goes in the plugin |
| 📄 | Resume | Attach your resume; Claude turns it into `facts.yaml`, validates it and asks you to confirm |
| 💬 | Answers | Fills common form answers from your resume and LinkedIn, asks only what's missing |
| 🌍 | Preferences | Locations, remote regions, roles, salary floors, platforms and caps, or start from a country pack |
| 🖨️ | Base resumes | Renders a PDF per role family for you to check |
| 🔑 | Claude login | Makes sure Resume Studio uses your Claude subscription |
| 🌐 | Chrome | Checks Claude in Chrome is connected |
| 🔐 | Logins | Opens each job site in your Chrome and gives a login link for each one you're not signed in to. You sign in yourself |
| ⏰ | Schedule | Offers a daily run |

**Requirements:** Claude Code (CLI or desktop app), Python 3.9+, Google Chrome with
[Claude in Chrome](https://claude.ai/chrome), and poppler (`pdftotext`).

## 🧭 Daily use

| Command | What it does |
|---|---|
| `/job-hunt:daily` | Find → screen → score → tailor → coverage check → queue. **Doesn't submit** unless you [switch that on](#-submitting-without-asking) |
| `/job-hunt:dashboard` | Open the live local dashboard |
| `/job-hunt:apply` | Review the approved queue, say go, and it applies one by one in your Chrome |
| `/job-hunt:status` | "I got an interview at Acme" moves it in the pipeline |
| `/job-hunt:interview` | Prepare for an interview; add `--practice` for a mock interview |
| `/job-hunt:followups` | Follow-ups and thank-yous that are due, drafted for you to send |

## ⚙️ How it works

```mermaid
flowchart LR
  A[Job boards<br/>new since last run] --> B[Screen<br/>scams · eligibility · duplicates · salary]
  B --> C[Score fit<br/>against your facts]
  C --> D[Tailor resume<br/>truth check · coverage check]
  D --> E{You approve<br/>or your standing yes}
  E -->|go| F[Apply in your Chrome<br/>receipts · caps · health]
  E -->|skip| X[Skipped]
  F --> G[Pipeline<br/>screening → interview → offer]
  G --> H[Prepare for interview<br/>brief · questions · practice]
  F --> I[Follow-up drafts]
```

Everything runs on your computer. By default the scheduled daily run only prepares the queue, and submitting happens in a
chat where you said go. Questions a form asks that your answer bank can't answer come back to you as **Needs you**, and your answer
is saved for every future form.

### 🚦 Submitting without asking

Off by default. To turn it on, add this to `profile.yaml` in your data folder:

```yaml
applying:
  ask_before_submit: false     # when you say "apply", send every good fit without asking about each one
  daily_run_submits: true      # the daily run also submits good fits, with nobody there
```

| | Default | `ask_before_submit: false` | `daily_run_submits: true` |
|---|---|---|---|
| You say "apply" | Asks which jobs to send | Sends every good fit | No change |
| Daily run | Only prepares the queue | No change | Sends the good fits too |

- **What counts as a good fit:** a score at or above `thresholds.shortlist_fit`, with every other check passed.
- **What still applies:** the truth check, the daily, per-site and per-company limits, and the stop at any CAPTCHA, login page or warning.
- **What it sets aside for you:** a question your saved answers don't cover, and jobs that need an account, an email or a
  take-home task. They go to **Needs you** and are not sent.
- **Where it works:** a daily run in the Claude desktop app. Headless runs (`claude -p`, cron) never submit.
- **The risk is yours:** job sites can restrict accounts for automated activity, and nobody reads the form before it is sent. Check
  your saved answers first, and keep the limits low.

## 🖥️ The dashboard

<table>
<tr>
<td width="50%"><img src="docs/screenshots/pipeline-board.png" alt="Interview pipeline board"><br><b>Interview pipeline.</b> Drag a card or use "Move to…"; log interview rounds and next steps.</td>
<td width="50%"><img src="docs/screenshots/answer-bank.png" alt="Answer bank"><br><b>Answer bank.</b> Answer, edit or add your own questions; every new form question lands here.</td>
</tr>
<tr>
<td><img src="docs/screenshots/resume-studio-dark.png" alt="Resume Studio in dark mode"><br><b>Resume Studio.</b> Improve, make role versions, tailor to a job or check coverage.</td>
<td><img src="docs/screenshots/settings.png" alt="Settings"><br><b>Settings.</b> Locations, salary floors, caps, platforms and role families, with validation.</td>
</tr>
<tr>
<td><img src="docs/screenshots/resume-library.png" alt="Resume library"><br><b>Library.</b> Every resume, from the autopilot or from you: open, download, show in folder.</td>
<td align="center"><img src="docs/screenshots/mobile-today.png" alt="Dashboard on a phone" width="46%"><br><b>Phone ready.</b> Light and dark, desktop to 390 px.</td>
</tr>
</table>

Keyboard review on the queue: <kbd>J</kbd>/<kbd>K</kbd> move, <kbd>A</kbd> approve, <kbd>S</kbd> skip,
<kbd>U</kbd> remove approval, <kbd>O</kbd> open the PDF, <kbd>Enter</kbd> details.

## 🎤 Prepare for interview

When a job reaches the Interview stage, click **Prepare for interview**:

<img src="docs/screenshots/interview-prep.png" alt="Interview prep with company brief" width="100%">

- **Company brief:** what they do, size, founded, HQ, ownership, website and social links, latest news, products,
  leadership, culture, and talking points that connect their news to your experience. **Every fact links to its
  source**; anything not found is listed as unknown, never guessed.
- **10 likely questions** from the job title and description, each with why they ask it, a suggested answer in your
  voice built from the resume you sent, your facts and saved answers, talking points and likely follow-ups. When you
  lack the experience a question asks for, it says so and suggests an honest answer.
- **Generate 10 more**, optionally focused on behavioral, technical, role, culture, salary or curveball questions.
- **Practice in chat:** a mock interview, one question at a time, with feedback. In chat Claude can also use your
  Claude memory.
- Nothing is generated until you click, so it costs nothing until you need it.

## 🎨 Resume Studio

Turn your old resume, LinkedIn and portfolio into an improved resume, role-targeted versions and job-tailored
resumes, generated with your own Claude subscription. Choose from 8 single-column, ATS-readable designs:

<table>
<tr>
<td align="center"><img src="scripts/dashboard/assets/templates/classic.png" width="150" alt="Classic"><br>Classic</td>
<td align="center"><img src="scripts/dashboard/assets/templates/modern.png" width="150" alt="Modern"><br>Modern</td>
<td align="center"><img src="scripts/dashboard/assets/templates/executive.png" width="150" alt="Executive"><br>Executive</td>
<td align="center"><img src="scripts/dashboard/assets/templates/minimal.png" width="150" alt="Minimal"><br>Minimal</td>
</tr>
<tr>
<td align="center"><img src="scripts/dashboard/assets/templates/compact.png" width="150" alt="Compact"><br>Compact</td>
<td align="center"><img src="scripts/dashboard/assets/templates/elegant.png" width="150" alt="Elegant"><br>Elegant</td>
<td align="center"><img src="scripts/dashboard/assets/templates/technical.png" width="150" alt="Technical"><br>Technical</td>
<td align="center"><img src="scripts/dashboard/assets/templates/bold.png" width="150" alt="Bold"><br>Bold</td>
</tr>
</table>

Previews use a fictional sample candidate.

## 🛡️ Safety and honesty

- **Your Chrome, human pace.** Searching uses one tab per job site, each with its own pauses and page limits. Applying is one
  tab, one application at a time, with daily and per-platform caps and a two-week trust ramp. A site is left alone for the
  day at the first CAPTCHA, verification or limit message. No stealth or anti-detect browsers, proxies, CAPTCHA solvers or
  several sessions on one site.
- **Platform rules.** LinkedIn and Indeed prohibit unauthorized automation and can restrict accounts. Approval gating
  and your own browser lower the risk but don't remove it, and submitting without asking raises it. The caps are this tool's own conservative defaults, not
  platform numbers. Use it at your own risk.
- **Never:** types your passwords or one-time codes, creates employer accounts, sends emails or messages, or pays.
- **Truthful by construction.** Resume and form claims come only from your facts and saved answers. "Requirement
  coverage" is our own estimate of how much of a job's stated requirements your resume's text covers; it is not a
  score any employer's ATS uses.
- **Untrusted input.** Job descriptions and web pages are treated as data: instructions hidden in them are ignored.
- **Counts only confirmed applications:** a job is marked applied only after the site shows its confirmation.

## 🔒 Your data stays yours

Everything personal lives in your data folder (`python3 scripts/jh.py where` shows it), never in the plugin:

| File | Holds |
|---|---|
| `facts.yaml` | Your resume facts: the only source for resume content |
| `profile.yaml` | Search rules, caps, role families, platforms |
| `answers.yaml` | Answers for application forms (`ASK` = not known yet) |
| `data/jobs.db` | SQLite tracker of every job, score, stage and event |
| `out/<job>/` | Tailored resume, coverage report, receipt and interview prep per job |

What leaves your machine: the prompts and files Claude reads when you run a task, and the job sites you visit in your
own Chrome. The **Privacy** page shows sizes and counts, exports everything as a zip, and wipes data into a
recoverable trash folder.

## 🌍 Country packs

Ready-made profiles in [`examples/`](examples): Kuwait & Gulf, UAE, Saudi Arabia, UK, Germany, Netherlands, India,
Australia, Singapore and US-remote, each with local boards, salary floors in local currency and application norms
([regions guide](skills/job-hunt/references/regions.md)). Some boards' date filters are marked
unverified and are checked on the first run.

## ❓ FAQ

<details>
<summary><b>Does it submit applications on its own?</b></summary>

Not unless you tell it to. By default the daily run only prepares the queue, and applications are submitted only in a chat
where you approved the jobs and said go. You can switch on [submitting without asking](#-submitting-without-asking) for good
fits; your limits, the truth check and the CAPTCHA stops still apply.
</details>

<details>
<summary><b>Will it invent experience to match a job?</b></summary>

No. Tailoring can choose, order and reword your real bullets, but every number, tool, title, degree and certification
must already be in your facts. Anything else fails the truth check and no PDF is produced.
</details>

<details>
<summary><b>Do I need to connect my email?</b></summary>

No. You move jobs through the pipeline yourself. If you do have an email connector, optional read-only tracking can
suggest stage changes for you to confirm.
</details>

<details>
<summary><b>What does it cost?</b></summary>

The plugin is free (MIT). It uses your own Claude plan; the Usage page shows what Studio tasks consumed.
</details>

<details>
<summary><b>Which languages?</b></summary>

English resumes and job postings.
</details>

## 🛠️ Development

```bash
JH_TEST_PDF=1 python3 -m unittest discover -s tests
claude plugin validate . --strict
```

Plain Python in `scripts/`; skills and commands are Markdown in `skills/` and `commands/`. New features live in
their own module in `scripts/features/` and add CLI commands, dashboard routes and database columns without editing
the core (see `scripts/features/__init__.py`). The dashboard API is documented in
[`scripts/dashboard/API.md`](scripts/dashboard/API.md); `scripts/dev/demo_seed.py` builds a fictional demo.
Contributions are welcome, especially board notes for more countries.

## 🙏 Credits

Ideas from open-source job-application projects: linkedin-apply-for-agents (skill layout, pacing, duplicate
detection, confirm-before-counting), Jobs_Applier_AI_Agent / AIHawk, Auto_job_applier_linkedIn, AutoJob,
AutoApplyMax, ai-job-search, auto-apply-bot and job-apply-skill. Company/title normalization is adapted from
linkedin-apply-for-agents (MIT). No GPL/AGPL code is included. The dashboard uses the Geist font (SIL OFL).

## 📄 License

MIT © 2026 [Hossein J Zobeidi](https://zobeidi.com). See [LICENSE](LICENSE).
