import json
import sys
import re
from pathlib import Path

def extract_eids(text):
    return sorted(set(re.findall(r'eid_[a-f0-9]{8}', text)))

def extract_urls(text):
    return sorted(set(re.findall(r'https://[^\s\]]+', text)))

def parse_artifacts(raw):
    docs, meetings, slacks, prs = [], [], [], []
    for block in re.split(r'\n(?=\[(?:DOC|MEETING|SLACK|PR)\s)', raw):
        block = block.strip()
        if not block:
            continue
        if block.startswith('[DOC '):
            docs.append(block)
        elif block.startswith('[MEETING '):
            meetings.append(block)
        elif block.startswith('[SLACK '):
            slacks.append(block)
        elif block.startswith('[PR '):
            prs.append(block)
    return docs, meetings, slacks, prs

def filter_by_product(artifacts, product):
    product_lower = product.lower()
    filtered = []
    for art in artifacts:
        if product_lower in art.lower():
            filtered.append(art)
    return filtered

def extract_doc_reviewers(docs, product):
    candidates = set()
    for doc in docs:
        if 'Market Research Report' in doc or 'market research' in doc.lower():
            author = re.search(r'author=(eid_[a-f0-9]{8})', doc)
            if author:
                candidates.add(author.group(1))
            reviewers = extract_eids(doc)
            candidates.update(reviewers)
    return sorted(candidates)

def extract_meeting_reviewers(meetings, product):
    candidates = set()
    for meeting in meetings:
        if 'Market Research Report' in meeting or 'market research' in meeting.lower():
            participants_match = re.search(r"participants=\[(.*?)\]", meeting)
            if participants_match:
                eids = extract_eids(participants_match.group(1))
                candidates.update(eids)
    return sorted(candidates)

def extract_slack_reviewers(slacks, product):
    candidates = set()
    for slack in slacks:
        if 'Market Research Report' in slack or 'market research' in slack.lower():
            user_match = re.search(r'user=(eid_[a-f0-9]{8})', slack)
            if user_match:
                candidates.add(user_match.group(1))
    return sorted(candidates)

def main():
    line = sys.stdin.readline()
    req = json.loads(line)
    phase = req.get("phase")
    
    if phase == "prepare":
        inp = req["input"]
        product = inp["product"]
        task_type = inp["task_type"]
        question = inp["question"]
        raw_artifacts = inp["raw_artifacts"]
        
        docs, meetings, slacks, prs = parse_artifacts(raw_artifacts)
        docs = filter_by_product(docs, product)
        meetings = filter_by_product(meetings, product)
        slacks = filter_by_product(slacks, product)
        
        if task_type == "doc_reviewers":
            doc_eids = extract_doc_reviewers(docs, product)
            meeting_eids = extract_meeting_reviewers(meetings, product)
            slack_eids = extract_slack_reviewers(slacks, product)
            all_eids = sorted(set(doc_eids + meeting_eids + slack_eids))
            
            if all_eids:
                print(json.dumps({"action": "answer", "answers": all_eids}))
            else:
                prompt = f"Product: {product}\nQuestion: {question}\nArtifacts:\n{raw_artifacts[:4500]}\n\nReturn JSON: {{\"answers\": [list of eid_* or https://* matching the question]}}"
                print(json.dumps({
                    "action": "call_llm",
                    "prompt": prompt,
                    "max_tokens": 220,
                    "state": {"task_type": task_type, "product": product}
                }))
        else:
            prompt = f"Product: {product}\nTask: {task_type}\nQuestion: {question}\nArtifacts:\n{raw_artifacts[:4500]}\n\nReturn JSON: {{\"answers\": [list of eid_* or https://* matching]}}"
            print(json.dumps({
                "action": "call_llm",
                "prompt": prompt,
                "max_tokens": 220,
                "state": {"task_type": task_type, "product": product}
            }))
    
    elif phase == "finalize":
        llm_response = req["llm_response"]
        try:
            result = json.loads(llm_response)
            answers = result.get("answers", [])
        except:
            answers = extract_eids(llm_response) or extract_urls(llm_response)
        
        print(json.dumps({"action": "answer", "answers": sorted(set(answers))}))

if __name__ == "__main__":
    main()