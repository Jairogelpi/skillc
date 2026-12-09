import json
import sys
import re
from collections import defaultdict

data = json.load(sys.stdin)
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
raw_artifacts = data["included_inputs"]["raw_artifacts"]

# Parse blocks: [DOC ...], [MEETING ...], [SLACK ...], [PR ...]
doc_pattern = r'\[DOC\s+([^\]]+)\](.*?)(?=\[|$)'
meeting_pattern = r'\[MEETING\s+([^\]]+)\](.*?)(?=\[|$)'
slack_pattern = r'\[SLACK\s+([^\]]+)\](.*?)(?=\[|$)'
pr_pattern = r'\[PR\s+([^\]]+)\](.*?)(?=\[|$)'

docs = [(m.group(1), m.group(2)) for m in re.finditer(doc_pattern, raw_artifacts, re.DOTALL)]
meetings = [(m.group(1), m.group(2)) for m in re.finditer(meeting_pattern, raw_artifacts, re.DOTALL)]
slacks = [(m.group(1), m.group(2)) for m in re.finditer(slack_pattern, raw_artifacts, re.DOTALL)]
prs = [(m.group(1), m.group(2)) for m in re.finditer(pr_pattern, raw_artifacts, re.DOTALL)]

# Extract product aliases dynamically from artifact headers
product_lower = product.lower()
aliases = {product_lower}
for header, _ in docs + meetings + slacks + prs:
    if 'type=' in header or 'doc_type=' in header:
        for part in header.split():
            if '=' in part:
                k, v = part.split('=', 1)
                v_lower = v.lower().strip('"\'')
                if product_lower in v_lower or v_lower in product_lower:
                    aliases.add(v_lower)

# BM25-like scoring: keyword match + recency
keywords = {'market research', 'report', 'author', 'reviewer', 'feedback'}
def score_block(header, body, date_str=None):
    score = sum(1 for kw in keywords if kw in (header + body).lower())
    if date_str:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
            score += (dt.timestamp() / 1e9)
        except:
            pass
    return score

# Filter docs: type=Market Research Report, product-grounded
candidates = []
for header, body in docs:
    if 'type=Market Research Report' in header or 'Market Research Report' in body:
        grounding = 0
        if any(alias in header.lower() or alias in body.lower() for alias in aliases):
            grounding += 1
        if 'date=' in header:
            date_val = re.search(r'date=([^\s\]]+)', header).group(1)
            grounding += 1
        if grounding >= 1:
            author = re.search(r'author=([^\s\]]+)', header)
            author_id = author.group(1) if author else None
            candidates.append({
                'type': 'doc',
                'header': header,
                'body': body,
                'author': author_id,
                'score': score_block(header, body, date_val if 'date=' in header else None)
            })

# Sort by score (recency + keyword match)
candidates.sort(key=lambda x: x['score'], reverse=True)
best_doc = candidates[0] if candidates else None

context_parts = []
if best_doc:
    context_parts.append(f"[SELECTED DOC]\n{best_doc['header']}\n{best_doc['body'][:1000]}")

# Extract reviewers from meetings discussing this report
for header, body in meetings:
    if any(alias in header.lower() or alias in body.lower() for alias in aliases):
        if 'Market Research' in body or 'report' in body.lower():
            participants = re.search(r"participants=\[(.*?)\]", header)
            if participants:
                context_parts.append(f"[MEETING]\n{header}\n{body[:800]}")

# Extract from slack threads
for header, body in slacks:
    if 'Market Research' in body or 'report' in body.lower():
        if any(alias in header.lower() or alias in body.lower() for alias in aliases):
            context_parts.append(f"[SLACK]\n{header}\n{body[:600]}")

compact_context = "\n---\n".join(context_parts)[:4500]

output = {
    "compact_context": compact_context,
    "product": product,
    "task_type": task_type,
    "question": question
}
print(json.dumps(output))