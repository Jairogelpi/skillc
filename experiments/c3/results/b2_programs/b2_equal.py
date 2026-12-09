#!/usr/bin/env python3
"""Context-projected, SHA-256-cached, dependency-invalidated, cost-aware QA over an enterprise data dir."""
import argparse, hashlib, json, os, re

EID = re.compile(r'eid_[0-9a-f]{8}')
URL = re.compile(r'https?://[^\s<>)\]"|]+')
THANKS = re.compile(r'^\W*(thanks|thank you|thx|ty|great|nice|awesome|cool|got it|lgtm|\+1)\b', re.I)
COMP = re.compile(r'competitor|rival|alternative|\bvs\.?\b|compared to|market leader', re.I)
INSIGHT = re.compile(r'strength|weakness|advantage|drawback|limitation|lacks?|better|worse|faster|slower|'
                     r'superior|inferior|outperform|pricing|market share|strong|weak|differentiat|feature', re.I)
FB = re.compile(r'suggest|feedback|recommend|should|consider|concern|review|add |change|missing|'
                r'improve|clarify|update|risk|instead|propose|think', re.I)
GENERIC = {'document', 'report', 'market', 'research', 'product', 'vision', 'requirements', 'technical',
           'specifications', 'system', 'design', 'doc', 'draft', 'final'}
UTT = re.compile(r"\s*(?:\[[^\]]*\]\s*)?\**([\w .'-]{2,40}?)\**\s*:\s*(.+)")
MIN_COST = 3000          # projected-context bytes below which caching costs more than recomputing
STATS = {"hit": 0, "miss": 0, "bypass": 0, "invalidated": 0}


def sha(o):
    b = o if isinstance(o, bytes) else json.dumps(o, sort_keys=True, separators=(',', ':'),
                                                  ensure_ascii=False).encode()
    return hashlib.sha256(b).hexdigest()


def load(path):
    """Return (fingerprint, data). Fingerprint records missing/denied states (negative lookups)."""
    if not os.path.isfile(path):
        return ["missing"], None
    if not os.access(path, os.R_OK):
        return ["denied"], None
    with open(path, 'rb') as f:
        b = f.read()
    try:
        return ["ok", sha(b)], json.loads(b)
    except ValueError:
        return ["bad", sha(b)], None


def find_product(data_dir, name):
    d = os.path.join(data_dir, "products")
    exact = os.path.join(d, os.path.basename(name) + ".json")
    if os.path.exists(exact) or not os.path.isdir(d):
        return exact
    for fn in os.listdir(d):
        if fn.lower() == os.path.basename(name).lower() + ".json":
            return os.path.join(d, fn)
    return exact


def utterances(text):
    return [(m.group(1).strip(), m.group(2)) for m in map(UTT.match, (text or "").splitlines()) if m]


def gather(prod):
    """Normalize all sources into groups: {s: source, dt: doc type, m: [(speaker, text)]}."""
    G = []
    for t in prod.get("meeting_transcripts") or []:
        G.append({"s": "transcript", "dt": t.get("document_type", ""), "m": utterances(t.get("transcript", ""))})
    for c in prod.get("meeting_chats") or []:
        G.append({"s": "chat", "dt": "", "m": utterances(c.get("text", ""))})
    for m in prod.get("slack") or []:
        main = (m.get("Message") or {}).get("User") or {}
        msgs = [(main.get("userId"), main.get("text", ""))]
        for r in m.get("ThreadReplies") or []:
            u = r.get("User") or (r.get("Message") or {}).get("User") or r
            msgs.append((u.get("userId"), u.get("text", "")))
        G.append({"s": "slack", "dt": "", "m": msgs, "ch": (m.get("Channel") or {}).get("name", "")})
    for u in prod.get("urls") or []:
        G.append({"s": "urls", "dt": "", "m": [("", f"{u.get('description', '')} {u.get('link', '')}")]})
    return G


def project(task, q, prod, names):
    """Structural context projection: keep only the task-relevant groups/fields, with speakers resolved to IDs."""
    known = set(EID.findall(json.dumps(prod)))

    def rid(u):
        if not u:
            return []
        u = u.strip()
        if EID.fullmatch(u):
            return [u]
        c = names.get(u.lower(), [])
        return sorted(x for x in c if x in known) or c[:1]

    G, items, extra = gather(prod), [], {}
    if task == "doc_reviewers":
        mt = re.search(r"latest (.+?) for the", q["question"])
        dtype = (mt.group(1) if mt else "").strip().lower()
        docs = [d for d in prod.get("documents") or [] if str(d.get("type", "")).lower() == dtype]
        if not docs:
            return {"task": task, "author": [], "items": []}
        d = max(docs, key=lambda x: str(x.get("date", "")))
        did = str(d.get("id", ""))
        keys = {did.lower()} | {t for t in re.split(r'[^a-z0-9]+', did.lower())
                                if len(t) > 3 and not t.isdigit() and t not in GENERIC}
        extra = {"doc": did, "author": rid(d.get("author"))}
        for g in G:
            blob = " ".join(t for _, t in g["m"]).lower() + " " + g.get("ch", "").lower()
            if any(k in blob for k in keys) or (g["s"] == "transcript" and g["dt"].lower() == dtype):
                items += [{"s": g["s"], "u": rid(u), "t": t} for u, t in g["m"] if rid(u)]
    elif task == "competitor_insights":
        for g in G:
            if g["s"] == "urls":
                continue
            blob = " ".join(t for _, t in g["m"]) + " " + g.get("ch", "")
            if COMP.search(blob):
                items += [{"s": g["s"], "u": rid(u), "t": t} for u, t in g["m"] if rid(u)]
    elif task == "competitor_demo_urls":
        for g in G:
            blob = " ".join(t for _, t in g["m"]) + " " + g.get("ch", "")
            if URL.search(blob) and re.search(r'demo|' + COMP.pattern, blob, re.I):
                items += [{"s": g["s"], "u": [], "t": t} for _, t in g["m"] if URL.search(t)]
    return {"task": task, "items": items, **extra}


def substantive(t):
    return len((t or "").split()) >= 10 and not THANKS.match(t)


def solve(proj):
    task, out = proj["task"], set()
    if task == "doc_reviewers":
        out |= set(proj.get("author", []))
        for it in proj["items"]:
            if substantive(it["t"]) and FB.search(it["t"]):
                out |= set(it["u"])
    elif task == "competitor_insights":
        for it in proj["items"]:
            if substantive(it["t"]) and INSIGHT.search(it["t"]):
                out |= set(it["u"])
    elif task == "competitor_demo_urls":
        for it in proj["items"]:
            for u in URL.findall(it["t"]):
                u = u.rstrip('.,;:!?\'"')
                host = re.sub(r'^https?://', '', u).split('/')[0].lower()
                if host != "sf-internal.slack.com":
                    out.add(u)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--questions", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    with open(a.questions, encoding="utf-8") as f:
        questions = json.load(f)
    cache_path = a.out + ".cache.json"
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}

    emp_path = os.path.join(a.data_dir, "metadata", "employee.json")
    emp_fp, emp = load(emp_path)
    names = {}
    for eid, v in (emp or {}).items():
        if isinstance(v, dict):
            names.setdefault(str(v.get("name", "")).strip().lower(), []).append(eid)
    # permission scope: who is running, which root, and readability state of the employee map
    scope = {"root": os.path.realpath(a.data_dir), "uid": getattr(os, "getuid", lambda: 0)(), "emp": emp_fp[0]}

    products, answers = {}, {}
    for q in questions:
        task, name = q.get("task_type", ""), q.get("product", "")
        if task not in ("doc_reviewers", "competitor_insights", "competitor_demo_urls"):
            answers[q["query_id"]] = []
            continue
        ppath = find_product(a.data_dir, name)
        if ppath not in products:
            products[ppath] = load(ppath)
        pfp, prod = products[ppath]
        if not isinstance(prod, dict):  # negative lookup (missing / denied / corrupt product)
            proj = {"task": task, "missing": pfp[0], "items": []}
        else:
            proj = project(task, q, prod, names)
        deps = {"product": [ppath, pfp], "employee": [emp_path, emp_fp]}
        key = sha({"task": task, "product": name, "q": " ".join(q["question"].split()).lower(),
                   "scope": scope, "ctx": proj})
        cost = len(json.dumps(proj))
        if "missing" not in proj and cost < MIN_COST:  # cost-aware bypass: recompute is cheaper than caching
            STATS["bypass"] += 1
            ans = solve(proj)
        else:
            ent = cache.get(key)
            if ent and ent.get("deps") == deps:
                STATS["hit"] += 1
                ans = ent["ans"]
            else:
                if ent:  # dependency changed (file edited / appeared / permissions changed)
                    STATS["invalidated"] += 1
                    del cache[key]
                STATS["miss"] += 1
                ans = solve(proj)
                cache[key] = {"deps": deps, "ans": ans}  # empty answers cached too (negative results)
        answers[q["query_id"]] = ans

    # drop entries whose recorded dependencies no longer match the current state
    live = {"employee": [emp_path, emp_fp]}
    for k in [k for k, e in cache.items()
              if e["deps"]["employee"] != live["employee"]
              or products.get(e["deps"]["product"][0], (e["deps"]["product"][1],))[0] != e["deps"]["product"][1]]:
        del cache[k]
        STATS["invalidated"] += 1

    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(answers, f, indent=2, ensure_ascii=False)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f)
    print("cache stats:", STATS)


if __name__ == "__main__":
    main()
