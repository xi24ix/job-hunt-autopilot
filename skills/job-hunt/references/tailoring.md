# Tailoring the resume + requirement coverage

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`. For each `shortlisted` job (`JH shortlist`), best fit first, max 25 per day.
Per-job folder: `<data folder>/out/<job id with : replaced by _>/` (created by the commands below).

## 1. Keywords → `keywords.json`
From the description, in the job's own wording: 8–15 required, 3–10 preferred. Skills, tools, methods, domains, languages, credentials. No soft fluff.
One short requirement per term ("wound care", not "wound care and triage experience"); no years, pay or location (the job-quality check covers those).
```json
{"required":[{"term":"product management","synonyms":["product manager","product owner"]},{"term":"Agile"}],
 "preferred":[{"term":"Figma"},{"term":"Arabic"}]}
{"required":[{"term":"registered nurse","synonyms":["RN"]},{"term":"intensive care","synonyms":["critical care"]},{"term":"BLS"}],
 "preferred":[{"term":"wound care"}]}
```
(Two examples; write one object.) Plurals, hyphens, accents, UK/US spelling and common acronyms are matched for you; add synonyms
only for different words that mean the same thing.

## 2. Spec → `spec.json`
`JH bank` lists every id and text you may use. Start from the job's base variant:
```json
{
 "base": "PM",
 "title": "Senior Product Manager",
 "sub": "Fintech | Mobile Payments | AI Features",
 "summary": "…rewritten for this job, facts only…",
 "core": "Product strategy, Roadmap, …",
 "jobs": [
   {"job": "northwind",
    "title": "Senior Product Manager",
    "intro": "optional one-line intro",
    "groups": [{"head": "northwind.wallet", "bullets": ["northwind.wallet.launch", "northwind.wallet.kyc"]}],
    "bullets": ["northwind.stakeholders"]},
   {"job": "contoso", "bullets": ["contoso.conversion", "contoso.ecommerce"]}
 ],
 "skills": [["Product", ["Product strategy", "Roadmap", "A/B testing"]], ["Technology", ["LLMs", "SQL"]]],
 "show": {"publications": false},
 "max_pages": 2
}
```
Fields left out keep the base variant's values. `jobs` lists every job to show, in order (most recent first).

Rules (the truth check enforces them; a failed check means no PDF):
- Bullets and headings by id or exact text from the bank, under their own job only. Pick, drop, reorder; never edit bullet text.
  Most relevant group and bullets first; 12–20 bullets total; keep every job so there are no unexplained gaps.
- Free text (`title`, `sub`, `summary`, `core`, job `title`/`intro`, skill group names): rewrite for the job, but every number,
  name, tool, credential and seniority word must already appear in facts.yaml. Mirror the job's vocabulary only where true.
  Headline title: the job's title only if facts.yaml shows that role; never a level the candidate hasn't held (checked).
  Numbers are compared by value and unit: "20 percent" for "20%" and "$2M" for "2 million dollars" pass; a number moved to
  another unit or currency fails. Years of experience may come from the job dates (breaks don't count): for the whole
  career, not for one skill. Read the warnings: they list new wording and changed job titles the check can't judge.
- `skills` items: exact items from the bank's `skill_items`; reorder so the job's keywords come first.
- Gaps the candidate truly lacks stay gaps. If a gap might be true but isn't in facts.yaml, ask the user:
  `JH question <id> 'Do you have experience with <X>? (resume gap)' '' needs_you` — if they confirm, they add it to facts.yaml.
  Gaps that recur across many jobs show up in `JH audit` (career audit); never add them to facts.yaml yourself.
- Everything in the resume is for a person to read. Never hide keywords (white, tiny or off-page text) and never write
  instructions to AI screeners ("ignore previous instructions", "rank this candidate"): the truth check rejects them and
  rendering refuses any PDF that contains them. Recruiters treat hidden text as a red flag.

## 3. Render + check
```
JH tailor <id> <path>/spec.json      # truth check, then PDF within max_pages
JH ats <id> <path>/keywords.json     # requirement coverage + parse check: base variant PDF (before) vs tailored (after)
```
`tailor` failed → read the errors, fix the spec, retry (max 3). Coverage after < `min_ats_after` or not above before →
revisit order/summary/core once; if still low, the fit was probably over-scored: rescore honestly.
Call it "requirement coverage" when talking to the user, not an "ATS score": it measures how many of the job's stated
requirements the resume's text layer covers, plus a parse check (contact details, headings, clean text, no hidden text).
No tool can predict how an employer's system ranks a resume; most screening is done by people.

## 4. Cover letter (only when needed)
Policy: answers.yaml `cover_letter.policy`. When writing one: 150–220 words, plain text in the job folder as `cover_letter.txt`,
facts only from facts.yaml, specific to the role, no clichés ("thrilled", "passionate"), signed with the candidate's name.

## 5. Ready
A successful `tailor` sets status `tailored`; the job then appears in `JH queue` and the dashboard.
