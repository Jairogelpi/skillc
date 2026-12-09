import json
import sys

data = json.loads(sys.stdin.read())
product = data["included_inputs"]["product"]
task_type = data["included_inputs"]["task_type"]
question = data["included_inputs"]["question"]
product_json_path = data["included_inputs"]["product_json_path"]
employee_json_path = data["included_inputs"]["employee_json_path"]

with open(product_json_path) as f:
    product_data = json.load(f)
with open(employee_json_path) as f:
    employee_data = json.load(f)

docs = product_data.get("documents", [])
doc_type_key = "type" if "type" in (docs[0] if docs else {}) else "document_type"
target_type = "Product Vision Document" if "Vision" in question else "Market Research Report"
candidates = [d for d in docs if d.get(doc_type_key, "").lower() == target_type.lower()]
if not candidates:
    candidates = docs

latest_doc = max(candidates, key=lambda d: d.get("date", ""), default=None)
if not latest_doc:
    print(json.dumps({"answers": []}))
    sys.exit(0)

author_id = latest_doc.get("author")
reviewer_ids = []

if "reviewers" in latest_doc:
    reviewer_ids = latest_doc.get("reviewers", [])
elif "key_reviewers" in latest_doc:
    reviewer_ids = latest_doc.get("key_reviewers", [])
else:
    meetings = product_data.get("meeting_transcripts", [])
    for mtg in meetings:
        if mtg.get("document_type", "").lower() == target_type.lower():
            participants = mtg.get("participants", [])
            transcript = mtg.get("transcript", "")
            if transcript and participants:
                for pid in participants:
                    if pid != author_id and pid in transcript:
                        reviewer_ids.append(pid)
                        break

all_ids = []
if author_id:
    all_ids.append(author_id)
for rid in reviewer_ids:
    if rid not in all_ids:
        all_ids.append(rid)

all_ids = sorted(set(all_ids))
output = {
    "target_product": product,
    "report_doc_id": latest_doc.get("id", ""),
    "author_employee_ids": [author_id] if author_id else [],
    "key_reviewer_employee_ids": reviewer_ids,
    "all_employee_ids_union": all_ids,
    "evidence": {
        "doc_id": latest_doc.get("id"),
        "doc_date": latest_doc.get("date"),
        "doc_type": latest_doc.get(doc_type_key)
    }
}
print(json.dumps(output))