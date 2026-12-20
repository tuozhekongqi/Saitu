import argparse
import json
from pathlib import Path
import signal
import sys
from threading import Thread

from .executor import ROOT, capabilities
from .server import WorkbenchServer
from .store import Store,FlowError
from .engine import Engine


def initialize_defaults(data):
    """Only seed a fresh workbench. Never replace an operator's policy or approved budgets."""
    names = ('model-budget.json', 'model-capabilities.json')
    if any((data / name).exists() for name in ('state.sqlite3', 'model-calls.sqlite3', *names)):
        return
    data.mkdir(parents=True, exist_ok=True)
    for name in names:
        source = (ROOT / 'examples' / 'deepseek' / name).read_bytes()
        try:
            with (data / name).open('xb') as stream:
                stream.write(source)
        except FileExistsError:
            return


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='赛途：本地研发工作台')
    parser.add_argument('--port',type=int,default=4180)
    parser.add_argument('--data',type=Path,default=ROOT/'data')
    parser.add_argument('--worker-port',type=int,help='optional separate loopback worker-only listener')
    parser.add_argument('--doctor',action='store_true')
    parser.add_argument('--open-browser',action='store_true',help='启动后打开本机工作台')
    parser.add_argument('--recover',metavar='PROJECT_ID',help='只核对已保存的完整模型响应，不发起新的调用')
    args=parser.parse_args()
    if args.doctor:
        from .provider import Provider
        print(json.dumps(capabilities(Provider.probe(args.data)),ensure_ascii=False,indent=2));return
    if args.recover:
        try:
            p=Engine(Store(args.data)).recover_response(args.recover)
            print(json.dumps({k:p[k] for k in ('id','phase','spent','unknown','last_error')},ensure_ascii=False,indent=2))
        except FlowError as exc:
            print(f'{exc.code}: {exc}',file=sys.stderr);sys.exit(1)
        return
    initialize_defaults(args.data)
    server=WorkbenchServer(('127.0.0.1',args.port),args.data)
    def stop_service(_signum, _frame):
        Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop_service)
    print(f'赛途: http://127.0.0.1:{server.server_address[1]}',flush=True)
    print('Local research workbench; real contest submission is not enabled.',flush=True)
    worker_server=None
    try:
        if args.worker_port is not None:
            from .dispatch_http import WorkerServer
            worker_server=WorkerServer(args.worker_port,server.dispatch)
            Thread(target=worker_server.serve_forever,daemon=True).start()
            print(f'Worker-only listener: http://127.0.0.1:{worker_server.server_port}',flush=True)
        if args.open_browser:
            import webbrowser
            Thread(target=webbrowser.open, args=(f'http://127.0.0.1:{server.server_address[1]}/',), daemon=True).start()
        server.serve_forever(poll_interval=.5)
    except KeyboardInterrupt:pass
    finally:
        if worker_server:
            worker_server.shutdown();worker_server.server_close()
        server.server_close()


if __name__=='__main__':main()
