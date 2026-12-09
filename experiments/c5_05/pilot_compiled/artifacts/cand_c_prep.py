import json
import sys
import re

data = json.load(sys.stdin)
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
raw_artifacts = data["included_inputs"]["raw_artifacts"]

# Product name normalization & alias matching
product_lower = product.lower()
aliases = {
    "actiongenie": ["actiongenie", "action genie"],
    "smartactionsforslack": ["smartactionsforslack", "smart actions", "sas"],
    "onforceX": ["onforcex", "onforce x"],
}
product_patterns = aliases.get(product_lower, [product_lower])

# Parse artifact blocks by header
blocks = re.split(r'\n(?=\[(?:DOC|MEETING|SLACK|PR)\s)', raw_artifacts)
relevant = []

for block in blocks:
    # Extract header metadata
    header_match = re.match(r'\[(\w+)[^\]]*\]', block)
    if not header_match:
        continue
    artifact_type = header_match.group(1)
    
    # Product filter: reject if artifact mentions other products
    block_lower = block.lower()
    if not any(p in block_lower for p in product_patterns):
        continue
    
    # Task-specific extraction
    if task_type == "doc_reviewers":
        # Extract author from [DOC author=...]
        author_match = re.search(r'author=(eid_\w+)', block)
        # Extract participants/reviewers from [MEETING ...] or review comments
        reviewer_matches = re.findall(r'eid_\w+', block)
        # Prefer explicit "reviewer" or "feedback" mentions
        if "review" in block_lower or "feedback" in block_lower or "suggestion" in block_lower:
            relevant.append({
                "type": artifact_type,
                "author": author_match.group(1) if author_match else None,
                "reviewers": list(set(reviewer_matches)),
                "excerpt": block[:500]
            })
    elif task_type == "competitor_insights":
        if "competitor" in block_lower or "insight" in block_lower:
            relevant.append({"type": artifact_type, "excerpt": block[:500]})
    elif task_type == "competitor_demo_urls":
        urls = re.findall(r'https?://[^\s\)]+', block)
        if urls:
            relevant.append({"type": artifact_type, "urls": urls, "excerpt": block[:300]})

# Compact context: top 4500 chars of relevant excerpts
compact = "\n---\n".join([r.get("excerpt", json.dumps(r)) for r in relevant[:8]])[:4500]

print(json.dumps({"compact_context": compact}))