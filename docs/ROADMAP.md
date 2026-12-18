# Roadmap

Ranked by value to job seekers. Built from a review of competing tools (Tau, FastApply, AutoApplyMax, AutoApplier,
JobCopilot, LazyApply, Simplify, Jobright, career-ops, AIHawk, Teal, Jobscan and others), their user reviews, and
published hiring data (December 2026). Every item keeps the project's rules: truthful resumes, the user's own browser,
no stealth or CAPTCHA solving, and nothing submitted without the user's approval (per job, or a standing yes they switch on).

## What the evidence says
- **Targeted beats volume.** Interview rate per application falls from about 8% at 11–20 applications to 2.4% at 100+;
  tailored applications converted at 5.7% vs 3.1% untailored ([Huntr Q3 2026](https://huntr.co/research/job-search-trends-q3-2026),
  [Q2 2026](https://huntr.co/research/job-search-trends-q2-2026)).
- **Referrals win.** About 40% of referrals reach interview vs about 3% of cold applications
  ([Ashby](https://www.ashbyhq.com/talent-trends-report/reports/referrals)).
- **Early applicants get read.** About half of postings' applications arrive in the first 48 hours, and many recruiters
  review early applicants first and stop when they have enough.
- **"ATS rejection" is mostly myth.** Most recruiters report no automatic rejection beyond knockout questions; what
  matters is that the resume parses cleanly and covers the stated requirements
  ([Enhancv](https://enhancv.com/blog/does-ats-reject-resumes/)).
- **Platforms prohibit unauthorized automation.** [LinkedIn](https://www.linkedin.com/help/linkedin/answer/90586) and
  [Indeed](https://www.indeed.com/help/job-seekers/articles/360028540531-indeed-job-seeker-guidelines) can restrict
  accounts. Approval gating and the user's own browser lower risk but do not remove it.
- **Auto-apply services are poorly rated** for wrong answers, fabricated details and unverifiable submissions
  ([JobCopilot](https://www.trustpilot.com/review/jobcopilot.com), [LazyApply](https://www.trustpilot.com/review/lazyapply.com)).

## Next (highest value, fits the rules)
| # | Feature | Why | Effort |
|---|---|---|---|
| 1 | **Scam & ghost-job check** before queueing: off-platform pushes (WhatsApp/Telegram only), fees or ID requests, free-mail recruiters, no match on the employer's careers page, stale reposts | Scams move off-platform; roughly 1 in 7 postings are ghosts | M |
| 2 | **Eligibility / knockout pre-check**: work authorization, location, license, degree, clearance, nationals-only, checked against facts and answers before tailoring | The only real automatic filters; saves wasted applications | S–M |
| 3 | **Application receipts**: job description snapshot, every field sent, the resume used, confirmation text and screenshot, per job | Postings vanish; users need them for interviews and proof | S |
| 4 | **Freshness first**: sort the queue by posting age, "apply-by" urgency, morning digest after the scheduled run | Early applicants get read | S |
| 5 | **Platform health & trust ramp**: lower caps for the first two weeks, rest days and cap cuts after any warning/CAPTCHA/limit, health badge per platform | Protects accounts | S–M |
| 6 | **Settings page in the dashboard** (locations, salary floors, caps, platforms, blacklist) instead of editing YAML | Biggest barrier for non-technical users | M |
| 7 | **Warm paths & outreach drafts**: alumni, ex-colleagues, hiring manager; short notes the user sends themselves | Referrals convert ~13x better | M |
| 8 | **Interview prep pack** when a job moves to interview: company brief, likely questions, STAR stories from facts | Turns interviews into offers | M |
| 9 | **Follow-up reminders + drafts** at 7–14 days (never sent automatically) | The step people skip | S |
| 10 | **Career audit**: requirements that recur across matched jobs but are missing from facts → "Do you have X? (14 jobs)"; never added without the user | Truthfully strengthens the profile | M |
| 11 | **Honest scoring language**: "Parse check + requirement coverage" instead of "ATS score"; block hidden/white text in generated PDFs | Trust; hidden prompts are a recruiter red flag | S |
| 12 | **Cross-board de-duplication + employer careers page first** | Same job appears on 3 boards; lowers LinkedIn exposure | M |

## Later
- **Done in v0.2:** Learning loop: which source, resume version and fit band lead to interviews; targeting suggestions every two weeks (`learn`, `/api/learning`; suggestions only, never applied automatically).
- Interview pipeline you drive by hand (Applied → Screening → Interview → Offer), so no email connection is needed; optional read-only inbox tracking for those who connect it (inbox procedure done in v0.2: `references/inbox.md`).
- Questions form in the dashboard: answer, edit or add your own questions to the answer bank.
- Export every view with your data (applied jobs, pipeline, questions, answers, resumes, follow-ups, receipts) as Markdown or JSON.
- **Done in v0.2:** Country packs (UK, Germany, India, Australia, UAE, Saudi Arabia, Singapore, Netherlands, US-remote) with local boards, application norms and profile examples (`examples/`, `references/regions.md`). Africa: not yet.
- **Done in v0.2:** Nationalization-aware filters (Kuwaitization, Saudization, Emiratisation, plus Omanisation, Qatarization, Bahrainization notes), dated and sourced (`data/nationalization.yaml`).
- **Done in v0.2:** Assisted external ATS (Workday, iCIMS, Taleo, SuccessFactors, Greenhouse, Lever, Ashby, SmartRecruiters, Workable): the user signs in, Claude fills, the user reviews a field diff (`ats-diff`).
- **Done in v0.2:** LinkedIn profile alignment suggestions (Studio `profile_align`; the user edits; the plugin never posts).
- **Done in v0.2:** Salary sanity check against the user's floor and their own benchmarks from published guides (`salary_check`, `expected-salary`).
- **Done in v0.2:** Privacy page backend with `export-all` and `wipe` (to a recoverable trash) commands; a cost page backend (Claude usage per Studio task, daily runs counted).

## Not planned (conflicts with the rules)
Anti-detect browsers, proxies, CAPTCHA solving, hidden "silent mode", hundreds of applications per hour, cloud agents
applying with the user's accounts, live interview-whisper tools, fabricated experience, automatic emails or messages.
Also out of scope: Arabic or right-to-left resumes (English only, by choice).
