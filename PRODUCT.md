# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

The dashboard is a single self-contained static page (`scripts/dashboard/index.html` plus files under
`scripts/dashboard/assets/`): plain HTML, CSS and JavaScript, no build step, no CDN and no network requests at
runtime (it must work offline). Fonts are bundled as OFL woff2 files with their license; icons are inline SVG.
It is served by `scripts/dashboard/server.py` (Python stdlib) on 127.0.0.1. The API contract is `scripts/dashboard/API.md`.

## Users

Job seekers running the Job Hunt Autopilot Claude Code plugin on their own computer. The first user is a senior
AI/product professional in the GCC applying to 15 to 20 jobs a day, keeping several resumes per target role.

They open the dashboard for:
- a quick daily check: what is new, what is ready to apply, what needs them;
- apply sessions: go through the ready queue, open the tailored PDFs, approve or skip;
- tracking responses: record outcomes (received, assessment, interview, offer, rejected);
- watching runs live (the daily run and Resume Studio tasks);
- Resume Studio: generating, checking and tailoring resumes.

## Product Purpose

The plugin finds jobs posted since the last run (7 to 30 days back the first time), filters them by the user's own rules, scores fit, tailors a
truthful ATS-checked resume per job, and applies from the user's own Chrome only after the user approves (or has switched on submitting without asking).
The dashboard is the window into that machine and the place where the user's decisions are made.
Success: in under a minute the user knows what is ready and what needs them, and can act on it without leaving the page.

## Positioning

A truth check blocks any resume claim that is not in the user's own facts file, and nothing is submitted without
the user's approval, given per job or as a standing yes they switch on themselves (off by default). The plugin runs on the user's own machine, Chrome and Claude subscription; the data never
leaves their computer.

## Operating Context

- Daily run (scheduled or manual) fills the queue; apply sessions happen in a Claude Code conversation.
- Resume Studio tasks run Claude Code headless in the background on the user's own subscription; they take
  1 to 5 minutes and report progress lines live. Re-rendering in another template runs locally without Claude.
- The page polls a cheap `/api/pulse` heartbeat; nothing is pushed.
- Resumes are PDFs in the user's data folder; the page can open, download and reveal them in Finder.

## Capabilities and Constraints

- KPIs: applied today/week/total against the daily cap, response rate, interview rate, ready, needs you,
  average ATS before and after.
- Pipeline funnel, applications per day (30 days), breakdowns by platform, role family and work mode,
  top filter reasons, recent runs.
- Job lists: Ready (apply now), Needs you, Questions for you (inline answers saved to answers.yaml),
  Applied (outcome select), Pipeline, Closed. Actions: Skip, Approve for next session, Never this company,
  Restore, Done by me, outcome. A job detail view: description, fit reasons, ATS terms, events, questions.
- Resume Studio: Generate (improve from an old resume upload plus LinkedIn/website/portfolio links; role-targeted
  versions), ATS check (pick or upload a resume, paste a job), Tailor to a job (title, company, description,
  optional URL; tailored resume with ATS before/after), a template picker, and a Library of every resume
  (open, download, reveal in Finder, re-render in another template, filter by kind, search).
- All POSTs send `Content-Type: application/json` and `X-Job-Hunt: 1`.
- The repository is public: no real personal data in code, screenshots or demo data (demo data is fictional).

## Brand Commitments

Name: Job Hunt Autopilot. Open-source Claude Code plugin. The user asked for world-class ("AAA") design, icons,
animation, and a page that feels live.

## Evidence on Hand

- Fictional demo data: `scripts/dev/demo_seed.py` builds a fictional data folder for screenshots and testing.
- No testimonials, user counts or benchmarks exist; none may be invented.

## Product Principles

1. The user decides. Every irreversible step (applying, blacklisting) is an explicit user action.
2. Truth over polish. Scores, gaps and warnings are shown plainly, including bad news.
3. What needs me first. The ready queue and items waiting on the user lead every visit.
4. Live, not loud. Show the machine working (runs, tasks, events) without distracting from decisions.
5. Local and private. Works offline; nothing leaves the computer.

## Accessibility & Inclusion

WCAG AA contrast in light and dark themes, full keyboard operation with visible focus, semantic landmarks,
aria-live regions for the activity feed and task progress, `prefers-reduced-motion` respected,
usable down to 390 px wide.
