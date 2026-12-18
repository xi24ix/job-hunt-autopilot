---
name: setup
description: Guided first-time setup for the job-hunt plugin, shown as a checklist in chat. Checks tools, creates the private data folder, imports the user's resume into facts.yaml, asks preferences, fills form answers, checks Claude in Chrome and the user's login on each job platform (with a login link for each one missing), builds base resumes and schedules the daily run. Re-run any time to resume where it stopped. Use for "set up job hunt", "job hunt setup", "connect my job sites", "import my resume".
argument-hint: "[step to jump to, e.g. resume | logins]"
---

# Job-hunt setup: a checklist in chat

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"` (quote it; paths may contain spaces). On Windows, if `python3` is missing
or opens the Microsoft Store, use `python` (or `py -3`) instead, here and in every other job-hunt command. No Python at all:
point them to https://www.python.org/downloads/ (on a Mac, accept the "command line developer tools" prompt or install from there).

## How to run it
1. Run `JH setup-status`. Show the checklist to the user as a short list, one line per item:
   `✅` ok, `⬜` todo, `⏭️` skipped, with the item's `detail` in plain words when present. Say how many are done (`done`/`total`).
2. Work the item in `next` (or the one named in the arguments), using the steps below. After each item, re-run
   `JH setup-status` and show only the changed line(s) plus what's next. Don't reprint the whole list every time.
3. Keep each turn small: one clear ask. Use `AskUserQuestion` for choices when it is available (clickable options);
   plain questions otherwise. Never ask for something you can find yourself, and offer a default for everything else.
4. The user can stop any time; the checklist persists in the data folder. Re-running this skill resumes.
5. Optional items (`answers`, `claude_login`, `chrome`, `login.*`, `schedule`) can be skipped: `JH mark <item> skipped`. Setup
   is good enough to start once tools, folder, resume, facts_valid, preferences and variants are ok.

Most users are not technical: say what a step gives them, not file names or commands, unless they ask. A failed `JH` command
returns `error` with the next action: fix what you can yourself, then tell the user only what they must do.

Ground rules: never type the user's passwords or one-time codes, never create accounts, never change site settings.
The user signs in themselves. Everything personal stays in the data folder, never in the plugin folder.

## tools
The item's `detail` (also `JH doctor`) lists what is missing, each with the exact command for this computer. Explain in one
line what it is for (reading resumes, making PDFs), ask once, then run the commands as printed, in order, and check again: a
later problem can show only after an earlier one is fixed.
- `--break-system-packages` in a pip command only means "install for this user next to the system's Python"; keep it.
- Commands with `sudo`, and the Homebrew installer, ask for the user's password: they run those themselves in a terminal.
- Google Chrome already installed is enough for PDFs. On Linux without it, if Chromium does not start:
  `sudo python3 -m playwright install-deps chromium` (they run it).

## folder
- `detail` says the folder was not found: their drive is unplugged or the folder moved. Ask which; never start a new folder
  before that. Moved: `JH init "<new location>"` (it finds the existing files there).
- New user: use the default unless they object: "I'll keep your data in a JobHunt folder in your home folder, OK?" A synced or
  backed-up folder is fine too; say it will hold their resume and answers. Then `JH init "<folder>"` (default `~/JobHunt`).
  It copies blank templates, never overwrites, and remembers the location. Relay anything in `notes`.

## resume
Ask the user to **attach their resume(s) to the message** (PDF or DOCX; drag into the chat), or paste a path, or paste
the text. Several resume versions (e.g. a product one and a project one) are welcome: they become variants. No resume yet:
ask for their LinkedIn "Save to PDF" export, or interview them role by role (title, employer, dates, 3 results each).
Read each file with the Read tool. DOCX, on any computer:
`python3 -c "import zipfile,re,sys,html; x=zipfile.ZipFile(sys.argv[1]).read('word/document.xml').decode('utf-8'); print(html.unescape(re.sub('<[^>]+>','',re.sub('</w:p>|<w:br/>|<w:tab/>','\n',x))))" "<file>"`.
Old `.doc` or Pages files: ask them to save as PDF.

Then write `<folder>/facts.yaml` following the sample in `${CLAUDE_PLUGIN_ROOT}/templates/facts.yaml`:
- `person`: name and contact lines exactly as on the resume.
- `jobs`: every role, most recent first (internships and volunteer work too; `jobs: []` if none), with a short lowercase `id`. Bullets are copied **verbatim** (fix only obvious
  typos), each under a short key. Projects/products inside a job become `groups`.
- `skills`, `education`, `certifications`, `publications`, `languages`: only what the resume states.
- `variants`: one per resume version they gave (or one per target role family), referencing bullets by id. At least one.
- Put "double quotes" around any text that contains a colon, and replace every sample value.
- `avoid_claims`: ask "Any certifications or tools recruiters often assume you have but you don't?" (e.g. PMP).
- `claim_rules`: if any numbers are projections/targets rather than results, add a rule so they are never stated as results.
Run `JH validate-facts`. Fix errors yourself, not by inventing content. Then show its `summary` in plain words
(roles with date ranges, bullet count per role, skills count, variants) and ask the user to confirm or correct.
Point out anything ambiguous you noticed (overlapping dates, missing end dates, a skill with no evidence).
If they keep resume sources elsewhere (e.g. a script), you may write a converter in their data folder instead.

## preferences
First infer from the resume: home city and country, currency, target roles, seniority. Then ask in one or two
`AskUserQuestion` rounds, with your guesses as the first option:
- Where they accept onsite/hybrid work (cities/countries), and whether remote is wanted (worldwide, or which regions).
- Target roles in priority order. Propose 2–4 search queries per family yourself; they only correct them.
- Lowest monthly salary they would accept for onsite and for remote, with currency (convert a yearly figure; "no minimum" = 0).
- Which job sites they use (LinkedIn, Indeed + country, the local boards of their country pack, remote boards).
Don't ask about the daily cap: keep the pack's value and mention it can be changed in Settings (LinkedIn restricts accounts
that apply too fast).

Write `<folder>/profile.yaml` from the closest country pack in `${CLAUDE_PLUGIN_ROOT}/examples/` (UK, Germany, India,
Australia, UAE, Saudi Arabia, Singapore, Netherlands, US-remote, Kuwait/Gulf; boards and norms in
`${CLAUDE_PLUGIN_ROOT}/skills/job-hunt/references/regions.md`). Another country: start from the template and replace what is
tied to the UAE: remote regions, LinkedIn's remote region (regions.md, "LinkedIn places"), reject phrases, Indeed's country address, and the Gulf boards (turn them off).
- Check every value, marked or not: packs also carry example role families, title exclusions (a technician, driver or intern
  must not exclude their own job) and "us/uk/eu only" phrases (remove the ones for places they can work in).
- `role_families[].variant` must be a variant name from facts.yaml.
- Set `candidate.nationality` if they tell you (it lets the GCC "nationals only" filter work; unknown = such jobs are
  flagged, not filtered). Add nationality-restriction phrases for their region to `hard_reject_phrases` when they are not a
  national of it.
- Delete each `# CHANGE` marker once its value is right: the checklist lists the ones left, and any other problem in the file.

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
5. Blank fields are normal (countries they won't apply in, personal details). When the useful ones are filled:
   `JH mark answers ok`, so the checklist moves on.

## variants
`JH build-variants`. Report each PDF with its page count; open one for them to look at (`open "<pdf>"` on macOS,
`xdg-open "<pdf>"` on Linux, `start "" "<pdf>"` on Windows) and ask if the layout is OK. Run it again whenever facts.yaml
changes (the checklist says when the PDFs are older).

## claude_login
Resume Studio on the dashboard runs Claude Code in the background (`claude -p`) on the user's own Claude subscription.
`JH setup-status` shows whether the CLI is signed in with a subscription. If it says "API key", tell the user that
generation would be billed to their API account, and that `claude auth login --claudeai` (run in their terminal; it opens
a browser login) switches it to their Claude subscription. "CLI not found" in the desktop app: Resume Studio needs the
command-line version too (https://claude.com/claude-code); everything else works without it. They can skip this if they don't plan to use Resume Studio:
`JH mark claude_login skipped`.

## chrome
Discovery and applying run in the user's own Chrome through Claude in Chrome. Test it: call
`mcp__claude-in-chrome__tabs_context_mcp` (load it with ToolSearch first if deferred).
- Works → `JH mark chrome ok`.
- Fails / tools missing → tell them: install the Claude in Chrome extension from https://claude.ai/chrome, sign in to it
  with the same Claude account, keep Chrome open, then in Claude Code make sure Chrome is enabled (in the CLI run
  `claude --chrome` or `/chrome`; in the desktop app, enable Claude in Chrome in its connectors/settings). Ask them to say
  "done", then test again. If they want to skip for now: `JH mark chrome skipped` (the site logins are then skipped too; only
  the public remote boards are searched, and they apply by hand).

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
| indeed | the country home page, e.g. https://kw.indeed.com/ (same host as its search address in profile.yaml) | a welcome with their name | https://secure.indeed.com/auth |
| bayt | https://www.bayt.com/en/myworkspace-j/ | Dashboard loads; header menu has "My CV" and "Log Out" | https://www.bayt.com/en/login/ |
| gulftalent | https://www.gulftalent.com/ | header shows their name/account menu, no "Sign in" | homepage → "Sign in" |
| naukrigulf | https://www.naukrigulf.com/ | header shows their name/"My Naukrigulf", no "Login" | homepage → "Login" |
| any other board | its homepage | header shows their name or an account menu, no "Sign in" | homepage → "Sign in" |

Indeed: never open `secure.indeed.com/settings/account` to check; it can trigger an emailed security code.
Redirected to a login/authwall/"Sign in" page = not signed in. When unsure, ask the user to glance at the tab.
Also suggest they complete each platform profile and upload a current CV there (some platforms apply with the profile CV).

## schedule
Offer a daily run at a time they choose (default 07:00 local) that finds, scores and tailors. It doesn't submit (the user can switch that on later:
README, "Submitting without asking"; don't offer it during setup).
- Claude desktop app with scheduled tasks (`mcp__scheduled-tasks__create_scheduled_task` available): create task
  `job-hunt-daily` with prompt `/job-hunt:daily` and cron `0 7 * * *` (local time). Say it runs while the app is open and the
  computer is awake; a missed run starts when the app opens next.
- Otherwise a cloud schedule (`/schedule`) is NOT suitable (no access to their Chrome or files). Suggest the simple way first:
  skip this and type `/job-hunt:daily` when they want new jobs. If they want it automatic, give them this to add themselves:
  - macOS / Linux, `crontab -e` (fill in the output of `command -v claude` and the data folder):
    `0 7 * * * cd "<data folder>" && JOB_HUNT_UNATTENDED=1 "<path to claude>" --chrome -p "/job-hunt:daily" --permission-mode acceptEdits --allowedTools "Bash(python3:*)" "mcp__claude-in-chrome" >> data/daily.log 2>&1`
  - Windows: Task Scheduler, "Create Basic Task", Daily, program = the path from `where claude`, with the same arguments after it
    (use `Bash(python:*)` if that is the command that works) and "Start in" = the data folder.
  `JOB_HUNT_UNATTENDED=1` makes the submit check refuse every application; `-p` runs and open daily runs are refused without it too.
  Have them run the same command once by hand: what it cannot do without asking shows up there, not at 7 in the morning.
Then `JH mark schedule ok` (or `skipped`).

## Finish
Show the final checklist, then the three things they'll use: `/job-hunt:daily` (find + prepare),
`/job-hunt:apply` (review the queue and say go), `/job-hunt:dashboard`. Offer to run the first daily search now; say it looks
back 7 days (30 on a site with few jobs for them), so it takes longer than the later ones.
