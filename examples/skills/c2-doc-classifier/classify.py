import json, sys
ctx = json.load(sys.stdin)
text = str(ctx['included_inputs'].get('text', '')).lower()
cat = 'finance' if 'invoice' in text else 'general'
print(json.dumps({'ok': True, 'category': cat}))
