import json, sys
ctx = json.load(sys.stdin)
assert 'kb:noise_doc' not in ctx['included_external_state']
up = json.loads(ctx['included_upstream']['u_c1'])
label = 'healthy' if up['margin_bps'] >= 2000 else 'risk'
print(json.dumps({'ok': True, 'label': label, 'rules': ctx['included_external_state'].get('kb:rules', 'none')}))
