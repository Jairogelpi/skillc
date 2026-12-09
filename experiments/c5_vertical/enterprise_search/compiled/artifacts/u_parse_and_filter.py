import json
import sys
import re
from collections import defaultdict

def parse_artifacts(raw_text):
    """Parse [DOC ...], [SLACK ...], [MEETING ...], [PR ...] blocks."""
    blocks = []
    pattern = r'\[(DOC|SLACK|MEETING|PR)\s+([^\]]+)\]'
    for match in re.finditer(pattern, raw_text):
        block_type = match.group(1)
        block_content = match.group(2)
        blocks.append({"type": block_type, "content": block_content})
    return blocks

def extract_product_signals(block, target_product):
    """Count grounding signals (A-E from Step 2)."""
    signals = 0
    content_lower = block["content"].lower()
    target_lower = target_product.lower()
    
    # Signal B: explicit product name in content
    if target_lower in content_lower:
        signals += 1
    
    # Signal C: channel/meeting name contains product
    if re.search(rf'(ch|channel|meeting).*{re.escape(target_lower)}', content_lower):
        signals += 1
    
    # Signal D: product-specific identifier in path/id
    if re.search(rf'products[/\\]{re.escape(target_product)}', block["content"]):
        signals += 1
    
    return signals

def is_market_research_report(block):
    """Check if block is a Market Research Report."""
    content_lower = block["content"].lower()
    return "market research report" in content_lower or "market research" in content_lower

def filter_artifacts(blocks, target_product, task_type):
    """Filter blocks by product grounding (2+ signals) and task relevance."""
    filtered = []
    for block in blocks:
        if task_type == "doc_reviewers" and is_market_research_report(block):
            signals = extract_product_signals(block, target_product)
            if signals >= 2:
                filtered.append(block)
    return filtered

def project_context(blocks):
    """Compact projection: extract key fields (id, author, date, reviewers, participants)."""
    projected = []
    for block in blocks:
        proj = {"type": block["type"], "content": block["content"]}
        # Extract common fields
        for field in ["id", "author", "date", "reviewers", "participants", "user", "eid"]:
            match = re.search(rf'{field}=([^\s\]]+)', block["content"])
            if match:
                proj[field] = match.group(1)
        projected.append(proj)
    return projected

# Main
input_data = json.loads(sys.stdin.read())
raw_artifacts = input_data["included_inputs"].get("raw_artifacts", "")
target_product = input_data["included_inputs"].get("product", "")
task_type = input_data["included_inputs"].get("task_type", "")

blocks = parse_artifacts(raw_artifacts)
filtered_blocks = filter_artifacts(blocks, target_product, task_type)
projected = project_context(filtered_blocks)

output = {
    "projected_context": projected,
    "target_product": target_product,
    "task_type": task_type,
    "block_count": len(projected)
}

print(json.dumps(output))