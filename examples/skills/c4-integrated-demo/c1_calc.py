import json, sys
ctx = json.load(sys.stdin)
rev = ctx['included_inputs'].get('revenue', 1000)
cost = ctx['included_inputs'].get('cost', 700)
print(json.dumps({'ok': True, 'margin_bps': int((rev - cost) * 10000 / rev)}))
