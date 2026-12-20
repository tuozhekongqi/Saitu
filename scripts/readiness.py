"""Read-only preflight for local development and real benchmark setup; no model calls."""
import argparse,importlib.metadata,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from contest.isolated import DockerRunner, IsolationError
from contest.provider import Provider


def readiness(data, image=None):
    data=Path(data)
    tools={name:bool(shutil.which(name)) for name in ('node','npm','git','docker','codex','claude','ffmpeg')}
    packages={}
    for name in ('pypdf','python-docx','python-pptx'):
        try:packages[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:packages[name]=None
    locked=json.loads((ROOT/'package.json').read_text())['dependencies']['playwright']
    installed=ROOT/'node_modules/playwright/package.json'
    actual=None
    if installed.is_file():
        try:actual=json.loads(installed.read_text())['version']
        except (ValueError,KeyError,OSError):pass
    image_ok=False;image_reason='not requested'
    if image:
        try:DockerRunner(image).preflight();image_ok=True;image_reason='local image inspect passed; container execution not tested'
        except IsolationError as exc:image_reason=str(exc)
    config=data/'model-budget.json';budget_present=config.is_file()
    provider = Provider.probe(data)
    local = provider.config[0] == 'local' and provider.is_generation_ready()
    blockers=[]
    if not tools['docker']:blockers.append('Docker executable missing')
    if actual!=locked:blockers.append('Locked Node Playwright dependency missing or mismatched')
    if not local and not budget_present:blockers.append('Model budget policy missing')
    if image and not image_ok:blockers.append('Approved image preflight failed')
    return {'python':sys.version.split()[0],'tools_present':tools,'python_packages':packages,'playwright':{'required':locked,'installed':actual},'budget_policy_present':budget_present,'model':{'kind':provider.config[0],'name':provider.config[2],'configured':provider.is_generation_ready()},'image_inspect':{'passed':image_ok,'detail':image_reason},'blockers':blockers,'scope':'presence and local image inspection only; model credentials, billing, browser navigation and real container safety are not verified; no paid requests made'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,default=ROOT/'data');p.add_argument('--image');a=p.parse_args()
    result=readiness(a.data,a.image);print(json.dumps(result,indent=2));return int(bool(result['blockers']))
if __name__=='__main__':raise SystemExit(main())
