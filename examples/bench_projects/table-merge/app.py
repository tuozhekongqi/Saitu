"""Trusted reference for rectangular cell merge validation and expansion."""
import json
import sys

def expand(data):
    if not isinstance(data, dict) or set(data) != {'rows','cols','cells'}:
        return {'error':'invalid'}
    rows, cols, cells = data['rows'], data['cols'], data['cells']
    if type(rows) is not int or type(cols) is not int or not 1 <= rows <= 100 or not 1 <= cols <= 100 or not isinstance(cells,list):
        return {'error':'invalid'}
    grid = [[None for _ in range(cols)] for _ in range(rows)]
    for cell in cells:
        if not isinstance(cell,dict) or set(cell) != {'r','c','rs','cs','text'} or any(type(cell[k]) is not int for k in ('r','c','rs','cs')) or not isinstance(cell['text'],str):
            return {'error':'invalid'}
        r,c,rs,cs = (cell[k] for k in ('r','c','rs','cs'))
        if not (0<=r<rows and 0<=c<cols and rs>0 and cs>0 and r+rs<=rows and c+cs<=cols):
            return {'error':'invalid'}
        for i in range(r,r+rs):
            for j in range(c,c+cs):
                if grid[i][j] is not None:
                    return {'error':'overlap'}
                grid[i][j]=cell['text']
    return {'grid':grid}

if __name__=='__main__':
    print(json.dumps(expand(json.load(sys.stdin)),ensure_ascii=False))
