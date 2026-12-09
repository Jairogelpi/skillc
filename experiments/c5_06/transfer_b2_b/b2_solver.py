import json
import sys

def solve():
    line = sys.stdin.readline()
    msg = json.loads(line)
    phase = msg["phase"]
    inp = msg["input"]
    
    product = inp["product"]
    task_type = inp["task_type"]
    question = inp["question"]
    product_json_path = inp["product_json_path"]
    employee_json_path = inp["employee_json_path"]
    
    with open(product_json_path) as f:
        product_data = json.load(f)
    with open(employee_json_path) as f:
        employee_data = json.load(f)
    
    if phase == "prepare":
        doc_type = extract_doc_type(question)
        
        latest_doc = find_latest_document(product_data, doc_type)
        if not latest_doc:
            print(json.dumps({"action": "answer", "answers": []}))
            return
        
        doc_id = latest_doc.get("id")
        author_id = latest_doc.get("author")
        
        reviewer_ids = extract_reviewers(product_data, doc_id, doc_type)
        
        all_ids = []
        if author_id:
            all_ids.append(author_id)
        all_ids.extend(reviewer_ids)
        all_ids = sorted(list(set(all_ids)))
        
        if all_ids:
            print(json.dumps({"action": "answer", "answers": all_ids}))
        else:
            print(json.dumps({"action": "answer", "answers": []}))
    
    elif phase == "finalize":
        llm_response = msg["llm_response"]
        try:
            result = json.loads(llm_response)
            answers = result.get("answers", [])
            answers = sorted(list(set(answers)))
            print(json.dumps({"action": "answer", "answers": answers}))
        except:
            print(json.dumps({"action": "answer", "answers": []}))

def extract_doc_type(question):
    question_lower = question.lower()
    if "product vision" in question_lower:
        return "Product Vision Document"
    elif "market research" in question_lower:
        return "Market Research Report"
    elif "technical spec" in question_lower or "technical specification" in question_lower:
        return "Technical Specification"
    return None

def find_latest_document(product_data, doc_type):
    if not doc_type:
        return None
    
    documents = product_data.get("documents", [])
    matching = [d for d in documents if d.get("type") == doc_type]
    
    if not matching:
        return None
    
    matching.sort(key=lambda x: x.get("date", ""), reverse=True)
    return matching[0]

def extract_reviewers(product_data, doc_id, doc_type):
    reviewer_ids = set()
    
    documents = product_data.get("documents", [])
    for doc in documents:
        if doc.get("id") == doc_id:
            if "reviewers" in doc:
                reviewer_ids.update(doc["reviewers"])
            if "key_reviewers" in doc:
                reviewer_ids.update(doc["key_reviewers"])
            if "approvers" in doc:
                reviewer_ids.update(doc["approvers"])
            break
    
    meeting_transcripts = product_data.get("meeting_transcripts", [])
    for meeting in meeting_transcripts:
        if meeting.get("document_type") == doc_type:
            if "reviewers" in meeting:
                reviewer_ids.update(meeting["reviewers"])
            if "key_reviewers" in meeting:
                reviewer_ids.update(meeting["key_reviewers"])
            
            transcript = meeting.get("transcript", "")
            participants = meeting.get("participants", [])
            if transcript and participants:
                for pid in participants:
                    if is_substantive_contributor(transcript, pid):
                        reviewer_ids.add(pid)
    
    slack = product_data.get("slack", [])
    for msg in slack:
        if doc_id in msg.get("text", ""):
            replies = msg.get("replies", [])
            for reply in replies:
                if is_substantive_feedback(reply.get("text", "")):
                    user = reply.get("user")
                    if user:
                        reviewer_ids.add(user)
    
    return list(reviewer_ids)

def is_substantive_contributor(transcript, participant_id):
    lines = transcript.split("\n")
    for line in lines:
        if any(kw in line.lower() for kw in ["suggest", "feedback", "improve", "enhance", "add", "change", "modify"]):
            return True
    return False

def is_substantive_feedback(text):
    text_lower = text.lower()
    exclude = ["thanks", "thank you", "looks good", "lgtm", "ok", "sure", "yes", "no"]
    if any(ex in text_lower for ex in exclude) and len(text_lower) < 20:
        return False
    return any(kw in text_lower for kw in ["suggest", "feedback", "improve", "enhance", "add", "change", "consider", "question"])

solve()