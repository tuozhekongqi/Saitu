"""Run one dispatched job on a disposable dedicated worker; no automatic retry."""
import argparse,json,os,threading
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.parse import urlsplit
from .external_agent import run_worker

def one(base,worker,token,output,*,isolated,provider_cap,timeout=600):
    u=urlsplit(base)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:raise ValueError('use authenticated tunnel to loopback server')
    if os.name!='posix' or not isolated or not provider_cap:raise ValueError('dedicated POSIX worker and independent provider cap required')
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=build_opener(ProxyHandler({}),NoRedirect())
    def call(action,body):
        req=Request(base.rstrip('/')+'/api/worker/'+action,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-Saitu-Worker':worker,'X-Saitu-Worker-Token':token},method='POST')
        with opener.open(req,timeout=20) as r:
            raw=r.read(4000001)
            if len(raw)>4000000:raise ValueError('worker response exceeds limit')
            return json.loads(raw)
    a=call('claim',{}).get('assignment')
    if not a:return {'state':'idle'}
    job=a['job'];args={'id':job['id'],'fence':a['fence']};done=threading.Event();lost=threading.Event()
    def beat():
        while not done.wait(20):
            try:call('heartbeat',args)
            except Exception:lost.set();return
    t=threading.Thread(target=beat,daemon=True);t.start()
    try:
        result=run_worker(job,Path(output)/job['id'],confirm_isolated_worker=isolated,confirm_provider_cap=provider_cap,timeout=timeout,cancelled=lost.is_set)
        if lost.is_set():raise RuntimeError('lease uncertain; do not replay')
        candidate=json.loads(Path(result['candidate']).read_text(encoding='utf-8'))
    except Exception:
        try:call('finish',dict(args,candidate=None))
        except Exception:pass
        raise
    else:
        try:call('finish',dict(args,candidate=candidate))
        except Exception as exc:
            raise RuntimeError('candidate delivery uncertain; reconcile before retry') from exc
        return {'state':'candidate_unverified','id':job['id']}
    finally:done.set();t.join(1)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--url',default='http://127.0.0.1:4181');p.add_argument('--worker',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--confirm-isolated-worker',action='store_true',required=True);p.add_argument('--confirm-provider-cap',action='store_true',required=True);p.add_argument('--loop',action='store_true');p.add_argument('--poll-seconds',type=int,default=10);a=p.parse_args()
    if not 2<=a.poll_seconds<=300:p.error('poll-seconds must be 2–300')
    import time
    while True:
        result=one(a.url,a.worker,os.environ['SAITU_WORKER_TOKEN'],a.output,isolated=a.confirm_isolated_worker,provider_cap=a.confirm_provider_cap)
        print(json.dumps(result),flush=True)
        if not a.loop:break
        time.sleep(a.poll_seconds)
if __name__=='__main__':main()
