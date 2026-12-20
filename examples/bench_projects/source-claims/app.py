import json
import sys

data = json.load(sys.stdin)
trusted = set(data['trusted'])
matched = [claim['id'] for claim in data['claims'] if trusted.intersection(claim['sources'])]
print(json.dumps(matched))
