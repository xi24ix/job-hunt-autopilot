# Discovery: finding last-24-hours jobs

Goal: every relevant job posted in the last 24 hours that matches the user's location rules (profile.yaml → `locations`).
Job titles are inconsistent across employers ("Projects Manager", "Digital Solutions Lead", "Innovation Specialist"),
so cast wide and let scoring decide. Search URLs live in profile.yaml → `platforms`; `{q}` = query, `{location}` = the user's city/country.
Search platforms in the order of profile.yaml → `platform_order` when it is set (Settings page), otherwise as listed.
Boards outside the Gulf (Reed, StepStone, Naukri, SEEK, MyCareersFuture, ...) and their date filters: `regions.md`.

## General procedure (all browser platforms)
1. Use the user's Chrome via `mcp__claude-in-chrome__*`. Get a tab with `tabs_context_mcp` (createIfEmpty), one tab only, close it at the end.
2. Before each platform: `JH health <platform>`. If it is `cooling_down`, `paused` or `needs_login`, skip it this run and
   say so in the run summary (with `until`). Then open the search URL. If you see a login wall, CAPTCHA, "verify it's you",
   "unusual activity", a warning or a rate-limit notice: stop this platform (never solve or bypass it), record it with
   `JH health-event <platform> <login_wall|captcha|verification|warning|rate_limit> '<what the page said>'`, note it for the
   run summary, go to the next platform. A session that works normally: `JH health-event <platform> ok_session` (clears an
   earlier login wall).
3. Read the result list with `get_page_text` (cheap) or `read_page`/`javascript_tool` to pull cards: title, company, location, posted time, job URL, native id, easy-apply badge.
4. **Title triage (no AI call needed for obvious ones):** drop only cards whose title is clearly outside every role family in
   profile.yaml (for a product manager: drivers, nurses, accountants...; for a nurse the opposite). Titles vary: when in
   doubt keep the card, scoring decides.
5. For each kept card, open the job page and capture the full description, work mode, salary if shown, and how to apply (`easy_apply`, `quick_apply`, `external` + the external URL, `email`).
6. Append to a JSON list and `JH add <file>` after each platform. The response tells you how many passed the hard filters and
   `filtered_reasons` (how many per reason; put the top ones in the run summary). When most of a platform is dropped for one
   reason, check that rule in profile.yaml with the user. After a settings change, `JH recheck --all` brings back filtered
   jobs that pass now.
   `JH add` also runs the job-quality checks (scam/ghost red flags, eligibility knockouts, cross-board duplicates):
   high-risk and clearly ineligible jobs are filtered out with the reason; the same job seen on another board becomes a
   `duplicate` of the first one, whose `sources` list keeps every URL. `JH quality <id>` shows the details.
7. Pace: one page at a time, ~5–10 s between page loads, max ~60 job pages per platform per run. Stop paging when cards are older than 24 hours.

Job JSON shape for `JH add` (JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`):
```json
{"platform":"linkedin","native_id":"4123456789","url":"https://www.linkedin.com/jobs/view/4123456789/",
 "apply_url":null,"apply_type":"easy_apply","title":"AI Product Manager","company":"Example Co",
 "location":"Dubai, United Arab Emirates","work_mode":"hybrid","posted_at":"2026-12-18T06:00:00+04:00",
 "salary_text":null,"description":"<full text>"}
```
`work_mode`: onsite | hybrid | remote | unknown. `posted_at`: convert "3 hours ago" to an ISO time. `salary_text`: copy it as
posted, with the currency and period ("AED 20,000 per month", "£45k-£55k", "12-18 LPA"); a lone "$" is read by the job's
country and never filters a job when that is unclear. `location`: copy it as posted; never guess a country.

## LinkedIn (logged in)
- Onsite/hybrid: `https://www.linkedin.com/jobs/search/?keywords={q}&location={location}&f_TPR=r86400&sortBy=DD`
- Remote: `https://www.linkedin.com/jobs/search/?keywords={q}&location=Worldwide&f_WT=2&f_TPR=r86400&sortBy=DD`
  (`f_TPR=r86400` = past 24 h, `f_WT=2` = remote, `sortBy=DD` = newest; `f_AL=true` = Easy Apply only, optional.)
- Queries: onsite → every role family's `queries`, plus one broad pass with no keyword (`keywords=` empty) reading the first 3 pages.
  Remote → only families in `remote_families`.
- Job id: from `/jobs/view/{id}` or `currentJobId={id}`. Description: the job details pane ("About the job").
- Easy Apply badge = `apply_type: easy_apply`; "Apply" with external icon = `external` (capture the target URL from the apply button if possible, else leave apply_url null).
- Remote location check: the card's location ("Worldwide", "EMEA", "United States") goes into `location` as `Remote: <text>`; the hard filter uses it.
- If LinkedIn shows "You've reached the Easy Apply limit" or a security check, stop LinkedIn for the day and record it
  (`JH health-event linkedin easy_apply_limit` or `verification`).

## Bayt (Gulf/MENA, logged in)
Regional boards have modest daily volume per country, so scan ALL of the country's jobs from the last 24 hours and triage by title.
- All jobs in a country, past 24 h (verified Dec 2026): `https://www.bayt.com/en/<country>/jobs/?filters%5Bjb_last_modification_date_interval%5D%5B%5D=3`
  (`<country>` = kuwait, uae, saudi-arabia, qatar, ...; interval 3 = past 24 hours, 2 = 7 days, 1 = 30 days). Page through all results (`&page=2`...).
- Cards: `li[data-js-job]`, title link `h2 a` (URL ends with `-<id>/` → native_id), date text "Today"/"Yesterday"/"N hours ago".
- Bayt "Easy Apply" / quick apply → `apply_type: quick_apply`; "Apply on company site" → `external`.
- **Nationality field:** Bayt job pages show a nationality restriction next to the location (e.g. "Kuwaiti nationals", "UAE nationals"). Always prepend it to the description as `Nationality: <value>` so the hard filter can reject it. Do the same on any site that shows a nationality/gender field.

## GulfTalent (logged in)
- `https://www.gulftalent.com/<country>/jobs` lists the country's jobs as a table with a Date column; there is no 24-h filter. Keep rows dated today/yesterday.
- "Easy Apply" filter exists (checkbox); Easy Apply jobs → `quick_apply`.

## Naukri Gulf (logged in)
- `https://www.naukrigulf.com/jobs-in-<country>`, sort by Date. The site may redirect to Arabic (arabic.naukrigulf.com); switch to English from the language menu or read Arabic.
- Keep "Today"/"1 day ago". Easy apply (التقديم السهل) → `quick_apply`.

## Indeed
- `https://<cc>.indeed.com/jobs?q={q}&l={location}&fromage=1&sort=date` (country subdomain, e.g. ae, kw, sa, uk; `www` for the US; fromage=1 = last day).
- Indeed blocks automation aggressively. Read at most 2 result pages per run; if a verification page appears, stop Indeed for the day.

## Remote boards (no browser)
`JH collect-remote 2` fetches Remotive, RemoteOK, Himalayas and We Work Remotely, keeps the last 2 days' jobs whose title matches a
query of the user's `remote_families`, and runs the hard filters. `source_errors` names a board that failed and why: say so in
the run summary. Run it once per daily run (the boards ask for few requests). Few results: add wordings to the family's `queries`.

## Employer career pages (optional, weekly)
Employers that post on their own sites (large local groups, banks, telcos, consultancies) and companies on Greenhouse/Lever/Ashby/Workable.
Add them to `profile.yaml` under `direct_watchlist` (name + careers URL) when the user provides them; check weekly, platform `direct`.

**Check the employer's own careers page when it is cheap** (the company's site is known, or the posting links to it, and one
page load finds the job): employer sites are the preferred apply route (fewer LinkedIn/Indeed actions) and a job missing
there is a ghost-job signal. Record what you found:
- found: `JH careers <id> '<url of the posting on the employer site or its ATS>'` → becomes `apply_url`
- checked, not listed: `JH careers <id> '<careers page url>' --not-listed` → medium-risk flag `not_on_careers_page`
Skip it when it would take a search or more than a page or two; never create an account to look.
