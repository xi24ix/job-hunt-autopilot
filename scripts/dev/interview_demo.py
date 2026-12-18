"""Fictional interview questions for demos (Sara Haddad, a made-up product manager).

Used by demo_seed.py (a ready set written straight to out/<job>/interview/, in the shape features/interview_prep.py
stores) and fake_claude.py (the `interview_prep` task in mode `questions`, saved through the real
`interview-questions-save` / `interview-brief-save` commands). Never real data; links are example.com addresses.
"""
import datetime as dt, json
from pathlib import Path

POOL = [
    ('behavioral', 'Tell me about a product you launched that did not go to plan. What did you do?',
     'They want to see how you handle setbacks and whether you own the result.',
     'At Northwind Digital the first wallet top-up flow converted well below plan in its first week. I pulled the funnel with the '
     'analyst, found the card-verification step lost most users, and shipped a lighter check with the risk team. Conversion '
     'recovered within a few weeks, and the review became a standing item on our launch checklist.',
     ['Name the miss with a number', 'What you learned, not who was at fault', 'The fix and its measured result'],
     ['What would you do differently?', 'How did you tell leadership?'],
     [('resume', 'Northwind Digital', 'Launched the Northwind wallet'), ('facts', 'northwind.wallet.launch', 'wallet launch')], False, ''),
    ('behavioral', 'Describe a time you disagreed with engineering on scope.',
     'Checks how you negotiate trade-offs without authority.',
     'For the support assistant, engineering wanted to delay launch for full multilingual support. I proposed Arabic and English first, '
     'with a measured fallback to human agents, and we agreed on exit criteria for the next languages. We launched four weeks earlier.',
     ['Shared goal first', 'A concrete compromise', 'Agreed criteria, not opinions'],
     ['How did you keep the relationship healthy?'],
     [('facts', 'northwind.ai.bot', 'LLM support assistant'), ('answers', 'languages', 'Arabic (professional), English')], False, ''),
    ('behavioral', 'Tell me about a time you used data to change a stakeholder\'s mind.',
     'Tests whether you lead with evidence.',
     'The commercial team wanted a loyalty tier based on spend. I showed with cohort data that frequency predicted retention twice as well. '
     'We ran an A/B test and the frequency tier kept more customers coming back, so we shipped it.',
     ['The belief you challenged', 'The data, simply', 'The test and the result'],
     ['What if the test had failed?'],
     [('facts', 'contoso.conversion', 'checkout A/B tests'), ('resume', 'Skills', 'A/B testing, SQL basics')], False, ''),
    ('technical', 'How would you evaluate an LLM feature before launch?',
     'They want a practical evaluation approach, not buzzwords.',
     'I start from the user task and failure costs. For the support assistant we built a test set of real, anonymised tickets, '
     'scored answers for correctness and tone with two reviewers, set a threshold for handing over to a human, and watched deflection and '
     'complaint rates after launch.',
     ['Task-based test set', 'Human review with clear rubric', 'Guardrails and hand-over', 'Post-launch metrics'],
     ['How do you handle hallucinations?', 'Who owns the evaluation set?'],
     [('resume', 'Northwind Digital', 'LLM support assistant'), ('facts', 'northwind.ai.eval', 'weekly quality reviews before each model update')], False, ''),
    ('technical', 'Walk me through how a card payment is authorised.',
     'A payments role checks domain basics.',
     'The merchant sends the request through the acquirer to the card network, which routes it to the issuer. The issuer checks funds, '
     'risk and strong customer authentication, then approves or declines; clearing and settlement follow later. In the wallet launch I worked mostly on the '
     'issuer-side risk step.',
     ['Merchant, acquirer, network, issuer', 'Authorisation vs settlement', 'Where your experience sits'],
     ['Where do most declines come from?'],
     [('facts', 'northwind.wallet.kyc', 'wallet onboarding and risk checks')], False, ''),
    ('technical', 'How would you design the data model for marketplace seller payouts?',
     'Tests structured thinking about a system you have not built.',
     'I would start from the payout events and reconciliation needs: sellers, orders, fees, balances and payouts, with an immutable ledger '
     'of entries. I have not built a marketplace payout system myself; I would lean on the finance and engineering leads for the edge cases.',
     ['Ledger entries, not mutable balances', 'Reconciliation first', 'Be open about what you have not done'],
     ['How would you handle refunds after payout?'],
     [('facts', 'northwind.wallet.kyc', 'wallet onboarding and risk checks')], True,
     'Your facts do not show marketplace payouts. Say how you would approach it, and do not claim you have built one.'),
    ('role', 'Why this marketplace role, and why now?',
     'They test motivation and whether you researched the company.',
     'Meridian Souq is growing its seller base across the Gulf, and the role joins payments and marketplace growth, which is where my '
     'last four years have been. I want to own a two-sided product end to end.',
     ['One fact about them', 'The overlap with your experience', 'What you want next'],
     ['What do you know about our sellers?'],
     [('notes', 'job description', 'Group Product Manager, Marketplace'), ('resume', 'Summary', 'payments and AI product manager')], False, ''),
    ('role', 'What would you do in your first 90 days?',
     'Checks how you learn before acting.',
     'In the first month I would meet sellers, support and engineering, and read the metrics. In the second, agree a few bets with '
     'the team. By the end of the third, ship the first small one and set the quarterly roadmap.',
     ['Listen, then focus, then ship', 'Name the people you would meet', 'One early win'],
     ['What if the roadmap is already set?'],
     [('notes', 'job description', 'Group Product Manager, Marketplace')], False, ''),
    ('role', 'How do you prioritize a roadmap with many stakeholders?',
     'Tests your decision framework.',
     'I score bets on impact, confidence and effort, but the real work is agreeing the goal first. At Northwind I ran a monthly review where '
     'each stakeholder brought one bet, and we published why each was in or out.',
     ['Agree the goal', 'A simple scoring frame', 'Transparency about what is out'],
     ['Give an example of something you said no to.'],
     [('resume', 'Northwind Digital', 'Owned the wallet roadmap'), ('facts', 'northwind.wallet.roadmap', 'roadmap and backlog')], False, ''),
    ('culture', 'How do you work with teams across time zones and cultures?',
     'Gulf teams are often multinational; they check collaboration.',
     'I write decisions down, keep meetings to overlap hours, and adapt to how people prefer to disagree. At Northwind the team spanned '
     'Kuwait, Cairo and Bangalore.',
     ['Written decisions', 'Overlap hours', 'Respect for different styles'],
     ['Tell me about a misunderstanding.'],
     [('facts', 'northwind.stakeholders', 'engineering, design, compliance and banking partners')], False, ''),
    ('culture', 'What kind of manager brings out your best work?',
     'They test fit with the hiring manager.',
     'One who sets clear goals, gives context on the business, and lets me decide the how. I like frequent short check-ins over long reviews.',
     ['Be honest and specific', 'Keep it positive'],
     [],
     [('answers', 'work_style', 'saved answer')], False, ''),
    ('salary', 'What are your salary expectations?',
     'They test whether your range fits theirs.',
     'I would like to understand the full package first. Based on the role and the market in Kuwait, I will share a range that fits it.',
     ['Give a range you checked', 'Anchor on the role, not your last pay', 'Mention the full package'],
     ['Is that flexible?'],
     [('answers', 'compensation.expected_onsite_monthly', 'not saved yet')], True,
     'Your expected salary is not saved yet. Decide a range before the call and save it in Questions, so forms use it too.'),
    ('salary', 'What is your notice period?',
     'Logistics, and a check on how soon you can start.',
     'I can confirm my notice period and start date once I have checked my contract.',
     ['Say it plainly'],
     [],
     [('answers', 'notice_period', 'not saved yet')], True, 'Your notice period is not saved yet. Check your contract and save it in Questions.'),
    ('curveball', 'If you could remove one feature from our app tomorrow, which would it be?',
     'Tests product judgement and whether you used their product.',
     'I would look at the in-app chat with sellers: in my test it was hard to find and duplicated WhatsApp. I would check the usage data '
     'before deciding, though.',
     ['Use their product before the call', 'Have a view, hold it lightly'],
     ['What would you build instead?'],
     [('memory', 'your notes from chat', 'you tried the app on Dec 15')], True,
     'This depends on using their app first. Try it before the call; your facts cannot answer it.'),
    ('curveball', 'How many delivery riders does Kuwait City need on a Friday evening?',
     'An estimation question to see how you reason.',
     'I would estimate orders per hour from population, order rate and peak share, then divide by deliveries per rider per hour, and state '
     'each assumption out loud.',
     ['Structure first', 'Say assumptions', 'Sanity-check the result'],
     [],
     [], True, 'No fact covers this. The structure matters more than the number.'),
    ('behavioral', 'Tell me about your proudest result.',
     'A chance to lead with your strongest story.',
     'Launching the Northwind wallet: it reached 120,000 active users in its first year. I led product across engineering, design, compliance and our banking partners.',
     ['One number', 'Your part, clearly', 'Why it mattered to customers'],
     ['What was hardest about it?'],
     [('resume', 'Northwind Digital', '120,000 active users'), ('facts', 'northwind.wallet.launch', 'wallet launch')], False, ''),
    ('technical', 'Which metrics would you track for a marketplace checkout?',
     'Checks metric fluency.',
     'Checkout conversion by step, payment success rate by method, time to pay, refund and chargeback rates, and repeat purchase within a month.',
     ['Funnel by step', 'Payment success by method', 'A quality guardrail'],
     ['Which one would you own first?'],
     [('resume', 'Skills', 'Amplitude, SQL basics, KPIs')], False, ''),
    ('role', 'Have you managed other product managers?',
     'Group PM roles often include people management.',
     'Not formally. I mentored two associate PMs at Northwind and led the product reviews for my area. I would be glad to grow into managing.',
     ['Be exact about what you have done', 'Show the closest evidence'],
     ['How would you coach a struggling PM?'],
     [('facts', 'Northwind mentoring', 'mentored two associate PMs')], True,
     'Your facts show mentoring, not line management. Say so plainly; do not stretch it.'),
]


def _q(i, item, batch):
    cat, q, why, ans, pts, fus, srcs, gap, note = item
    return {'id': i, 'n': i, 'question': q, 'category': cat, 'why': why, 'answer': ans, 'points': pts, 'follow_ups': fus,
            'sources': [{'type': t, 'ref': r, 'text': x} for t, r, x in srcs], 'gap': gap, 'gap_note': note or None,
            'practiced': False, 'user_answer': None, 'batch': batch}


def path(home, job_id):
    return Path(home) / 'out' / job_id.replace(':', '_') / 'interview' / 'questions.json'


def load(home, job_id):
    p = path(home, job_id)
    return json.loads(p.read_text()) if p.exists() else {'questions': [], 'batches': [], 'next_id': 1}


def save(home, job_id, data):
    p = path(home, job_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def generate(home, job_id, count=10, focus=None, regenerate=False, at=None, company=None, brief_only=False):
    """Append `count` questions (focus = a category or None) and write the company brief the first time.
    brief_only=True refreshes just the brief. Returns the stored data."""
    data = {'questions': [], 'batches': []} if regenerate else load(home, job_id)
    if company is not None and (brief_only or regenerate or not brief_path(home, job_id).exists()):
        bp = brief_path(home, job_id); bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(json.dumps(brief(company), ensure_ascii=False, indent=1))
    if brief_only:
        return data
    have = {q['question'] for q in data['questions']}
    pool = [x for x in POOL if x[1] not in have and (not focus or x[0] == focus)]
    if len(pool) < count:   # top up from the rest so a batch is never short
        pool += [x for x in POOL if x[1] not in have and x not in pool]
    batch = len(data['batches']) + 1
    start = len(data['questions'])
    for k, item in enumerate(pool[:count]):
        data['questions'].append(_q(start + k + 1, item, batch))
    data['batches'].append({'n': batch, 'at': at or dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                            'count': min(count, len(pool)), 'focus': focus})
    data['next_id'] = len(data['questions']) + 1
    save(home, job_id, data)
    return data


def brief(company, today=None, social=True):
    """A fictional company brief in the stored shape (see validate_brief in features/interview_prep.py).
    social=False leaves out LinkedIn/X/... links: the backend only accepts those on their real domains, and demo data
    uses example.com addresses only."""
    as_of = (today or dt.date.today()).isoformat()
    slug = ''.join(ch if ch.isalnum() else '-' for ch in (company or 'company').lower()).strip('-')
    site = f'https://{slug}.example.com'
    if company != 'Meridian Souq':
        return {'name': company, 'status': 'unavailable', 'as_of': as_of, 'one_liner': None, 'industry': None, 'founded': None,
                'hq': None, 'funding_or_revenue': None, 'locations': [], 'products': [], 'sources': {},
                'size': {'employees': None, 'range': None, 'source': None}, 'ownership': None, 'leadership': [], 'recent_news': [],
                'culture': [], 'links': {'website': None, 'careers': None, 'linkedin': None, 'x': None, 'instagram': None, 'facebook': None,
                                         'youtube': None, 'glassdoor': None, 'crunchbase': None, 'other': []},
                'talking_points': [], 'unknowns': ['one_liner', 'size', 'founded', 'hq', 'ownership', 'recent_news', 'links.website']}
    links = {'website': site, 'careers': f'{site}/careers', 'linkedin': None, 'x': None, 'instagram': None, 'facebook': None,
             'youtube': None, 'glassdoor': None, 'crunchbase': None,
             'other': [{'label': 'Newsroom', 'url': f'{site}/news'}, {'label': 'Seller Hub', 'url': f'https://sellers.{slug}.example.com'}]}
    if social:
        links.update(linkedin='https://linkedin.example.com/company/meridian-souq', x='https://x.example.com/meridiansouq',
                     instagram='https://instagram.example.com/meridiansouq', youtube='https://youtube.example.com/@meridiansouq',
                     glassdoor='https://glassdoor.example.com/meridian-souq', crunchbase='https://crunchbase.example.com/organization/meridian-souq')
    return {
        'name': company, 'status': 'partial', 'as_of': as_of,
        'one_liner': 'Online marketplace for Gulf sellers, from groceries to electronics, with its own payments and delivery.',
        'industry': 'E-commerce marketplace', 'founded': '2016', 'hq': 'Kuwait City, Kuwait',
        'funding_or_revenue': 'Series C, USD 85M (2025)',
        'locations': ['Kuwait City', 'Riyadh', 'Dubai', 'Manama'],
        'products': ['Meridian Souq app and website', 'Souq Pay: wallet and pay-later at checkout', 'Seller Hub: listings, payouts, ads'],
        'sources': {'one_liner': f'{site}/about', 'industry': f'{site}/about', 'founded': f'{site}/about', 'hq': f'{site}/contact',
                    'locations': f'{site}/contact', 'products': site, 'funding_or_revenue': f'{site}/news/series-c'},
        'size': {'employees': 1400, 'range': '1,001-5,000', 'source': f'{site}/about'},
        'ownership': {'type': 'private', 'ticker': None, 'source': 'https://directory.example.com/meridian-souq'},
        'leadership': [{'name': 'Layla Al-Rashid', 'role': 'Co-founder and CEO', 'source': f'{site}/team'},
                       {'name': 'Omar Saleh', 'role': 'Head of Product', 'source': f'{site}/team'},
                       {'name': 'Karim Nassar', 'role': 'CTO', 'source': f'{site}/news'}],
        'recent_news': [
            {'date': '2026-11-20', 'title': 'Meridian Souq opens Seller Hub to new sellers in Saudi Arabia',
             'summary': 'Expansion of the seller programme with faster payouts.', 'url': f'{site}/news/seller-hub-ksa', 'source': 'Company newsroom'},
            {'date': '2026-09-02', 'title': 'Souq Pay adds instalments at checkout',
             'summary': 'Pay-later with a regional partner bank.', 'url': 'https://news.example.com/souq-pay-instalments', 'source': 'Regional business news'},
            {'date': '2026-03-18', 'title': 'Delivery delays during Ramadan peak draw complaints',
             'summary': 'The company apologised and added riders; worth knowing, not worth raising first.', 'url': 'https://news.example.com/meridian-delays',
             'source': 'Regional business news'}],
        'culture': [{'text': 'Values listed: customer obsession, ownership, speed', 'source': f'{site}/careers'},
                    {'text': 'Hybrid: three office days a week in Kuwait City', 'source': f'{site}/careers'}],
        'links': links,
        'talking_points': ['Seller Hub is expanding to Saudi Arabia: ask how payouts scale across currencies, and connect it to your wallet launch.',
                           'Souq Pay instalments: your payments risk work maps directly.',
                           'They value speed: use the support assistant story, launched weeks earlier than planned.'],
        'unknowns': ['revenue', 'Glassdoor rating', 'size of the product team'],
    }


def brief_path(home, job_id):
    return Path(home) / 'out' / job_id.replace(':', '_') / 'interview' / 'company.json'


def items(have=(), count=10, focus=None, memory=False):
    """Question items for `interview-questions-save` (no ids; the backend numbers them)."""
    pool = [x for x in POOL if x[1] not in have and (not focus or x[0] == focus)]
    if len(pool) < count:
        pool += [x for x in POOL if x[1] not in have and x not in pool]
    out = []
    for item in pool[:count]:
        q = _q(0, item, 0)
        for k in ('id', 'n', 'practiced', 'user_answer', 'batch'):
            q.pop(k)
        if not memory:
            q['sources'] = [dict(s, type='notes') if s['type'] == 'memory' else s for s in q['sources']]
        out.append(q)
    return out
