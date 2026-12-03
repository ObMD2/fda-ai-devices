"""Weekly update for the FDA AI-Enabled Devices tracker (tools.obmd.com/fda-ai-devices).

Sources, all public:
  1. FDA AI-Enabled Medical Device List (CSV linked from the FDA list page)
  2. openFDA bulk downloads: 510(k) (includes De Novo), PMA, recall, enforcement, classification
  3. openFDA device adverse event (MAUDE) API, counts per product code

Writes data/devices.json, data/meta.json, data/changes.json, data/state.json.
Run: python scripts/update.py [--cache DIR]
"""
import argparse, csv, datetime as dt, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from fdadocs import database_url, summary_pdf_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
UA = 'tools.obmd.com FDA AI device tracker (amos@obmd.com)'
LIST_PAGE = 'https://www.fda.gov/medical-devices/artificial-intelligence-enabled-medical-devices/list-artificial-intelligence-enabled-medical-devices'
LIST_CSV = 'https://www.fda.gov/media/178541/download?attachment'
OPENFDA_KEY = os.environ.get('OPENFDA_API_KEY', '')

# Device names that state AI use. "AI" is matched case-sensitively so "Air" and "Aid" do not count.
KW_CASE = re.compile(r'(?<![A-Za-z])(AI|A\.I\.)(?![A-Za-z])')
KW_NOCASE = re.compile(r'artificial intelligence|deep[- ]learning|machine[- ]learning|neural network', re.I)


def log(*a):
    print(*a, flush=True)


def get(url, binary=False, tries=3, timeout=300):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                return b if binary else b.decode('utf-8', 'replace')
        except Exception as e:
            if i == tries - 1:
                raise
            log('retry', url, e)
            time.sleep(10 * (i + 1))


def bulk(name, cache, keep):
    """Stream an openFDA bulk device dataset, keeping only the fields in `keep` (memory-safe)."""
    import ijson, tempfile, shutil
    idx = json.loads(get('https://api.fda.gov/download.json'))['results']['device'][name]
    out = []
    for p in idx['partitions']:
        fn = os.path.join(cache or tempfile.gettempdir(), os.path.basename(p['file']))
        if not os.path.exists(fn):
            req = urllib.request.Request(p['file'], headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=600) as r, open(fn + '.part', 'wb') as f:
                shutil.copyfileobj(r, f)
            os.replace(fn + '.part', fn)
        with zipfile.ZipFile(fn) as z, z.open(z.namelist()[0]) as f:
            for rec in ijson.items(f, 'results.item'):
                out.append({k: rec.get(k) for k in keep})
        if not cache:
            os.remove(fn)
    return out, idx['export_date']


# openFDA and the FDA AI list name the same review panels differently; use the AI list's names everywhere.
PANEL_NAMES = {
    'obstetrics/gynecology': 'Obstetrics and Gynecology',
    'gastroenterology, urology': 'Gastroenterology-Urology',
    'gastroenterology/urology': 'Gastroenterology-Urology',
    'general, plastic surgery': 'General and Plastic Surgery',
    'general & plastic surgery': 'General and Plastic Surgery',
    'ear, nose, throat': 'Ear Nose & Throat',
    'ear nose and throat': 'Ear Nose & Throat',
    'toxicology': 'Clinical Toxicology',
    'toxcicology': 'Clinical Toxicology',
    'physical medicine': 'Physical Medicine',
}


def panel_name(p):
    p = (p or '').strip()
    return PANEL_NAMES.get(p.lower(), p)


def mdy(s):
    return dt.datetime.strptime(s.strip(), '%m/%d/%Y').date().isoformat()


def pathway(sub):
    return 'De Novo' if sub.startswith('DEN') else 'PMA' if sub.startswith('P') else '510(k)'


def fda_list():
    page = get(LIST_PAGE)
    m = re.search(r'Content current as of:.*?(\d{2}/\d{2}/\d{4})', page, re.S)
    current = mdy(m.group(1)) if m else None
    rows = list(csv.DictReader(io.StringIO(get(LIST_CSV).lstrip('﻿'))))
    if len(rows) < 1000:
        raise SystemExit(f'FDA list looks wrong ({len(rows)} rows); not updating')
    return rows, current


def maude_counts(codes, prev):
    """Adverse event reports per product code, by event type. Falls back to last week's numbers on errors."""
    out = dict(prev)
    for c in sorted(codes):
        q = {'search': f'device.device_report_product_code:"{c}"', 'count': 'event_type.exact'}
        if OPENFDA_KEY:
            q['api_key'] = OPENFDA_KEY
        try:
            r = json.loads(get('https://api.fda.gov/device/event.json?' + urllib.parse.urlencode(q), tries=1, timeout=45))
            out[c] = {x['term']: x['count'] for x in r.get('results', [])}
        except urllib.error.HTTPError as e:
            out[c] = {} if e.code == 404 else out.get(c, {})  # 404 means no reports
            if e.code == 429:
                log('openFDA rate limit reached; keeping previous counts'); break
        except Exception as e:
            log('MAUDE', c, e)
        time.sleep(0.3 if OPENFDA_KEY else 0.6)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', default=os.environ.get('FDA_CACHE'))
    ap.add_argument('--skip-maude', action='store_true')
    args = ap.parse_args()
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)
    today = dt.date.today().isoformat()

    # 1. Official FDA list
    rows, list_current = fda_list()
    log('FDA list rows', len(rows), 'current as of', list_current)
    listed = {}
    for r in rows:
        sub = r['Submission Number'].strip()
        listed[sub] = {
            'id': sub, 'date': mdy(r['Date of Final Decision']), 'name': r['Device'].strip(),
            'company': r['Company'].strip(), 'panel': r['Panel (Lead)'].strip().replace('Toxcicology', 'Toxicology'),
            'code': r['Primary Product Code'].strip(), 'path': pathway(sub), 'status': 'listed',
        }
    latest_listed = max(d['date'] for d in listed.values())

    # 2. openFDA bulk data
    k510, k_export = bulk('510k', args.cache, ['k_number', 'decision_date', 'decision_code', 'device_name',
                                                'applicant', 'product_code', 'advisory_committee_description'])
    pma, _ = bulk('pma', args.cache, ['pma_number', 'supplement_number', 'decision_date', 'decision_code',
                                      'trade_name', 'applicant', 'product_code', 'advisory_committee_description'])
    recalls, recall_export = bulk('recall', args.cache, ['cfres_id', 'product_res_number', 'event_date_initiated',
                                                         'event_date_posted', 'recall_status', 'k_numbers', 'pma_numbers',
                                                         'reason_for_recall', 'root_cause_description', 'recalling_firm'])
    enforcement, _ = bulk('enforcement', args.cache, ['recall_number', 'classification'])
    classif, _ = bulk('classification', args.cache, ['product_code', 'device_name', 'medical_specialty_description'])
    code_name = {c['product_code']: c['device_name'] for c in classif}
    code_panel = {c['product_code']: c.get('medical_specialty_description', '') for c in classif}
    latest_510k = max(r['decision_date'] for r in k510 if r.get('decision_date'))
    log('510(k) records', len(k510), 'latest decision', latest_510k)

    # 3. Candidates: decisions after the newest device on the FDA list
    ai_per_code = Counter(d['code'] for d in listed.values())
    all_per_code = Counter(r['product_code'] for r in k510)
    all_per_code.update(r['product_code'] for r in pma if not r.get('supplement_number'))
    dense = {c for c, n in ai_per_code.items() if n >= 3 and n / max(all_per_code[c], n) >= 0.5}
    cands = {}

    def consider(sub, date, name, company, code, panel):
        if sub in listed or date <= latest_listed:
            return
        why = []
        if code in dense:
            why.append(f'{ai_per_code[code]} of {max(all_per_code[code], ai_per_code[code])} devices ever cleared under product code {code} are on the FDA AI list')
        if KW_CASE.search(name) or KW_NOCASE.search(name):
            why.append('device name states AI or machine learning')
        if why:
            cands[sub] = {'id': sub, 'date': date, 'name': name.strip(), 'company': company.strip(),
                          'panel': panel, 'code': code, 'path': pathway(sub), 'status': 'candidate', 'why': why}

    for r in k510:
        if r.get('decision_code', '').startswith(('SE', 'DEN')) or r['k_number'].startswith('DEN'):
            consider(r['k_number'], r['decision_date'], r.get('device_name', ''), r.get('applicant', ''),
                     r.get('product_code', ''), r.get('advisory_committee_description', ''))
    for r in pma:
        if not r.get('supplement_number') and r.get('decision_code') == 'APPR':
            consider(r['pma_number'], r['decision_date'], r.get('trade_name', ''), r.get('applicant', ''),
                     r.get('product_code', ''), r.get('advisory_committee_description', ''))
    log('candidates', len(cands))

    # 4. Recalls matched by exact submission number
    rclass = {e.get('recall_number'): e.get('classification') for e in enforcement}
    by_sub = defaultdict(list)
    for r in recalls:
        for s in (r.get('k_numbers') or []) + (r.get('pma_numbers') or []):
            by_sub[s].append({
                'rid': r.get('cfres_id'), 'num': r.get('product_res_number'),
                'date': (r.get('event_date_initiated') or r.get('event_date_posted') or '')[:10],
                'status': r.get('recall_status'), 'class': rclass.get(r.get('product_res_number')),
                'reason': (r.get('reason_for_recall') or '').strip()[:600],
                'root': r.get('root_cause_description'), 'firm': r.get('recalling_firm'),
            })

    devices = list(listed.values()) + list(cands.values())
    for d in devices:
        base = d['id'].split('/')[0]
        rc = by_sub.get(d['id'], []) or by_sub.get(base, [])
        seen, uniq = set(), []
        for x in sorted(rc, key=lambda x: x['date'], reverse=True):
            if x['num'] not in seen:
                seen.add(x['num']); uniq.append(x)
        d['recalls'] = uniq
        d['codeName'] = code_name.get(d['code'], '')
        d['fda'] = database_url(d['id'])
        d['pdf'] = summary_pdf_url(d['id'])
        if not d.get('panel') or d['panel'] == 'Unknown':
            d['panel'] = code_panel.get(d['code'], '') or 'Not yet classified by FDA'
        d['panel'] = panel_name(d['panel'])

    # 5. Curated content: women's health tags (approved by Dr. Grünebaum) and reviewed summaries
    def jload(fn, default):
        p = os.path.join(DATA, fn)
        return json.load(open(p)) if os.path.exists(p) else default
    obgyn = jload('obgyn.json', {})
    summaries = jload('summaries.json', {})
    for d in devices:
        if d['id'] in obgyn:
            d['wh'] = obgyn[d['id']]
        if d['id'] in summaries:
            d['summary'] = summaries[d['id']]

    # 6. Week-over-week changes
    state = jload('state.json', {'firstSeen': {}, 'status': {}, 'recalls': []})
    first_run = not state['firstSeen']
    old_status, old_recalls = state['status'], set(state['recalls'])
    change = {'date': today, 'newListed': [], 'promoted': [], 'newCandidates': [], 'newRecalls': []}
    for d in devices:
        fs = state['firstSeen'].setdefault(d['id'], today)
        d['firstSeen'] = fs
        prev = old_status.get(d['id'])
        if first_run:
            continue
        if prev is None:
            change['newListed' if d['status'] == 'listed' else 'newCandidates'].append(d['id'])
        elif prev == 'candidate' and d['status'] == 'listed':
            change['promoted'].append(d['id'])
        for x in d['recalls']:
            if x['num'] not in old_recalls:
                change['newRecalls'].append({'id': d['id'], 'num': x['num']})
    state['status'] = {d['id']: d['status'] for d in devices}
    state['recalls'] = sorted({x['num'] for d in devices for x in d['recalls']})
    changes = jload('changes.json', [])
    if any(change[k] for k in ('newListed', 'promoted', 'newCandidates', 'newRecalls')):
        changes = [c for c in changes if c['date'] != today] + [change]

    # 7. Adverse event counts per product code
    maude = jload('maude.json', {})
    if not args.skip_maude:
        maude = maude_counts({d['code'] for d in devices if d['code']}, maude)

    devices.sort(key=lambda d: (d['date'], d['id']), reverse=True)
    meta = {
        'checked': today,
        'trackingSince': min(state['firstSeen'].values()),
        'fdaListCurrentAsOf': list_current,
        'fdaListLatestDecision': latest_listed,
        'fdaListCount': len(listed),
        'candidateCount': len(cands),
        'openfdaExport': k_export,
        'openfda510kLatestDecision': latest_510k,
        'recallExport': recall_export,
        'denseCodes': sorted(dense),
    }
    os.makedirs(DATA, exist_ok=True)
    for fn, obj in [('devices.json', devices), ('meta.json', meta), ('changes.json', changes),
                    ('state.json', state), ('maude.json', maude)]:
        with open(os.path.join(DATA, fn), 'w') as f:
            json.dump(obj, f, ensure_ascii=False, separators=(',', ':') if fn == 'devices.json' else None,
                      indent=None if fn == 'devices.json' else 1, sort_keys=fn == 'state.json')
    log('done', meta)


if __name__ == '__main__':
    main()
