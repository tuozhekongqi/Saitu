"""Seeded, synthetic table stress cases with an independent coordinate oracle.
A seed is reproducibility information, not a secret or an official contest dataset.
"""
import random
from .isolated import validate_cases


def table_variants(seed,count=24):
    if type(seed) is not int or not 0<=seed<2**64 or type(count) is not int or not 3<=count<=80:
        raise ValueError('invalid seed or case count')
    rng=random.Random(seed);cases=[]
    for i in range(count):
        rows=rng.randint(2,8);cols=rng.randint(2,8);cells=[]; occupied={}
        for j in range(rng.randint(1,10)):
            r=rng.randrange(rows);c=rng.randrange(cols);rs=rng.randint(1,rows-r);cs=rng.randint(1,cols-c)
            rectangle={(x,y) for x in range(r,r+rs) for y in range(c,c+cs)}
            if rectangle & occupied.keys():continue
            text=rng.choice(['','表格','0','null',f'{i}:{j}']);cells.append({'r':r,'c':c,'rs':rs,'cs':cs,'text':text})
            occupied.update(dict.fromkeys(rectangle,text))
        if i%3==0:expected={'grid':[[occupied.get((x,y)) for y in range(cols)] for x in range(rows)]}
        elif i%3==1:
            cells.append(dict(cells[0]));expected={'error':'overlap'}
        else:
            cells.append({'r':rows,'c':0,'rs':1,'cs':1,'text':'invalid'});expected={'error':'invalid'}
        cases.append({'id':f'stress-{i:02d}','input':{'rows':rows,'cols':cols,'cells':cells},'expected':expected})
    validate_cases(cases);return cases
