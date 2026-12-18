# Changelog

## 0.4.0 (2026-12-18)
**Finding jobs**
- The first search of a site looks back 7 days, or 30 when it finds fewer than 10 suitable jobs. Later runs cover everything since the last finished search, so a missed day or a site that had to stop is caught up (up to 30 days).
- The daily run searches the job sites at the same time, with one helper and one tab per site. Each site keeps its own pace and page limits, and a CAPTCHA or limit message stops only that site.
- LinkedIn changed its search page. The remote search in the Gulf, UK, Germany and Netherlands packs and the Kuwait search use addresses that work again. The remote search in the other packs is marked unverified and is checked on the first run. An existing `profile.yaml` keeps its old addresses: copy the new ones from the template or your country pack.
- A missing degree no longer removes a strong match. The job is listed with the degree shown as a gap, and forms are still answered truthfully. Set "missing degree" to filter in Settings for the old behaviour.
- We Work Remotely posts marked "Anywhere in the World" are checked for the real limit in their first lines, such as "Remote - US".
- "First search looks back" and "missing degree" are new settings.

**Applying**
- New and off by default: submitting without asking. `applying.ask_before_submit: false` sends every good fit when you say "apply", and `applying.daily_run_submits: true` lets the daily run submit too. Limits, the truth check and the stop at any CAPTCHA still apply, unanswered questions go to "Needs you", and headless runs still never submit.
- The applying guide explains how to attach the tailored resume in LinkedIn Easy Apply.

**Resumes**
- The truth check no longer mistakes "Native Arabic, expert English" for a claim of native English.

**Dashboard**
- A job found late gets a day to apply before it is marked as passed, instead of being marked at once.
- Updates show at once: the browser no longer keeps old copies of the page files.
- The funnel no longer shows "null%", repeated account notes are gone, and the "Needs you" wording no longer contradicts itself.

**Setup**
- The Indeed login check opens the country home page. The account page could trigger an emailed security code.

## 0.3.1 (2026-12-18)
- PDFs: finds Chrome or Edge wherever it is installed, for example on an external drive, not only in the standard folder.

## 0.3.0 (2026-12-18)
A pass through every existing feature, fixing what was broken, confusing or inaccurate.

**Finding jobs**
- Far fewer good jobs filtered out by mistake: places, titles, salaries and eligibility are read more carefully, and an unclear post is kept and flagged.
- Every filtered job says why in plain words. "$" is no longer assumed to be US dollars.
- Better duplicate matching. Remote boards search for your own roles, and one failing board no longer loses the rest.
- The Gulf quota notes now ship with the plugin (they were missing from earlier releases).

**Resumes**
- Stricter truth check: catches reworded numbers, inflated titles and new tools, and blocks fewer honest rewordings.
- Coverage understands plurals, acronyms and UK/US spelling. Scores can shift slightly from earlier ones.
- A job's general bullets now come before its projects, so they no longer read as part of the last one.
- A refused PDF no longer deletes the previous one. Studio tasks time out, cancel and survive a restart.

**Applying and after**
- `gate` needs `--approved`, given only after your yes to that job. Unattended runs and repeat applications are refused.
- The answer bank no longer mixes up questions that look alike, keeps answers per country or company, and refuses passwords and codes.
- Undo for stage moves restores days in stage, outcome and reminders. Exports escape text that came from job posts.

**Dashboard**
- Jobs without a link get their own list instead of disappearing. Undo works after approve, skip and "Never this company".
- First-run screens say what to do next. Errors are plain sentences. Long lists load 100 at a time.

**Setup**
- Setup can finish when steps are skipped, and an unplugged drive never leads to a new empty folder.
- Works on Python 3.9 and newer, and finds the Python that already has the packages when a computer has several.
- Windows and Linux paths were reviewed in code, not yet tried on real machines.

## 0.2.1 (2026-12-18)
- Plugin page: organized description with bullet points, a proper display name, and developer contact links.

## 0.2.0 (2026-12-18)
**Dashboard.** Rebuilt in a "financial press" design (light and dark, phone to desktop): Apply now first with a
"Start apply session" hand-off, keyboard triage (J/K/A/S/U/O), a job drawer with the resume PDF, live updates that
never wipe what you're typing, and an independent design review score of 8.7/10.

**Resume Studio.** Improve your resume, make role versions, tailor to a job, or check a resume against a job, from
the dashboard on your own Claude subscription. 8 ATS-readable templates; a Library of every resume.

**Better jobs, fewer wasted applications.** Scam and ghost-job check; eligibility pre-check (work authorization,
licenses, degrees, nationals-only); freshness-first queue with an "apply by" time; the same job across boards is
merged and the employer's own site preferred; salary check; Gulf nationalization filter (dated, sourced rules);
9 country packs (UK, Germany, India, Australia, UAE, Saudi Arabia, Singapore, Netherlands, US-remote).

**Safer applying.** Application receipts (job snapshot, every field sent, resume used, confirmation); platform
health with automatic cool-downs after any warning or CAPTCHA; a two-week trust ramp of lower daily caps;
assisted applying on employer sites (Workday, Greenhouse, Lever...) that stops before Submit.

**After you apply.** An interview pipeline you move by hand (no email connection needed); interview rounds and
next steps; follow-up drafts at 7 and 14 days; warm-path and outreach drafts you send yourself; Prepare for
interview: a sourced company brief (size, latest news, website and social links) and likely questions with
suggested answers from your own experience, more on demand, and mock-interview practice in chat.

**Your data, your control.** Settings page instead of editing YAML; an answer bank you can edit and grow; career
audit of recurring skills you may be missing; learning loop of what gets replies; Markdown/JSON export on every
view; privacy page with export-all and recoverable wipe; usage page.

**Honesty.** "ATS score" is now "Requirement coverage" with a parse check; generated PDFs are rejected if they
contain hidden or white text or instructions aimed at AI screeners.

## 0.1.0 (2026-12-18)
- First public version: guided setup checklist, 24-hour discovery guides (LinkedIn, Indeed, Bayt, GulfTalent,
  Naukri Gulf, remote boards), hard filters, fit scoring, fact-checked resume tailoring with PDF rendering,
  ATS scoring, submit gate with caps, applying guide for Claude in Chrome, local dashboard.
