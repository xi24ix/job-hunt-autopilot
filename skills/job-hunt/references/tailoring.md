# Tailoring the resume + ATS score

JH = `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/jh.py"`. For each `shortlisted` job (`JH shortlist`), best fit first, max 25 per day.
Per-job folder: `<data folder>/out/<job id with : replaced by _>/` (created by the commands below).

## 1. Keywords → `keywords.json`
From the description, in the job's own wording: 8–15 required, 3–10 preferred. Skills, tools, methods, domains, languages, credentials. No soft fluff.
```json
{"required":[{"term":"product management","synonyms":["product manager","product owner"]},{"term":"Agile"}],
 "preferred":[{"term":"Figma"},{"term":"Arabic"}]}
```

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
  Headline title: the job's title only if facts.yaml shows that role; never a level the candidate hasn't held.
- `skills` items: exact items from the bank's `skill_items`; reorder so the job's keywords come first.
- Gaps the candidate truly lacks stay gaps. If a gap might be true but isn't in facts.yaml, ask the user:
  `JH question <id> 'Do you have experience with <X>? (resume gap)' '' needs_you` — if they confirm, they add it to facts.yaml.

## 3. Render + check
```
JH tailor <id> <path>/spec.json      # truth check, then PDF within max_pages
JH ats <id> <path>/keywords.json     # ATS before (base variant PDF) vs after (tailored)
```
`tailor` failed → read the errors, fix the spec, retry (max 3). ATS after < `min_ats_after` or not above before →
revisit order/summary/core once; if still low, the fit was probably over-scored: rescore honestly.

## 4. Cover letter (only when needed)
Policy: answers.yaml `cover_letter.policy`. When writing one: 150–220 words, plain text in the job folder as `cover_letter.txt`,
facts only from facts.yaml, specific to the role, no clichés ("thrilled", "passionate"), signed with the candidate's name.

## 5. Ready
A successful `tailor` sets status `tailored`; the job then appears in `JH queue` and the dashboard.
