import json
import sys

data = json.load(sys.stdin)
amount = data['amount']
print(json.dumps(data['default'] if amount is None else amount))
