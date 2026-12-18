---
name: setup
description: Guided first-time setup for the job-hunt plugin, shown as a checklist in chat. Checks tools, creates the private data folder, imports the user's resume into facts.yaml, asks preferences, fills form answers, checks Claude in Chrome and the user's login on each job platform (with a login link for each one missing), builds base resumes and schedules the daily run. Re-run any time to resume where it stopped. Use for "set up job hunt", "job hunt setup", "connect my job sites", "import my resume".
argument-hint: "[step to jump to, e.g. resume | logins]"
---

# Job-hunt setup: a checklist in chat

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"` (quote it; paths may contain spaces).

## How to run it
1. Run `JH setup-status`. Show the checklist to the user as a short list, one line per item:
   `✅` ok, `⬜` todo, `⏭️` skipped, with the item's `detail` when present. Say how many are done (`done`/`total`).
2. Work the first `todo` item (or the one named in the arguments), using the steps below. After each item, re-run
   `JH setup-status` and show only the changed line(s) plus what's next. Don't reprint the whole list every time.
3. Keep each turn small: one item, one clear ask. Use `AskUserQuestion` for choices when it is available (clickable options);
   plain questions otherwise. Never ask for something you can find yourself.
4. The user can stop any time; the checklist persists in the data folder. Re-running this skill resumes.

Ground rules: never type the user's passwords or one-time codes, never create accounts, never change site settings.
The user signs in themselves. Everything personal stays in the data folder, never in the plugin folder.

## tools
`JH doctor` lists problems with the exact fix. Offer to run the install commands (they change the user's machine,
so ask first): `python3 -m pip install --user pyyaml playwright`, `brew install poppler` (macOS) /
`sudo apt install poppler-utils` (Linux; they run sudo themselves). Google Chrome already installed is enough for PDFs;
otherwise `python3 -m playwright install chromium`.

## folder
Ask where to keep their private data (default `~/JobHunt`; suggest a synced/backed-up folder if they have one, but say
it holds their resume and answers). Then `JH init "<folder>"`. It copies blank templates and remembers the location.

## resume
Ask the user to **attach their resume(s) to the message** (PDF or DOCX; drag into the chat), or paste a path, or paste
the text. Several resume versions (e.g. a product one and a project one) are welcome: they become variants.
Read each file (Read tool; for DOCX on macOS `textutil -convert txt -stdout "<file>"`).

Then write `<folder>/facts.yaml` following the sample in `${CLAUDE_PLUGIN_ROOT}/templates/facts.yaml`:
- `person`: name and contact lines exactly as on the resume.
- `jobs`: every role, most recent first, with a short lowercase `id`. Bullets are copied **verbatim** (fix only obvious
  typos), each under a short key. Projects/products inside a job become `groups`.
- `skills`, `education`, `certifications`, `publications`, `languages`: only what the resume states.
- `variants`: one per resume version they gave (or one per target role family), referencing bullets by id.
- `avoid_claims`: ask "Any certifications or tools recruiters often assume you have but you don't?" (e.g. PMP).
- `claim_rules`: if any numbers are projections/targets rather than results, add a rule so they are never stated as results.
Run `JH validate-facts`. Fix errors yourself, not by inventing content. Then show a compact summary
(roles with date ranges, bullet count per role, skills count, variants) and ask the user to confirm or correct.
Point out anything ambiguous you noticed (overlapping dates, missing end dates, a skill with no evidence).
If they keep resume sources elsewhere (e.g. a script), you may write a converter in their data folder instead.

## preferences
Ask, in one or two `AskUserQuestion` rounds:
- Where they accept onsite/hybrid work (cities/countries), and whether remote is wanted (worldwide, or which regions).
- Target roles in priority order (suggest families from facts.yaml), and 2–4 search queries per family.
- Minimum salary per month for onsite and for remote, with currency.
- Which platforms they use (LinkedIn, Indeed + country, Bayt / GulfTalent / Naukri Gulf for the Gulf, remote boards).
- Daily cap (suggest 10–15; warn that LinkedIn restricts accounts that apply too fast).
Write `<folder>/profile.yaml` from the closest country pack in `${CLAUDE_PLUGIN_ROOT}/examples/` (UK, Germany, India,
Australia, UAE, Saudi Arabia, Singapore, Netherlands, US-remote, Kuwait/Gulf; boards and norms in
`${CLAUDE_PLUGIN_ROOT}/skills/job-hunt/references/regions.md`) or from the template. Set `candidate.nationality` if they
tell you (it lets the GCC "nationals only" filter work; unknown = such jobs are flagged, not filtered). Remove the `# CHANGE` markers once a value is set. Add nationality-restriction phrases for their region
to `hard_reject_phrases` when they are not a national of it.

## answers (autofill first, then ask only what's left)
Runs right after `resume`, and again after `chrome` (LinkedIn) and whenever Resume Studio learns something new.
Goal: the user types as little as possible. `JH answers-todo` lists every field still `ASK`.

1. **Gather sources** (read-only):
   - facts.yaml and the resume files the user attached;
   - their LinkedIn profile: a "Save to PDF" export if attached; or, once Chrome is connected and they're signed in,
     open `https://www.linkedin.com/in/me/` in their Chrome and read the profile (About, Experience, Education,
     Licenses & certifications, Languages, location, "Open to work" preferences). Read only; change nothing;
   - their website/portfolio from facts.yaml contacts (WebFetch);
   - Claude's memory on this computer: `~/.claude/CLAUDE.md` and `~/.claude/projects/*/memory/*.md` — search them for
     job-search facts only (nationality, visa, notice period, salary expectations, relocation, languages, driving license).
     Tell the user you're checking their Claude memory and skip it if they say no.
2. **Fill clear facts directly**: `JH set-answer <key> '<value>' --source resume|linkedin|website|memory|facts --evidence '<short quote>'`.
   Clear = stated explicitly (name, email, phone, links, city, education, languages, current title/employer, total years and
   `experience.years_by_skill.<skill>` computed conservatively from job dates in facts.yaml, certifications held).
3. **Suggest judgment calls** (anything inferred, sensitive or with legal weight: work authorization and sponsorship,
   nationality, notice period, start date, relocation, travel, expected salary, driving license, date of birth, gender,
   marital status): `JH suggest-answer <key> '<plain question>' '<likely answer>' --source <src> --evidence '<quote>' [--options '[..]']`.
   These show on the dashboard's Questions tab for one-click Confirm. Never suggest gender/marital status/date of birth
   unless a source states it; those can stay ASK (forms get "Prefer not to say" where possible).
   Expected salary: suggest from profile.yaml floors only as "at least <floor>", and say so.
4. **Report** in chat: "Filled N answers from your resume/LinkedIn/memory (list key → value, source)", then ask the
   suggestions in one or two `AskUserQuestion` rounds (Confirm / Change). Save each confirmed or changed answer with
   `JH set-answer <key> '<value>' --source you`. Leave the rest ASK; jobs that need them come back as "Needs you",
   and once answered they're saved for every future form.
## variants
`JH build-variants`. Report each PDF with its page count; open one for them to look at (`open "<pdf>"` on macOS)
and ask if the layout is OK.

## claude_login
Resume Studio on the dashboard runs Claude Code in the background (`claude -p`) on the user's own Claude subscription.
`JH setup-status` shows whether the CLI is signed in with a subscription. If it says "API key", tell the user that
generation would be billed to their API account, and that `claude auth login --claudeai` (run in their terminal; it opens
a browser login) switches it to their Claude subscription. They can skip this if they don't plan to use Resume Studio:
`JH mark claude_login skipped`.

## chrome
Discovery and applying run in the user's own Chrome through Claude in Chrome. Test it: call
`mcp__claude-in-chrome__tabs_context_mcp` (load it with ToolSearch first if deferred).
- Works → `JH mark chrome ok`.
- Fails / tools missing → tell them: install the Claude in Chrome extension from https://claude.ai/chrome, sign in to it
  with the same Claude account, keep Chrome open, then in Claude Code make sure Chrome is enabled (in the CLI run
  `claude --chrome` or `/chrome`; in the desktop app, enable Claude in Chrome in its connectors/settings). Ask them to say
  "done", then test again. If they want to skip for now: `JH mark chrome skipped`.

## logins (one item per enabled platform)
Only after `chrome` is ok. Use one tab. For each platform not yet ok:
1. Navigate to its check URL below and read the page (`get_page_text`/`find`). Decide signed-in or not from the signals.
2. Signed in → `JH mark login.<platform> ok`.
3. Not signed in → show a line with a **login link** `[Sign in to LinkedIn](https://www.linkedin.com/login)` and also
   navigate the Chrome tab to that login page so it's ready. Tell them to sign in there (password, 2FA, any check is theirs)
   and say "done". Re-check. If they don't use that platform: `JH mark login.<platform> skipped` and set
   `enabled: false` in profile.yaml.
4. CAPTCHA or "unusual activity" page → don't touch it; ask them to clear it themselves.

| Platform | Check URL | Signed in if | Login link |
|---|---|---|---|
| linkedin | https://www.linkedin.com/feed/ | stays on /feed with "Start a post" / "Me" menu | https://www.linkedin.com/login |
| indeed | https://secure.indeed.com/settings/account | account settings load (logged out redirects to /auth) | https://secure.indeed.com/auth |
| bayt | https://www.bayt.com/en/myworkspace-j/ | Dashboard loads; header menu has "My CV" and "Log Out" | https://www.bayt.com/en/login/ |
| gulftalent | https://www.gulftalent.com/ | header shows their name/account menu, no "Sign in" | homepage → "Sign in" |
| naukrigulf | https://www.naukrigulf.com/ | header shows their name/"My Naukrigulf", no "Login" | homepage → "Login" |

Redirected to a login/authwall/"Sign in" page = not signed in. When unsure, ask the user to glance at the tab.
Also suggest they complete each platform profile and upload a current CV there (some platforms apply with the profile CV).

## schedule
Offer a daily run at a time they choose (default 07:00 local) that finds, scores and tailors but never submits.
- Claude desktop app with scheduled tasks (`mcp__scheduled-tasks__create_scheduled_task` available): create task
  `job-hunt-daily` with prompt `/job-hunt:daily` and a daily cron. Say it runs while the app is open.
- Otherwise: suggest `/schedule` (cloud) is NOT suitable (no access to their Chrome or files); offer a local cron line instead:
  `0 7 * * * cd ~ && claude -p "/job-hunt:daily" --permission-mode acceptEdits` and let them add it themselves.
Then `JH mark schedule ok` (or `skipped`).

## Finish
Show the final checklist, then the three things they'll use: `/job-hunt:daily` (find + prepare),
`/job-hunt:apply` (review the queue and say go), `/job-hunt:dashboard`. Offer to run the first daily search now.
