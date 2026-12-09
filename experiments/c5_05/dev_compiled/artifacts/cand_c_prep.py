import json
import sys
import re
from datetime import datetime

data = json.load(sys.stdin)
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
raw_artifacts = data["included_inputs"]["raw_artifacts"]

# Parse artifact blocks: [DOC ...], [MEETING ...], [SLACK ...], [PR ...]
block_pattern = r'\[([A-Z]+)\s+([^\]]+)\](.*?)(?=\[|$)'
blocks = re.findall(block_pattern, raw_artifacts, re.DOTALL)

candidates = []
for block_type, header, content in blocks:
    header_dict = {}
    for kv in re.findall(r'(\w+)=(["\']?)([^"\']*)\2', header):
        key, _, val = kv
        header_dict[key] = val
    
    # Product grounding: check if artifact mentions target product (case-insensitive)
    combined_text = (header + content).lower()
    product_lower = product.lower()
    if product_lower not in combined_text:
        continue
    
    # Filter by task_type
    doc_type = header_dict.get('type', header_dict.get('doc_type', '')).lower()
    if task_type == 'doc_reviewers' and 'market research report' not in doc_type:
        continue
    if task_type in ['competitor_insights', 'competitor_demo_urls'] and 'competitor' not in doc_type:
        continue
    
    # Extract date for sorting
    date_str = header_dict.get('date', '')
    try:
        date_obj = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
    except:
        date_obj = datetime.min
    
    candidates.append({
        'type': block_type,
        'header': header_dict,
        'content': content.strip()[:500],
        'date': date_obj,
        'full_header': header
    })

# Sort by date (latest first)
candidates.sort(key=lambda x: x['date'], reverse=True)

# Build compact context
context_parts = [f"Product: {product}", f"Task: {task_type}", f"Question: {question}"]

if candidates:
    latest = candidates[0]
    context_parts.append(f"\nLatest {latest['type']} (date={latest['header'].get('date', 'N/A')}):")
    context_parts.append(f"  ID: {latest['header'].get('id', 'N/A')}")
    context_parts.append(f"  Author: {latest['header'].get('author', 'N/A')}")
    context_parts.append(f"  Reviewers: {latest['header'].get('reviewers', 'N/A')}")
    context_parts.append(f"  Participants: {latest['header'].get('participants', 'N/A')}")
    context_parts.append(f"  Content: {latest['content']}")
    
    # Add next 2 candidates for context
    for cand in candidates[1:3]:
        context_parts.append(f"\n{cand['type']} (date={cand['header'].get('date', 'N/A')}): {cand['header'].get('id', 'N/A')}")

compact_context = "\n".join(context_parts)[:4500]
print(json.dumps({"compact_context": compact_context}))