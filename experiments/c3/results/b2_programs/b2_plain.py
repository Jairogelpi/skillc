#!/usr/bin/env python3
import argparse, json, os, re
from datetime import datetime

EID_RE = re.compile(r'^eid_[0-9a-fA-F]{8}$')
URL_RE = re.compile(r'https?://[^\s<>\)\]\}"\'|]+')
THANKS_RE = re.compile(r'^\W*(thanks|thank you|thx|ty|great|awesome|nice|cool|good job|got it|will do|sounds good|perfect|appreciate)\b', re.I)
COMP_KW = re.compile(r'competit|rival|versus|\bvs\.?\b|alternative|market leader|strength|weakness', re.I)
SW_KW = re.compile(r'strength|weakness|strong|weak|advantage|disadvantage|lacks?|better|worse|outperform|pricing|feature|limitation|drawback', re.I)
DOC_TYPES = ["Market Research Report", "Product Vision Document", "Product Requirements Document",
             "Technical Specifications Document", "System Design Document"]


def load_json(p, default=None):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def parse_date(s):
    if not isinstance(s, str):
        return None
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10], fmt)
        except Exception:
            pass
    try:
        return datetime.fromisoformat(s.replace('Z', '+00:00')).replace(tzinfo=None)
    except Exception:
        return None


class Emp:
    def __init__(self, d):
        self.d = d if isinstance(d, dict) else {}
        self.name2eids = {}
        for eid, v in self.d.items():
            n = v.get('name') if isinstance(v, dict) else None
            if n:
                self.name2eids.setdefault(n.strip().lower(), []).append(eid)

    def resolve(self, x, cands=None):
        if x is None:
            return None
        if isinstance(x, dict):
            for k in ('eid', 'id', 'userId', 'employee_id', 'name'):
                if k in x:
                    return self.resolve(x[k], cands)
            return None
        x = str(x).strip()
        if not x:
            return None
        if EID_RE.match(x):
            return x
        m = re.search(r'eid_[0-9a-fA-F]{8}', x)
        if m:
            return m.group(0)
        key = re.sub(r'\s*\(.*?\)\s*', '', x).strip().lower()
        l = self.name2eids.get(key) or self.name2eids.get(x.lower())
        if not l:
            return None
        if cands:
            for e in sorted(l):
                if e in cands:
                    return e
        return sorted(l)[0]


def find_product(data_dir, product):
    pd = os.path.join(data_dir, 'products')
    if not os.path.isdir(pd):
        return {}
    files = os.listdir(pd)
    target = product.strip().lower()
    for f in files:
        if f.lower() == target + '.json' or os.path.splitext(f)[0].lower() == target:
            return load_json(os.path.join(pd, f), {}) or {}
    for f in files:
        b = os.path.splitext(f)[0].lower()
        if target in b or b in target:
            return load_json(os.path.join(pd, f), {}) or {}
    return {}


def words(t):
    return len(re.findall(r'\w+', t or ''))


def substantive(t, minw=12):
    t = (t or '').strip()
    n = words(t)
    if n < 4:
        return False
    if THANKS_RE.match(t) and n < 15:
        return False
    if n >= minw:
        return True
    return n >= 8 and bool(SW_KW.search(t))


def speaker_lines(text):
    """Yield (speaker, line) from transcript-like content."""
    out = []
    if isinstance(text, list):
        for it in text:
            if isinstance(it, dict):
                sp = it.get('speaker') or it.get('user') or it.get('name') or it.get('userId')
                tx = it.get('text') or it.get('content') or it.get('message') or ''
                out.append((sp, tx))
            elif isinstance(it, str):
                out.extend(speaker_lines(it))
        return out
    if not isinstance(text, str):
        return out
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        m = re.match(r'^\[?(?:\d{1,2}:\d{2}(?::\d{2})?\]?\s*)?\**([^:\n\]\*]{2,60})\**\s*:\s*(.+)$', line)
        if m:
            out.append((m.group(1).strip(), m.group(2).strip()))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + ' ' + line)
    return out


def participants_eids(emp, parts):
    res = set()
    if isinstance(parts, dict):
        parts = list(parts.values()) + list(parts.keys())
    for p in parts or []:
        e = emp.resolve(p)
        if e:
            res.add(e)
    return res


def speakers_substantive(emp, text, cands):
    res = set()
    for sp, tx in speaker_lines(text):
        if substantive(tx):
            e = emp.resolve(sp, cands)
            if e:
                res.add(e)
    return res


def msg_parts(m):
    """Return (userId, text) from a slack message or reply dict."""
    if not isinstance(m, dict):
        return None, ''
    d = m
    if 'Message' in d and isinstance(d['Message'], dict):
        d = d['Message']
    u = d.get('User')
    if isinstance(u, dict):
        return u.get('userId'), u.get('text') or ''
    return d.get('userId') or d.get('user'), d.get('text') or ''


def slack_threads(prod):
    """Yield (channel_name, [(uid,text),...]) per slack entry."""
    for s in prod.get('slack', []) or []:
        ch = ''
        if isinstance(s.get('Channel'), dict):
            ch = s['Channel'].get('name', '') or ''
        msgs = [msg_parts(s)]
        for r in s.get('ThreadReplies', []) or []:
            msgs.append(msg_parts(r))
        yield ch, msgs


def doc_reviewers(prod, emp, question):
    dt = None
    for t in DOC_TYPES:
        if t.lower() in question.lower():
            dt = t
            break
    if dt is None:
        m = re.search(r'latest (.+?) for the', question)
        dt = m.group(1).strip() if m else ''
    docs = [d for d in prod.get('documents', []) or []
            if isinstance(d, dict) and (d.get('type', '') or '').lower() == dt.lower()]
    if not docs:
        return []
    def key(d):
        pd_ = parse_date(d.get('date'))
        return (pd_ or datetime.min, str(d.get('date', '')))
    docs.sort(key=key)
    latest = docs[-1]
    result = set()
    a = emp.resolve(latest.get('author'))
    if a:
        result.add(a)
    did = str(latest.get('id', ''))
    ldate = parse_date(latest.get('date'))

    def mentions(x):
        return bool(did) and did in x

    trs = [t for t in prod.get('meeting_transcripts', []) or [] if isinstance(t, dict)]
    matched = [t for t in trs if mentions(str(t.get('id', ''))) or mentions(json.dumps(t.get('transcript', ''), ensure_ascii=False))]
    if not matched:
        same = [t for t in trs if (t.get('document_type', '') or '').lower() == dt.lower()]
        if len(docs) > 1:
            sel = []
            for t in same:
                td = parse_date(t.get('date'))
                if td is None:
                    sel.append(t)
                    continue
                best = min(docs, key=lambda d: abs(((parse_date(d.get('date')) or td) - td).days))
                if best is latest:
                    sel.append(t)
            same = sel
        matched = same
    chosen_ids = set()
    for t in matched:
        cands = participants_eids(emp, t.get('participants'))
        result |= speakers_substantive(emp, t.get('transcript'), cands)
        chosen_ids.add(str(t.get('id', '')))
    for c in prod.get('meeting_chats', []) or []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get('id', ''))
        txt = c.get('text', '')
        if mentions(cid) or mentions(json.dumps(txt, ensure_ascii=False)) or any(i and (i in cid or cid in i) for i in chosen_ids if cid):
            result |= speakers_substantive(emp, txt, None)
    for ch, msgs in slack_threads(prod):
        if any(mentions(t or '') for _, t in msgs):
            for u, t in msgs:
                if substantive(t, 10):
                    e = emp.resolve(u)
                    if e:
                        result.add(e)
    return sorted(result)


def competitor_insights(prod, emp):
    res = set()
    for ch, msgs in slack_threads(prod):
        if not (re.search(r'competit', ch, re.I) or any(COMP_KW.search(t or '') for _, t in msgs)):
            continue
        for u, t in msgs:
            if substantive(t, 12):
                e = emp.resolve(u)
                if e:
                    res.add(e)
    return sorted(res)


def clean_url(u):
    return u.rstrip('.,;:!?\'"*)>]')


def is_internal(u):
    return 'sf-internal.slack.com' in u.lower()


def demo_urls(prod):
    res = []
    seen = set()

    def add(u):
        u = clean_url(u)
        if u and not is_internal(u) and u not in seen:
            seen.add(u)
            res.append(u)
    for ch, msgs in slack_threads(prod):
        thread_comp = bool(re.search(r'competit', ch, re.I)) or any(COMP_KW.search(t or '') for _, t in msgs)
        for u, t in msgs:
            for url in URL_RE.findall(t or ''):
                if is_internal(url):
                    continue
                if thread_comp or re.search(r'demo', (t or '') + url, re.I):
                    add(url)
    for it in prod.get('urls', []) or []:
        if not isinstance(it, dict):
            continue
        link = it.get('link') or ''
        desc = it.get('description') or ''
        if link and (COMP_KW.search(desc + ' ' + link) or re.search(r'demo', desc + ' ' + link, re.I)):
            add(link)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', required=True)
    ap.add_argument('--questions', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    emp = Emp(load_json(os.path.join(a.data_dir, 'metadata', 'employee.json'), {}))
    qs = load_json(a.questions, [])
    out = {}
    cache = {}
    for q in qs:
        qid = q.get('query_id')
        p = q.get('product', '')
        if p not in cache:
            cache[p] = find_product(a.data_dir, p)
        prod = cache[p]
        tt = q.get('task_type', '')
        try:
            if tt == 'doc_reviewers':
                r = doc_reviewers(prod, emp, q.get('question', ''))
            elif tt == 'competitor_insights':
                r = competitor_insights(prod, emp)
            elif tt == 'competitor_demo_urls':
                r = demo_urls(prod)
            else:
                r = []
        except Exception:
            r = []
        out[qid] = r
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2, ensure_ascii=False)


if __name__ == '__main__':
    main()
