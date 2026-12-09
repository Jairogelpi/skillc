import json
import re
import hashlib
from pathlib import Path

def extract_entities_local(product, task_type, question, raw_artifacts):
    """Local extraction: parse artifacts for product-grounded entities."""
    answers = set()
    
    # Parse artifact blocks
    doc_pattern = r'\[DOC[^\]]*id=([^\s]+)[^\]]*author=([^\s]+)[^\]]*\]'
    meeting_pattern = r'\[MEETING[^\]]*id=([^\s]+)[^\]]*participants=\[(.*?)\][^\]]*\]'
    slack_pattern = r'\[SLACK[^\]]*user=([^\s]+)[^\]]*\](.*?)(?=\[|$)'
    
    docs = re.findall(doc_pattern, raw_artifacts)
    meetings = re.findall(meeting_pattern, raw_artifacts)
    slacks = re.findall(slack_pattern, raw_artifacts, re.DOTALL)
    
    # Product grounding: check if artifacts mention product
    product_lower = product.lower()
    artifacts_text_lower = raw_artifacts.lower()
    
    if product_lower not in artifacts_text_lower:
        return list(answers)
    
    if task_type == "doc_reviewers":
        # Extract authors from docs
        for doc_id, author in docs:
            if re.search(r'\beid_[a-f0-9]+\b', author):
                answers.add(author)
        
        # Extract reviewers from meetings (participants who gave feedback)
        for meeting_id, participants_str in meetings:
            # Check if meeting discusses the product
            if product_lower in meeting_id.lower():
                # Parse participant list
                participant_ids = re.findall(r"eid_[a-f0-9]+", participants_str)
                answers.update(participant_ids)
        
        # Extract from slack replies (users discussing the product/report)
        for user, content in slacks:
            if product_lower in content.lower() and re.search(r'\beid_[a-f0-9]+\b', user):
                answers.add(user)
    
    elif task_type == "competitor_insights":
        # Find people discussing competitors
        competitor_keywords = ['competitor', 'competing', 'vs ', 'versus', 'alternative', 'rival']
        
        for meeting_id, participants_str in meetings:
            if any(kw in raw_artifacts.lower() for kw in competitor_keywords):
                participant_ids = re.findall(r"eid_[a-f0-9]+", participants_str)
                answers.update(participant_ids)
        
        for user, content in slacks:
            if any(kw in content.lower() for kw in competitor_keywords):
                if re.search(r'\beid_[a-f0-9]+\b', user):
                    answers.add(user)
    
    elif task_type == "competitor_demo_urls":
        # Extract URLs
        url_pattern = r'https://[^\s\]<>]+'
        urls = re.findall(url_pattern, raw_artifacts)
        if any('demo' in url.lower() or 'competitor' in raw_artifacts.lower() for url in urls):
            answers.update(urls)
    
    return sorted(list(answers))

def hash_input(product, task_type, question, raw_artifacts):
    """Create cache key from input."""
    content = f"{product}|{task_type}|{question}|{len(raw_artifacts)}"
    return hashlib.md5(content.encode()).hexdigest()[:12]

def main():
    import sys
    msg = json.loads(sys.stdin.readline())
    
    phase = msg.get("phase")
    inp = msg.get("input", {})
    cache_dir = msg.get("cache_dir", "/cache")
    
    product = inp.get("product", "")
    task_type = inp.get("task_type", "")
    question = inp.get("question", "")
    raw_artifacts = inp.get("raw_artifacts", "")
    
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    cache_key = hash_input(product, task_type, question, raw_artifacts)
    cache_file = Path(cache_dir) / f"{cache_key}.json"
    
    if phase == "prepare":
        # Try local extraction first
        local_answers = extract_entities_local(product, task_type, question, raw_artifacts)
        
        if local_answers and len(local_answers) >= 2:
            # Confidence sufficient
            print(json.dumps({"action": "answer", "answers": sorted(local_answers)}))
        else:
            # Need LLM for complex reasoning
            prompt = f"""Task: {task_type}
Product: {product}
Question: {question}

From the artifacts, extract and return a JSON object with:
{{"answers": ["eid_...", "eid_...", ...] or ["https://...", ...]}}

Rules:
- For doc_reviewers: return author + key reviewers (not all participants)
- For competitor_insights: return people discussing competitors
- For competitor_demo_urls: return demo URLs
- Only include entities clearly related to {product}
- Sort and deduplicate
- Return empty list if no matches found"""
            
            state = {"cache_key": cache_key, "local_answers": local_answers}
            print(json.dumps({
                "action": "call_llm",
                "prompt": prompt[:4500],
                "max_tokens": 240,
                "state": state
            }))
    
    elif phase == "finalize":
        llm_response = msg.get("llm_response", "")
        state = msg.get("state", {})
        
        try:
            # Parse LLM JSON response
            llm_json = json.loads(llm_response)
            answers = llm_json.get("answers", [])
        except:
            # Fallback: extract IDs/URLs from response text
            answers = re.findall(r'eid_[a-f0-9]+|https://[^\s\]<>"]+', llm_response)
        
        answers = sorted(list(set(answers)))
        
        # Cache result
        cache_key = state.get("cache_key")
        if cache_key:
            cache_file = Path(cache_dir) / f"{cache_key}.json"
            cache_file.write_text(json.dumps({"answers": answers}))
        
        print(json.dumps({"action": "answer", "answers": answers}))

if __name__ == "__main__":
    main()