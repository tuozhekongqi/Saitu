"""Run real container validation against trusted reference projects. No host fallback."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from contest.isolated import DockerRunner,independent_acceptance
from contest.p0_review import manifest,review
from contest.protocol_eval import evaluation_command
from contest.p0_workflow import contract

def main(image):
    root=Path(__file__).resolve().parents[1]/'examples/bench_projects'
    runner=DockerRunner(image);runner.preflight();reports=[]
    for fixture in sorted(root.glob('*.json')):
        c=contract(dict(json.loads(fixture.read_text(encoding='utf-8')),image=image));src=root/fixture.stem
        m=manifest(src);audit=review(src,m)
        results=[]
        if audit['passed']:
            for suite in ('cases','holdout_cases'):
                results.append(independent_acceptance(runner,src,evaluation_command(c['protocol'],c['argv']),c[suite],expected_manifest=m))
        reports.append({'task':fixture.stem,'protocol':c['protocol'],'audit':audit,'results':results,'passed':len(results)==2 and all(r['passed'] for r in results) and manifest(src)==m})
    print(json.dumps({'scope':'trusted reference container checks, not model scores','reports':reports},ensure_ascii=False,indent=2));return int(not all(x['passed'] for x in reports))
if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
