# Regions: country packs, boards and application norms

Ready-made example profiles live in `${CLAUDE_PLUGIN_ROOT}/examples/`. During setup, start from the closest one: copy
it to the data folder as `profile.yaml`, then change the lines marked `CHANGE` (city, floors, families). Every pack is
fictional and illustrative: salary floors are monthly in local currency, and `salary_benchmarks` values are
placeholders (marked `illustrative: true`) to be replaced with a published salary guide the user trusts.

Search URLs marked "unverified" in a pack's comments: on the first run, open the URL, check that the site's
date filter is applied, fix the parameter in profile.yaml if not, and say so in the run summary. The addresses hold the value for a
daily run (last 24 hours); for a longer look-back window change it as described in `discovery.md`, "How far back".
General discovery rules (one tab per board, human pace, stop on CAPTCHA or login walls) are in `discovery.md`; they apply to
every board below. Boards that need an account: the user signs in; Claude never creates accounts.

Norms below are common practice, not rules: when a posting asks for something else, follow the posting.
Resumes stay English-only and truthful everywhere.

## LinkedIn places (geoId)
LinkedIn's search page takes a place as a number, `geoId`. Two are verified (Dec 2026): `91000007` = EMEA, `103239229` = Kuwait.
For any other place, get it from LinkedIn and never guess it:
1. Open https://www.linkedin.com/jobs/search-results/ signed in, type the place in the location box and pick it from the list.
2. Copy the number after `geoId=` in the address.
3. Put it in the LinkedIn address in profile.yaml (`geoId=<number>` instead of `location=...`) and check that the results are from there.

The Gulf, UK, Germany and Netherlands packs search remote jobs in EMEA. For remote jobs in one country only, use its geoId. The
Australia, India, Singapore and US packs name the country (`location=...`) because their geoId is not verified: check the
results on the first run and switch to the geoId if they are wrong. "Worldwide" is not a place LinkedIn searches.

## United Kingdom: `examples/profile-uk.yaml`
- Boards: LinkedIn, Indeed UK (`uk.indeed.com`, `fromage=1`), Reed, Totaljobs, CV-Library (off by default),
  employer sites (Greenhouse, Lever, Workday).
- CV: 2 pages, no photo, no date of birth, nationality or marital status (equality law). "CV" is the usual word.
- Right to work: forms ask "Do you have the right to work in the UK?" and "Will you need sponsorship (Skilled Worker
  visa)?": answer from answers.yaml `work_authorization.uk_*`.
- Salary: usually posted as a yearly range ("£45,000–£55,000 per annum"). "Expected salary" fields take a yearly
  figure: `JH expected-salary <id> --period year`.
- Security-cleared (SC/DV) roles need years of UK residence; the pack rejects them (remove the phrases if cleared).

## Germany, English-speaking roles: `examples/profile-germany.yaml`
- Boards: LinkedIn, Indeed DE, StepStone, Arbeitnow (English and visa-sponsorship tags), englishjobs.de (off by
  default), Berlin startup boards and employer sites.
- The pack rejects postings that require fluent German (fließend / verhandlungssicher Deutsch, German C1/C2).
  Remove those phrases if the user speaks German well.
- CV ("Lebenslauf"): 1–2 pages; a photo and date of birth are traditional in German-language applications but not
  expected in English-language ones, and the plugin never adds them. Reverse-chronological, month/year dates.
- Salary: yearly gross ("€70.000–€85.000 brutto"). Forms often ask "Gehaltsvorstellung" (salary expectation): a
  yearly gross figure from answers.yaml, never invented. Many ask for the earliest start date and notice period
  (Kündigungsfrist), often 1–3 months.
- Work permit: EU Blue Card questions → answers.yaml `work_authorization.eu_authorized` and sponsorship answers.

## India: `examples/profile-india.yaml`
- Boards: LinkedIn, Naukri (`jobAge=1`), Indeed India, foundit (formerly Monster India), Instahyre (off by default),
  employer sites.
- Resume: 1–2 pages; no photo needed. Notice periods are long (30–90 days) and forms ask for them: answers.yaml
  `availability.notice_period`.
- Salary: CTC per year in lakhs ("12–18 LPA"). Forms ask "Current CTC" and "Expected CTC": current salary only if the
  user saved it (answers.yaml `compensation.current_salary`; default "Prefer not to say"), expected from answers.yaml.
  `salary-parse '12-18 LPA'` shows the monthly equivalent.
- The pack rejects postings with bond periods or security deposits (common traps); adapt as needed.

## Australia: `examples/profile-australia.yaml`
- Boards: SEEK (`daterange=1`), LinkedIn, Indeed AU, employer sites; government roles on APSjobs (manual).
- Resume: 2–3 pages, no photo; a short cover letter is common. Referees "available on request" unless the form asks.
- Salary: yearly, often "+ super" (superannuation on top). "$" in a job located in Australia is read as A$; amounts without a
  period are read as yearly.
- Work rights: forms ask about citizenship, permanent residency or visa (e.g. "full working rights"). Government
  and defence roles needing citizenship or clearance are rejected by the pack (remove if eligible).

## United Arab Emirates: `examples/profile-uae.yaml`
- Boards: LinkedIn, Bayt (all UAE jobs in the look-back window), GulfTalent, Naukri Gulf, Indeed AE, employer sites.
- CV: 2 pages; regional CVs often include nationality, visa status and a photo, but none is required and the plugin
  adds only what facts.yaml and answers.yaml hold. Notice period and visa status ("residence visa, transferable") are
  common form questions.
- Salary: monthly, often as a package (basic + housing + transport). Floors in the pack are monthly packages in AED.
- Emiratisation: private companies must hire a growing share of Emiratis, but most roles stay open to everyone. Posts
  that say "UAE nationals only" are rejected; the nationalization filter (`JH nationalization`) adds dated notes.

## Saudi Arabia: `examples/profile-saudi-arabia.yaml`
- Boards: LinkedIn, Bayt (`saudi-arabia`), GulfTalent, Naukri Gulf, Indeed SA, employer sites. The national portal
  for Saudi job seekers (Jadarat) is for nationals.
- CV: 2 pages; same regional habits as the UAE (nationality, Iqama status, photo are common but optional).
- Salary: monthly package (basic + housing + transport) in SAR.
- Saudization: many role families have national quotas (for example procurement, marketing, sales, accounting,
  administrative support, customer service, project management). The nationalization filter adds a soft warning to
  such jobs (dated and sourced in `data/nationalization.yaml`) and filters only explicit "Saudi nationals only"
  posts when the user's nationality is known and different.

## Singapore: `examples/profile-singapore.yaml`
- Boards: MyCareersFuture (government portal; most posts show a salary range), JobStreet, LinkedIn, Indeed SG,
  employer sites.
- Resume: 2 pages, no photo needed. Notice periods of 1–2 months are common.
- Salary: monthly gross in SGD ("$" in a job located in Singapore is read as S$). Expected-salary fields take a monthly figure.
- Work passes: Employment Pass applicants are assessed by the government (salary and the COMPASS points framework);
  roles marked "Singaporeans/PR only" are rejected by the pack (remove those phrases if the user is a citizen or PR).

## Netherlands: `examples/profile-netherlands.yaml`
- Boards: LinkedIn, Indeed NL, Nationale Vacaturebank (mostly Dutch; off by default), employer sites.
- The pack rejects postings that require fluent Dutch; remove the phrases if the user speaks Dutch.
- CV: 1–2 pages, no photo needed; a short motivation letter is common.
- Salary: yearly or monthly gross, often "excl. 8% holiday allowance". "€4.500" with a dot is read as 4,500.
- Work permits: the highly skilled migrant route has salary thresholds that change each year: check the IND site
  before advising, and answer sponsorship questions only from answers.yaml.

## United States, remote only: `examples/profile-us-remote.yaml`
- Boards: LinkedIn (United States + remote filter), Indeed (`l=Remote`), Wellfound (startups), Built In (off by
  default), remote boards, employer sites (Greenhouse, Lever, Ashby, Workday).
- Resume: 1–2 pages, no photo, no date of birth, nationality or marital status.
- Salary: yearly ranges are posted in many states by law. Expected-salary fields usually take a yearly figure.
- Work authorization: "authorized to work in the US?" and "will you now or in the future require sponsorship?" are
  separate questions: answer from answers.yaml `work_authorization.us_*`. EEO questions: decline when possible.
- Remote markers in the pack accept US-only remote roles and block roles limited to other regions; cleared roles
  (Secret, TS/SCI) are rejected.

## Kuwait and the wider Gulf: `examples/profile-kuwait-gulf.yaml`
The original pack: Kuwait onsite/hybrid plus remote (LinkedIn: EMEA; remote boards: worldwide), with Bayt, GulfTalent, Naukri Gulf and Indeed Kuwait.
Its role families and skip list are broad: change them to the user's own (lines marked `CHANGE`).
Kuwaitization makes government roles and many bank roles national-only; see `JH nationalization`.

## "Nationals only" posts, everywhere
One check handles all of them ("Kuwaiti nationals only", "Nationality: Emirati", "Singaporeans only", "must be a US citizen"):
filtered with `nationals only (<Country>): ...` when the saved nationality is another one, kept and flagged when it is not
saved or when permanent residents count too. A phrase on the pack's `hard_reject_phrases` (the Gulf and Singapore packs list
some) also filters while no nationality is saved; a user who is a national there must save it. "Preferred" never filters. After saving a nationality: `JH nat-check --all`.

## Salary benchmarks
`salary_benchmarks` in profile.yaml lets the salary check say "above market" for ranges above the user's own
benchmark. The packs ship illustrative placeholders only. To make it useful, the user copies figures from a published
salary guide (recruiter guides, government wage data) and sets `source:` to where they came from. Never present the
illustrative values as market data.
