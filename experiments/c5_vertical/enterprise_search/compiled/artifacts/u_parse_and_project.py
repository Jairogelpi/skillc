import json
import sys
import re
from datetime import datetime

def parse_raw_artifacts(raw_text, product, task_type):
    """Parse [DOC ...], [MEETING ...], [SLACK ...], [URL ...] blocks and filter by product + task_type."""
    blocks = []
    pattern = r'\[(DOC|MEETING|SLACK|URL)\s+([^\]]+)\]\s*([^\[]*?)(?=\[|$)'
    matches = re.finditer(pattern, raw_text, re.DOTALL | re.IGNORECASE)
    
    for match in matches:
        block_type = match.group(1).upper()
        header = match.group(2)
        content = match.group(3).strip()[:500]  # Truncate content to 500 chars
        
        block = {
            'type': block_type,
            'header': header,
            'content_snippet': content,
            'raw_header': header
        }
        
        # Parse header fields
        for field_match in re.finditer(r'(\w+)=([^\s]+)', header):
            key, val = field_match.groups()
            block[key.lower()] = val.strip('[]\"')
        
        blocks.append(block)
    
    # Filter by product grounding and task_type
    projected = []
    product_lower = product.lower()
    
    for block in blocks:
        # Product grounding: check id, channel, content for product mention
        grounding_signals = 0
        
        # Signal A: id/ch contains product name
        if 'id' in block or 'ch' in block:
            identifier = block.get('id', '') + block.get('ch', '')
            if product_lower in identifier.lower():
                grounding_signals += 1
        
        # Signal B: content mentions product
        if product_lower in block['content_snippet'].lower():
            grounding_signals += 1
        
        # Signal C: channel name matches product pattern
        if 'ch' in block and (f'planning-{product_lower}' in block['ch'].lower() or 
                              f'{product_lower}' in block['ch'].lower()):
            grounding_signals += 1
        
        # Task-type specific filtering
        task_match = False
        if task_type == 'doc_reviewers':
            if block['type'] in ['DOC', 'MEETING']:
                if 'report' in block['content_snippet'].lower() or 'review' in block['content_snippet'].lower():
                    task_match = True
        elif task_type == 'competitor_insights':
            if block['type'] in ['SLACK', 'MEETING']:
                if 'competitor' in block['content_snippet'].lower() or 'strength' in block['content_snippet'].lower() or 'weakness' in block['content_snippet'].lower():
                    task_match = True
        elif task_type == 'competitor_demo_urls':
            if block['type'] == 'URL':
                task_match = True
        
        # Include block if product-grounded (≥1 signal for URL, ≥2 for others) AND task matches
        min_signals = 1 if block['type'] == 'URL' else 2
        if grounding_signals >= min_signals and task_match:
            projected.append({
                'id': block.get('id', block.get('ch', 'unknown')),
                'type': block['type'],
                'date': block.get('date', ''),
                'author': block.get('author', block.get('user', '')),
                'participants': block.get('participants', ''),
                'content_snippet': block['content_snippet'],
                'link': block.get('link', ''),
                'doc_type': block.get('doc_type', block.get('type', ''))
            })
    
    return projected

# Read input
input_data = json.loads(sys.stdin.read())
product = input_data['included_inputs'].get('product', '')
task_type = input_data['included_inputs'].get('task_type', 'doc_reviewers')
raw_artifacts = input_data['included_inputs'].get('raw_artifacts', '')

projected_context = parse_raw_artifacts(raw_artifacts, product, task_type)

output = {
    'projected_context': projected_context,
    'block_count': len(projected_context),
    'product': product,
    'task_type': task_type
}

print(json.dumps(output))