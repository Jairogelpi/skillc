import json
import sys

# Read input
input_data = json.load(sys.stdin)
product_name = input_data["included_inputs"]["product"]
task_type = input_data["included_inputs"]["task_type"]
question = input_data["included_inputs"]["question"]

# Read product and employee data
with open("/data/product.json") as f:
    product_data = json.load(f)
with open("/data/employee.json") as f:
    employee_data = json.load(f)

# Extract document type from question (case-insensitive)
doc_type_keywords = ["product vision document", "market research report", "technical specification", "design document"]
target_doc_type = None
question_lower = question.lower()
for keyword in doc_type_keywords:
    if keyword in question_lower:
        target_doc_type = keyword
        break

# Find all documents matching the type
candidates = []
if "documents" in product_data:
    for doc in product_data["documents"]:
        doc_type = doc.get("type", "").lower()
        if target_doc_type and target_doc_type in doc_type:
            candidates.append(doc)

# Select latest by date
if candidates:
    candidates.sort(key=lambda x: x.get("date", ""), reverse=True)
    latest_doc = candidates[0]
else:
    latest_doc = None

# Extract author
author_ids = set()
if latest_doc:
    author = latest_doc.get("author")
    if author and author.startswith("eid_"):
        author_ids.add(author)

# Extract key reviewers from explicit fields
reviewer_ids = set()
if latest_doc:
    for field in ["reviewers", "key_reviewers", "approvers", "requested_reviewers"]:
        if field in latest_doc:
            reviewers = latest_doc[field]
            if isinstance(reviewers, list):
                for r in reviewers:
                    if isinstance(r, str) and r.startswith("eid_"):
                        reviewer_ids.add(r)
            elif isinstance(reviewers, str) and reviewers.startswith("eid_"):
                reviewer_ids.add(reviewers)

# Search meeting transcripts for substantive feedback
if latest_doc:
    doc_id = latest_doc.get("id", "")
    if "meeting_transcripts" in product_data:
        for meeting in product_data["meeting_transcripts"]:
            if meeting.get("document_type", "").lower() == target_doc_type.lower() if target_doc_type else False:
                transcript = meeting.get("transcript", "").lower()
                if doc_id.lower() in transcript or "feedback" in transcript:
                    participants = meeting.get("participants", [])
                    for p in participants:
                        if isinstance(p, str) and p.startswith("eid_"):
                            if p not in author_ids:
                                reviewer_ids.add(p)

# Combine and sort
all_ids = sorted(list(author_ids | reviewer_ids))

# Output
print(json.dumps({"answers": all_ids}))