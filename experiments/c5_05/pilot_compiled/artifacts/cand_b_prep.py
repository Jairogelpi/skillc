import json
import sys
import re
from collections import defaultdict

data = json.load(sys.stdin)
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
raw_artifacts = data["included_inputs"]["raw_artifacts"]

# TF-IDF-like scoring: boost product name, task keywords, and entity patterns
keywords = {
    "doc_reviewers": ["author", "reviewer", "feedback", "suggestions", "reviewed"],
    "competitor_insights": ["competitor", "insight", "analysis", "market"],
    "competitor_demo_urls": ["demo", "url", "https://", "link"]
}

task_keywords = keywords.get(task_type, [])
query_terms = set(question.lower().split()) | set(task_keywords) | {product.lower()}

blocks = re.split(r'\n(?=\[(?:DOC|MEETING|SLACK|PR)\s)', raw_artifacts)
scored_blocks = []

for block in blocks:
    if not block.strip():
        continue
    
    # Product filter: reject if different product mentioned
    if re.search(r'\[(?:DOC|MEETING|SLACK|PR)[^\]]*\]', block):
        if product.lower() not in block.lower():
            continue
    
    # Score by keyword overlap + entity density
    score = sum(block.lower().count(term) for term in query_terms)
    
    # Boost for explicit author/reviewer markers
    score += 10 * len(re.findall(r'author=eid_\w+|reviewer.*eid_\w+', block, re.I))
    score += 5 * len(re.findall(r'eid_\w+', block))
    
    if score > 0:
        scored_blocks.append((score, block))

scored_blocks.sort(reverse=True, key=lambda x: x[0])
top_k = "\n".join(b for _, b in scored_blocks[:5])[:4500]

print(json.dumps({"compact_context": top_k}))