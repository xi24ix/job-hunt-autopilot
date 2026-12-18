"""Metrics for the dashboard."""
import datetime as dt, json
import db, rules


def _start(days):
    d = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=days)
    return d.isoformat()


INTERVIEW_OUT = ('interview', 'assessment', 'offer')
INTERVIEW_STAGE = ('screening', 'interview', 'final', 'offer', 'accepted')


def reached_interview(c):
    """Ids of jobs that got as far as an assessment or interview, also when they were turned down afterwards (the job's
    current outcome only says "rejected"). Moves the user undid do not count."""
    cols = {r[1] for r in c.execute('PRAGMA table_info(jobs)')}
    stage = 'stage' if 'stage' in cols else 'NULL'
    ids, closed = set(), set()
    for jid, oc, st in c.execute(f'SELECT id, outcome, {stage} FROM jobs WHERE applied_at IS NOT NULL'):
        if oc in INTERVIEW_OUT or st in INTERVIEW_STAGE:
            ids.add(jid)
        elif oc == 'rejected' or st in ('rejected', 'withdrawn', 'ghosted'):
            closed.add(jid)
    past = {}
    for jid, ts, kind, detail in c.execute("SELECT job_id, ts, kind, detail FROM events WHERE kind IN ('status','stage') ORDER BY id"):
        if jid not in closed:
            continue
        try:
            d = json.loads(detail or '{}')
        except ValueError:
            continue
        h = past.setdefault(jid, [])
        if d.get('undo'):                    # takes back the last move and the outcome saved with it
            t = h[-1][0] if h else None
            while h and h[-1][0] == t:
                h.pop()
        elif kind == 'stage':
            h.append((ts, d.get('to') in INTERVIEW_STAGE))
        elif d.get('outcome'):
            h.append((ts, d['outcome'] in INTERVIEW_OUT))
    return ids | {jid for jid, h in past.items() if any(x for _, x in h)}


def stats():
    p = rules.profile()
    with db.connect() as c:
        q = lambda s, *a: c.execute(s, a).fetchone()[0]
        applied = "status='applied'"
        today, week = _start(0), _start(6)
        n_applied = q(f'SELECT COUNT(*) FROM jobs WHERE {applied}')
        responded = q(f"SELECT COUNT(*) FROM jobs WHERE {applied} AND outcome IN ('received','rejected','interview','assessment','offer')")
        itv = json.dumps(sorted(reached_interview(c)))
        is_itv = 'id IN (SELECT value FROM json_each(?))'
        is_reply = f"(outcome IN ('rejected','interview','assessment','offer') OR {is_itv})"
        human = q(f'SELECT COUNT(*) FROM jobs WHERE {applied} AND {is_reply}', itv)
        interviews = q(f'SELECT COUNT(*) FROM jobs WHERE {applied} AND {is_itv}', itv)
        funnel = {
            'found': q('SELECT COUNT(*) FROM jobs'),
            'passed_filters': q("SELECT COUNT(*) FROM jobs WHERE status NOT IN ('filtered_out','duplicate')"),
            'good_fit': q('SELECT COUNT(*) FROM jobs WHERE fit_score>=?', p['thresholds']['shortlist_fit']),
            'tailored': q('SELECT COUNT(*) FROM jobs WHERE resume_path IS NOT NULL'),
            'applied': n_applied,
            'responded': human,
            'interview': interviews,
        }
        by = lambda col: [dict(r) for r in c.execute(
            f"SELECT {col} AS k, COUNT(*) AS applied, SUM({is_itv}) AS interviews, "
            f"SUM(COALESCE({is_reply},0)) AS responses FROM jobs WHERE {applied} GROUP BY {col} ORDER BY applied DESC", (itv, itv))]
        daily = [dict(r) for r in c.execute(
            f"SELECT substr(applied_at,1,10) AS day, COUNT(*) AS n FROM jobs WHERE {applied} AND applied_at>=? GROUP BY day ORDER BY day",
            (_start(29),))]
        status_counts = {r[0]: r[1] for r in c.execute('SELECT status, COUNT(*) FROM jobs GROUP BY status')}
        runs = [dict(r) for r in c.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 10')]
        avg = c.execute(f'SELECT AVG(fit_score), AVG(ats_after), AVG(ats_before) FROM jobs WHERE {applied}').fetchone()
        groups = {}
        for (r,) in c.execute("SELECT status_reason FROM jobs WHERE status='filtered_out'"):
            g = rules.reason_group(r)
            eg = r or g                      # "<group> (<one example>)": the dashboard shows the part before " (" as the label
            eg = f'{g} ({eg[len(g) + 2:]})' if eg.startswith(g + ': ') else eg
            groups.setdefault(g, [eg, 0])[1] += 1
        filtered = [{'reason': eg, 'n': n} for eg, n in sorted(groups.values(), key=lambda x: (-x[1], x[0]))[:8]]
    L = p.get('locations') or {}
    scope = f"{', '.join(L.get('onsite_hybrid_allowed') or [])} onsite/hybrid · remote: " + \
            (', '.join((L.get('remote_allowed_markers') or [])[:3]) + '…' if L.get('remote_allowed_markers') else 'off')
    return {
        'scope': scope,
        'kpi': {
            'applied_today': q_today(today), 'applied_week': q_since(week), 'applied_total': n_applied,
            'response_rate': round(100 * human / n_applied) if n_applied else None,
            'interview_rate': round(100 * interviews / n_applied) if n_applied else None,
            'avg_fit': round(avg[0]) if avg[0] else None, 'avg_ats_after': round(avg[1]) if avg[1] else None,
            'avg_ats_before': round(avg[2]) if avg[2] else None,
            'needs_you': status_counts.get('needs_you', 0), 'queued': status_counts.get('tailored', 0) + status_counts.get('queued', 0),
            'daily_cap': p['caps']['per_day_total'], 'acknowledged': responded,
        },
        'funnel': funnel, 'by_platform': by('platform'), 'by_family': by('family'), 'by_mode': by('work_mode'),
        'daily': daily, 'status_counts': status_counts, 'runs': runs, 'filtered_reasons': filtered,
    }


def q_today(start):
    with db.connect() as c:
        return c.execute("SELECT COUNT(*) FROM jobs WHERE status='applied' AND applied_at>=?", (start,)).fetchone()[0]


def q_since(start):
    return q_today(start)
