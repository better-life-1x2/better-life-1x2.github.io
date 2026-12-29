"""Përditëson data.json: ndeshjet e 7 ditëve, prognozat, rezultatet dhe tabelat.
Prognoza e një ndeshjeje ngrihet në mëngjesin e ditës së saj dhe nuk ndryshon më."""
import json, re, sys, unicodedata, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from math import exp, factorial
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Belgrade')
API = 'https://site.api.espn.com/apis/'
LEAGUES = {  # id te ne: (kodi i burimit, emri)
 'epl': ('eng.1', 'Premier League'), 'liga': ('esp.1', 'La Liga'), 'seriea': ('ita.1', 'Serie A'),
 'bundes': ('ger.1', 'Bundesliga'), 'ligue1': ('fra.1', 'Ligue 1'),
 'ch': ('eng.2', 'Angli: Championship'), 'l1': ('eng.3', 'Angli: League One'), 'l2': ('eng.4', 'Angli: League Two'),
 'nl': ('eng.5', 'Angli: National League'), 'pt': ('por.1', 'Portugali: Liga Portugal'),
 'es2': ('esp.2', 'Spanjë: La Liga 2'), 'it2': ('ita.2', 'Itali: Serie B'), 'de2': ('ger.2', 'Gjermani: 2. Bundesliga'),
 'fr2': ('fra.2', 'Francë: Ligue 2'), 'nl1': ('ned.1', 'Holandë: Eredivisie'), 'nl2': ('ned.2', 'Holandë: Eerste Divisie'),
 'be': ('bel.1', 'Belgjikë: Pro League'), 'tr': ('tur.1', 'Turqi: Süper Lig'), 'gr': ('gre.1', 'Greqi: Super League'),
 'sc': ('sco.1', 'Skoci: Premiership'), 'at': ('aut.1', 'Austri: Bundesliga'), 'dk': ('den.1', 'Danimarkë: Superliga'),
 'sa': ('ksa.1', 'Arabi Saudite: Pro League')}
BACK = int(sys.argv[1]) if len(sys.argv) > 1 else 1  # sa ditë mbrapa merren rezultatet
DEAD = {'STATUS_POSTPONED', 'STATUS_CANCELED', 'STATUS_ABANDONED'}

def get(url):
    for _ in range(3):
        try:
            with urllib.request.urlopen(API + url, timeout=25) as r: return json.load(r)
        except Exception as e: err = e
    print('s’u lexua:', url, err, file=sys.stderr)

def clean(n): return n if n == 'Paris FC' else re.sub(r' A?FC$', '', n)
def norm(n): return re.sub(r'[^a-z ]', '', unicodedata.normalize('NFKD', n.replace('ø', 'o')).encode('ascii', 'ignore').decode().lower())
def sim(a, b):
    a, b = norm(a), norm(b); A, B = set(a.split()), set(b.split())
    return max(SequenceMatcher(None, a, b).ratio(), .9 if A and B and (A <= B or B <= A) else 0)

def dec(v):  # kuota amerikane -> evropiane
    try: v = float(str(v).replace('EVEN', '100'))
    except ValueError: return None
    return round(1 + (v / 100 if v > 0 else 100 / -v), 2) if abs(v) >= 100 else None

def odds(c):
    o = next((x for x in c.get('odds') or [] if x), None)
    if not o: return {}
    def last(*path):
        x = o
        for k in path: x = (x or {}).get(k) or {}
        return (x.get('close') or x.get('open') or {})
    ml = [dec(last('moneyline', z).get('odds') or (o.get(z + 'TeamOdds') or {}).get('moneyLine')) for z in ('home', 'away')]
    dr = dec(last('moneyline', 'draw').get('odds') or (o.get('drawOdds') or {}).get('moneyLine')); r = {}
    if all(ml) and dr: r['k'] = [ml[0], dr, ml[1]]
    ov, un = last('total', 'over'), last('total', 'under')
    if str(ov.get('line', ''))[1:] == '2.5' and dec(ov.get('odds')) and dec(un.get('odds')): r['kg'] = [dec(ov['odds']), dec(un['odds'])]
    return r

def table(code):
    d = get(f'v2/sports/soccer/{code}/standings'); out = []
    for c in (d or {}).get('children', []):
        for e in c['standings']['entries']:
            s = {x['name']: int(x.get('value') or 0) for x in e['stats'] if x['name'] != 'overall'}
            out.append(dict(id=e['team']['id'], n=clean(e['team']['displayName']), gp=s['gamesPlayed'], w=s['wins'], d=s['ties'],
                            l=s['losses'], f=s['pointsFor'], a=s['pointsAgainst'], p=s['points'], r=s.get('rank', 0)))
    return sorted(out, key=lambda t: (t['r'] or 99, -t['p']))

def day_events(code, day):
    d = get(f'site/v2/sports/soccer/{code}/scoreboard?dates={day:%Y%m%d}')
    if d is None: return None
    out = []
    for e in d.get('events', []):
        c = e['competitions'][0]; T = {x['homeAway']: x for x in c['competitors']}; st = e['status']['type']
        t = datetime.fromisoformat(e['date'].replace('Z', '+00:00')).astimezone(TZ)
        out.append(dict(g=e['id'], t=t.isoformat(timespec='seconds'), h=clean(T['home']['team']['displayName']), a=clean(T['away']['team']['displayName']),
                        hi=T['home']['team']['id'], ai=T['away']['team']['id'], done=st['completed'] and st['name'] not in DEAD, dead=st['name'] in DEAD, q=odds(c),
                        s=[int(T['home'].get('score') or 0), int(T['away'].get('score') or 0)]))
    return out

def pct(v):
    v = [100 * x / sum(v) for x in v]; b = [int(x) for x in v]
    for i in sorted(range(3), key=lambda i: b[i] - v[i])[:100 - sum(b)]: b[i] += 1
    return b

def predict(rows, hi, ai):
    R = {r['id']: r for r in rows}
    if hi not in R or ai not in R or sum(r['gp'] for r in rows) < 4 * len(rows): return None
    m = sum(r['f'] for r in rows) / sum(r['gp'] for r in rows); k = 6
    s = lambda i, c: (R[i][c] + k * m) / (R[i]['gp'] + k) / m
    x, y = m * 1.12 * s(hi, 'f') * s(ai, 'a'), m * .88 * s(ai, 'f') * s(hi, 'a')
    P = {(i, j): exp(-x - y) * x**i * y**j / factorial(i) / factorial(j) for i in range(10) for j in range(10)}
    q = lambda f: sum(v for z, v in P.items() if f(*z))
    return dict(p=pct([q(lambda i, j: i > j), q(lambda i, j: i == j), q(lambda i, j: i < j)]), o=round(100 * q(lambda i, j: i + j > 2)),
                b=round(100 * q(lambda i, j: i and j)), c=[list(z) for z, _ in sorted(P.items(), key=lambda z: -z[1])[:3]])

def main():
    D = json.load(open('data.json')); before = json.dumps(D, sort_keys=True)
    now = datetime.now(TZ); today = now.strftime('%Y-%m-%d')
    locked = set(D.setdefault('locked', [])); M = D['matches']
    full = D.get('day') != today          # hera e parë sot: merr edhe ndeshjet e reja
    open_ = {(m['l'], m['t'][:10]) for m in M if 's' not in m and 'x' not in m and m['t'][:10] >= (now - timedelta(3)).strftime('%Y-%m-%d')
             and datetime.fromisoformat(m['t']) < now - timedelta(minutes=100)}
    jobs = {(l, d) for l, d in open_ if l in LEAGUES}
    if full: jobs |= {(l, (now + timedelta(i)).strftime('%Y-%m-%d')) for l in LEAGUES for i in range(-BACK, 7)}
    jobs |= {(m['l'], today) for m in M if m['l'] in LEAGUES and datetime.fromisoformat(m['t']) > now and m['t'][:10] == today}
    jobs |= {(m['l'], m['t'][:10]) for m in M if m['l'] in LEAGUES and m['t'][:10] == (now + timedelta(1)).strftime('%Y-%m-%d') and now.minute < 30}  # kuotat e nesërme, një herë në orë
    if not jobs: return print('asgjë e re')
    # Burimi i ndan ditët sipas orës amerikane, prandaj ndeshjet pranohen vetëm sipas datës sonë
    with ThreadPoolExecutor(6) as ex:
        need = sorted({l for l, _ in jobs}); tabs = dict(zip(need, ex.map(lambda l: table(LEAGUES[l][0]), need)))
        js = sorted(jobs); evs = list(ex.map(lambda j: day_events(LEAGUES[j[0]][0], datetime.fromisoformat(j[1])), js))
    if all(e is None for e in evs): sys.exit('burimi nuk u përgjigj')
    for (l, d), E in zip(js, evs):
        for e in E or []:
            ed = e['t'][:10]
            m = next((m for m in M if m.get('g') == e['g']), None)
            if not m:                       # ndeshje e futur më herët me emër tjetër
                c = [(min(sim(m['h'], e['h']), sim(m['a'], e['a'])), i) for i, m in enumerate(M) if m['l'] == l and 'g' not in m and m['t'][:10] == ed]
                if c and max(c)[0] >= .55: m = M[max(c)[1]]
                if m:
                    for r in D['results']:
                        for z in 'ha':
                            if r['l'] == l: r[z] = {m['h']: e['h'], m['a']: e['a']}.get(r[z], r[z])
                    m.update(g=e['g'], h=e['h'], a=e['a'], keep=1); m.pop('i', None)
            if not m and e['done'] and ed <= today:   # rezultat pa prognozë
                if not any(r['l'] == l and r['t'][:10] == ed and r['h'] == e['h'] for r in D['results']):
                    D['results'].append(dict(l=l, t=e['t'], h=e['h'], a=e['a'], s=e['s']))
                continue
            if not m:
                if ed in locked or ed < today or not full or e['dead'] or datetime.fromisoformat(e['t']) <= now: continue
                p = predict(tabs.get(l) or [], e['hi'], e['ai'])
                if not p: continue
                m = dict(l=l, g=e['g'], t=e['t'], h=e['h'], a=e['a'], **p); M.append(m)
            elif full and ed not in locked and 'keep' not in m and 's' not in m:
                m['t'] = e['t']; m.update(predict(tabs.get(l) or [], e['hi'], e['ai']) or {})
            if datetime.fromisoformat(e['t']) > now: m.update(e['q'])
            if e['dead']: m['x'] = 1
            elif e['done'] and 's' not in m:
                m['s'] = e['s']; m.pop('x', None); D['results'].append(dict(l=l, t=e['t'], h=e['h'], a=e['a'], s=e['s']))
    L = {x['id']: x for x in D['leagues']}
    for l, rows in tabs.items():
        if rows: L[l] = dict(id=l, name=LEAGUES[l][1], land='', table=[[r['n'], r['gp'], r['w'], r['d'], r['l'], r['p']] for r in rows])
    if full: locked.add(today); D['day'] = today
    old = (now - timedelta(45)).strftime('%Y-%m-%d')
    D['matches'] = sorted((m for m in M if m['t'] >= old), key=lambda m: (m['t'], m['h']))
    D['results'] = sorted((r for r in D['results'] if r['t'] >= old), key=lambda r: r['t'])
    D['locked'] = sorted(x for x in locked if x >= old)
    used = {m['l'] for m in D['matches'] + D['results']}; D['leagues'] = [L[l] for l in [*LEAGUES, *(x for x in L if x not in LEAGUES)] if l in L and l in used]
    if json.dumps(D, sort_keys=True) == before: return print('pa ndryshime')
    D['at'] = now.isoformat(timespec='minutes')
    json.dump(D, open('data.json', 'w'), ensure_ascii=False, indent=0); print('u përditësua', len(D['matches']), 'ndeshje')

if __name__ == '__main__': main()
