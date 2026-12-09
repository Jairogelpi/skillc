import json
import sys
from pathlib import Path

def load_json(path):
    with open(path) as f:
        return json.load(f)

def resolve_employee_id(name_or_id, employee_data):
    if isinstance(name_or_id, str) and name_or_id.startswith("eid_"):
        return name_or_id
    for eid, emp in employee_data.items():
        if emp.get("name", "").lower() == str(name_or_id).lower():
            return eid
    return None

def extract_ids(field, employee_data):
    if not field:
        return []
    ids = field if isinstance(field, list) else [field]
    result = []
    for item in ids:
        resolved = resolve_employee_id(item, employee_data)
        if resolved:
            result.append(resolved)
    return result

def find_latest_document(product_data, doc_type, product_name):
    candidates = []
    
    for artifact_type in ["documents", "meeting_transcripts", "meeting_chats", "slack", "urls"]:
        artifacts = product_data.get(artifact_type, [])
        if not isinstance(artifacts, list):
            artifacts = [artifacts]
        
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                continue
            
            title = artifact.get("title", "").lower()
            doc_type_field = artifact.get("document_type", "").lower()
            content = artifact.get("content", "").lower()
            
            if doc_type.lower() in title or doc_type.lower() in doc_type_field or doc_type.lower() in content:
                if product_name.lower() in title or product_name.lower() in content or product_name.lower() in artifact.get("channel", "").lower():
                    candidates.append(artifact)
    
    if not candidates:
        return None
    
    candidates.sort(key=lambda x: x.get("date", ""), reverse=True)
    return candidates[0]

def extract_reviewers(doc, employee_data):
    reviewers = []
    
    if "reviewers" in doc:
        reviewers.extend(extract_ids(doc["reviewers"], employee_data))
    if "key_reviewers" in doc:
        reviewers.extend(extract_ids(doc["key_reviewers"], employee_data))
    if "approvers" in doc:
        reviewers.extend(extract_ids(doc["approvers"], employee_data))
    if "requested_reviewers" in doc:
        reviewers.extend(extract_ids(doc["requested_reviewers"], employee_data))
    
    if "feedback" in doc and isinstance(doc["feedback"], list):
        for fb in doc["feedback"]:
            if isinstance(fb, dict) and "author" in fb:
                resolved = resolve_employee_id(fb["author"], employee_data)
                if resolved:
                    reviewers.append(resolved)
    
    return list(dict.fromkeys(reviewers))

def main():
    request = json.loads(sys.stdin.read())
    phase = request.get("phase")
    input_data = request.get("input", {})
    
    product = input_data.get("product", "")
    task_type = input_data.get("task_type", "")
    question = input_data.get("question", "")
    product_json_path = input_data.get("product_json_path", "/data/product.json")
    employee_json_path = input_data.get("employee_json_path", "/data/employee.json")
    
    product_data = load_json(product_json_path)
    employee_data = load_json(employee_json_path)
    
    if phase == "prepare":
        doc_type = "Market Research Report"
        if "document" in question.lower():
            for word in question.split():
                if word.lower() in ["report", "document", "memo", "brief"]:
                    doc_type = word.capitalize()
                    break
        
        latest_doc = find_latest_document(product_data, doc_type, product)
        
        if not latest_doc:
            print(json.dumps({"action": "answer", "answers": []}))
            return
        
        author_ids = extract_ids(latest_doc.get("author") or latest_doc.get("created_by"), employee_data)
        reviewer_ids = extract_reviewers(latest_doc, employee_data)
        
        all_ids = list(dict.fromkeys(author_ids + reviewer_ids))
        
        if all_ids:
            print(json.dumps({"action": "answer", "answers": sorted(all_ids)}))
        else:
            prompt = f"""Given product "{product}" and question "{question}", extract from the latest {doc_type}:
1. Author employee IDs (from author/created_by fields)
2. Key reviewer employee IDs (from reviewers/approvers/feedback fields, NOT just participants)

Return STRICT JSON: {{"answers": ["eid_...", ...]}}"""
            print(json.dumps({
                "action": "call_llm",
                "prompt": prompt[:4500],
                "max_tokens": 260,
                "state": {"doc": latest_doc, "product": product}
            }))
    
    elif phase == "finalize":
        state = request.get("state", {})
        llm_response = request.get("llm_response", "")
        
        try:
            parsed = json.loads(llm_response)
            answers = parsed.get("answers", [])
            print(json.dumps({"action": "answer", "answers": sorted(set(answers))}))
        except:
            print(json.dumps({"action": "answer", "answers": []}))

if __name__ == "__main__":
    main()