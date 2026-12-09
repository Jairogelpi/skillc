import json, sys
ctx = json.load(sys.stdin)
base = ctx['included_inputs'].get('base_cost', 1000)
cf = ctx['included_inputs'].get('cf_cost', 920)
print(json.dumps({'ok': True, 'cost_reduction': base - cf}))
