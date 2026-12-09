import json, sys
json.load(sys.stdin)
print(json.dumps({'mode': 'pure_x1'}))
