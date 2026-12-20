import json
import sys

merged = []
for start, end in sorted(json.load(sys.stdin)):
    if start >= end:
        continue
    if merged and start <= merged[-1][1]:
        merged[-1][1] = max(merged[-1][1], end)
    else:
        merged.append([start, end])
print(json.dumps(merged))
