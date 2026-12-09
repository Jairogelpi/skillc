import json
import sys
import re
from collections import defaultdict

data = json.load(sys.stdin)
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
raw_artifacts = data["included_inputs"]["raw_artifacts"]

answers = []

# Parse all artifact blocks
doc_blocks = re.findall(r'\[DOC[^\]]*\]', raw_artifacts)
meeting_blocks = re.findall(r'\[MEETING[^\]]*\]', raw_artifacts)
slack_blocks = re.findall(r'\[SLACK[^\]]*\]', raw_artifacts)
pr_blocks = re.findall(r'\[PR[^\]]*\]', raw_artifacts)

def extract_field(block, field):
    match = re.search(rf'{field}=(["\']?)([^\s"\'\]]+)\1', block)
    return match.group(2) if match else None

def extract_list_field(block, field):
    match = re.search(rf'{field}=\[(.*?)\]', block)
    if match:
        items = match.group(1).split(',')
        return [item.strip().strip("'\"") for item in items]
    return []

def is_product_grounded(block, product_name):
    block_lower = block.lower()
    product_lower = product_name.lower()
    
    # Check if product name appears in block
    if product_lower in block_lower:
        return True
    
    # Check channel/meeting names for product reference
    ch = extract_field(block, 'ch')
    doc_type = extract_field(block, 'doc_type')
    meeting_id = extract_field(block, 'id')
    
    if ch and product_lower in ch.lower():
        return True
    if meeting_id and product_lower in meeting_id.lower():
        return True
    
    return False

def extract_eids(text):
    return re.findall(r'eid_[a-f0-9]+', text)

# Collect candidate reports
candidates = []
for doc in doc_blocks:
    doc_type = extract_field(doc, 'type')
    if doc_type and 'market research report' in doc_type.lower():
        if is_product_grounded(doc, product):
            candidates.append({
                'type': 'doc',
                'block': doc,
                'id': extract_field(doc, 'id'),
                'date': extract_field(doc, 'date'),
                'author': extract_field(doc, 'author')
            })

for meeting in meeting_blocks:
    doc_type = extract_field(meeting, 'doc_type')
    if doc_type and 'market research report' in doc_type.lower():
        if is_product_grounded(meeting, product):
            candidates.append({
                'type': 'meeting',
                'block': meeting,
                'id': extract_field(meeting, 'id'),
                'date': extract_field(meeting, 'date'),
                'participants': extract_list_field(meeting, 'participants')
            })

if not candidates:
    print(json.dumps({"answers": []}))
    sys.exit(0)

# Select latest report
candidates.sort(key=lambda x: x.get('date', ''), reverse=True)
selected = candidates[0]

# Extract author
author_eids = set()
if selected['type'] == 'doc' and selected.get('author'):
    if selected['author'].startswith('eid_'):
        author_eids.add(selected['author'])
    else:
        author_eids.update(extract_eids(selected['author']))

# Extract reviewers based on task type
reviewer_eids = set()

if task_type == 'doc_reviewers':
    # Look for explicit reviewers in doc
    reviewers_match = re.search(r'reviewers?=\[(.*?)\]', selected['block'])
    if reviewers_match:
        reviewer_list = reviewers_match.group(1).split(',')
        for r in reviewer_list:
            r_clean = r.strip().strip("'\"")
            if r_clean.startswith('eid_'):
                reviewer_eids.add(r_clean)
    
    # For meetings, extract participants who gave feedback
    if selected['type'] == 'meeting':
        participants = selected.get('participants', [])
        reviewer_eids.update([p for p in participants if p.startswith('eid_')])
    
    # Search for feedback in raw artifacts
    feedback_eids = extract_eids(selected['block'])
    reviewer_eids.update([e for e in feedback_eids if e not in author_eids])

elif task_type in ['competitor_insights', 'competitor_demo_urls']:
    # Extract all mentioned eids from the artifact
    all_eids = extract_eids(selected['block'])
    reviewer_eids.update([e for e in all_eids if e not in author_eids])

# Combine and deduplicate
all_eids = sorted(list(author_eids | reviewer_eids))

print(json.dumps({"answers": all_eids}))