import json
import sys
import re
from difflib import SequenceMatcher, get_close_matches

def normalize(text):
    """Normalize text for comparison: lowercase, remove special chars, normalize whitespace, expand abbreviations."""
    text = text.lower()
    text = re.sub(r'[^\w\s]', '', text)
    text = ' '.join(text.split())
    text = text.replace('limited', 'ltd')
    text = text.replace('corporation', 'corp')
    text = text.replace('incorporated', 'inc')
    return text

def similarity(a, b):
    """Compute similarity ratio between two strings using SequenceMatcher."""
    return SequenceMatcher(None, a, b).ratio()

def reconcile(clean_names, dirty_names, cutoff=0.6):
    """Reconcile dirty names against clean names using normalization and fuzzy matching."""
    matches = {}
    
    for dirty in dirty_names:
        best_match = None
        best_score = cutoff
        
        dirty_norm = normalize(dirty)
        
        # Step 1: Try exact match after normalization
        for clean in clean_names:
            clean_norm = normalize(clean)
            if dirty_norm == clean_norm:
                best_match = clean
                best_score = 1.0
                break
        
        # Step 2: Try containment check (normalized)
        if not best_match:
            for clean in clean_names:
                clean_norm = normalize(clean)
                if dirty_norm in clean_norm or clean_norm in dirty_norm:
                    best_match = clean
                    best_score = 1.0
                    break
        
        # Step 3: Fuzzy matching on normalized strings
        if not best_match:
            clean_norms = [normalize(c) for c in clean_names]
            fuzzy_matches = get_close_matches(dirty_norm, clean_norms, n=1, cutoff=cutoff)
            if fuzzy_matches:
                matched_norm = fuzzy_matches[0]
                idx = clean_norms.index(matched_norm)
                best_match = clean_names[idx]
                best_score = similarity(dirty_norm, matched_norm)
        
        # Step 4: Fallback fuzzy matching on original strings if normalized didn't work
        if not best_match:
            fuzzy_matches = get_close_matches(dirty, clean_names, n=1, cutoff=cutoff)
            if fuzzy_matches:
                best_match = fuzzy_matches[0]
                best_score = similarity(dirty, best_match)
        
        matches[dirty] = best_match if best_score >= cutoff else None
    
    return matches

# Read input from stdin
input_data = json.loads(sys.stdin.read())
included_inputs = input_data.get('included_inputs', {})

clean_names = included_inputs.get('clean_names', [])
dirty_names = included_inputs.get('dirty_names', [])
cutoff = included_inputs.get('cutoff', 0.6)

# Execute reconciliation
matches = reconcile(clean_names, dirty_names, cutoff)

# Output result
result = {"matches": matches}
print(json.dumps(result))