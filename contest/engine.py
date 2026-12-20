import hashlib
import json
from pathlib import Path
import shutil
import threading
import uuid
import zipfile

from .acceptance import project_contract
from .executor import ROOT, MODEL, ClaudeExecutor, BrowserVerifier, atomic_json, extract_files
from .store import FlowError, now


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Engine:
    def __init__(self,store,executor=None,verifier=None):
        self.store=store
        self.executor=executor or ClaudeExecutor()
        self.verifier=verifier or BrowserVerifier()
        self.stopping=threading.Event()
        self.owner=str(uuid.uuid4())

    def start(self):
        self.thread=threading.Thread(target=self.loop,daemon=True,name='contest-worker')
        self.thread.start()

    def loop(self):
        while not self.stopping.is_set():
            try:
                job=self.store.claim(self.owner)
                if job:self.run_job(job)
            except Exception:
                # Per-job failures are persisted by run_job; the loop must remain available.
                pass
            self.stopping.wait(.5)

    def run_job(self,job):
        jid=job['id'];stop=threading.Event();lease_lost=threading.Event()
        def beat():
            while not stop.wait(5):
                try:self.store.heartbeat(jid,self.owner)
                except Exception:
                    lease_lost.set();return
        heartbeat=threading.Thread(target=beat,daemon=True);heartbeat.start()
        try:
            while not self.stopping.is_set() and not lease_lost.is_set():
                job=self.store.job(jid,self.owner)
                aid=job['attempt_id'];attempt=self.store.attempt(aid) if aid else None
                if job['cancel_requested']:
                    if attempt and attempt['status']=='generating':
                        try:
                            response=self.executor.read_response(self.store.root/attempt['response_path'])
                            models=response.get('modelUsage',{})
                            self.store.settle(jid,self.owner,aid,response['total_cost_usd'],','.join(models))
                        except FlowError:
                            self.store.unknown(jid,self.owner,aid)
                    self.store.finish(jid,self.owner,'cancelled');return
                if job['stage']=='generate':
                    if attempt and attempt['status']=='generating':
                        # An already-started invocation is never repeated after a crash.
                        try:response=self.executor.read_response(self.store.root/attempt['response_path'])
                        except FlowError:
                            self.store.unknown(jid,self.owner,aid)
                            raise FlowError('COST_UNKNOWN','上次模型调用可能已发生费用，结果尚未确认；不能自动重发。')
                    else:
                        project_snapshot=self.store.get(job['project_id'])
                        previous,feedback=self.previous(job['project_id'])
                        attempt=self.store.reserve(jid,self.owner);aid=attempt['id']
                        directory=self.attempt_dir(job['project_id'],aid)
                        try:
                            if hasattr(self.executor,'generate_project'):
                                response=self.executor.generate_project(project_snapshot,directory,feedback,previous)
                            else:
                                response=self.executor.generate(directory,feedback,previous)
                        except Exception:
                            # A full durable response may exist despite a transport/process failure.
                            try:response=self.executor.read_response(directory/'model-response.json')
                            except FlowError:
                                self.store.unknown(jid,self.owner,aid)
                                raise FlowError('COST_UNKNOWN','模型结果或费用未知，已保留记录并停止新的调用。') from None
                    models=response.get('modelUsage',{})
                    actual_model=','.join(models) if isinstance(models,dict) else ''
                    self.store.settle(jid,self.owner,aid,response['total_cost_usd'],actual_model or '未返回模型标识')
                    try:
                        if getattr(self.executor,'accepts_any_model',False):
                            if not models or not actual_model.strip():
                                raise FlowError('MODEL_MISMATCH','模型未返回有效标识，停止交付。')
                        elif not models or MODEL not in models or any(k!=MODEL for k in models):
                            raise FlowError('MODEL_MISMATCH','实际模型标识与指定 Opus 5.5 不一致或缺失，停止交付。')
                        files=extract_files(response)
                        directory=self.attempt_dir(job['project_id'],aid)
                        source=directory/'source';source.mkdir(parents=True,exist_ok=True)
                        self.store.job(jid,self.owner)
                        for name,content in files.items():(source/name).write_text(content,encoding='utf-8',newline='\n')
                        atomic_json(directory/'source-manifest.json',{k:sha(source/k) for k in sorted(files)})
                        prior,_=self.previous(job['project_id'],exclude=aid)
                        if prior and files==prior:
                            raise FlowError('NO_PROGRESS','修复返回完全相同的产物，停止无效循环。')
                    except FlowError as exc:
                        self.store.failure(jid,self.owner,str(exc),aid)
                        if exc.code in ('MODEL_MISMATCH','NO_PROGRESS','PLAN_REQUIRED'):raise
                        self.store.stage(jid,self.owner,'generate');continue
                    self.store.stage(jid,self.owner,'verify','generated')
                    continue
                if not attempt:raise FlowError('INVALID_STATE','缺少尝试记录。')
                directory=self.attempt_dir(job['project_id'],aid)
                self.check_source(directory)
                if job['stage']=='verify':
                    self.store.job(jid,self.owner)
                    self.store.set_substage(job['project_id'], 'verify')
                    proj_now=self.store.get(job['project_id'])
                    if hasattr(self.verifier,'verify_project'):
                        report=self.verifier.verify_project(proj_now,directory/'source',directory/'validation')
                    else:
                        report=self.verifier.verify(directory/'source',directory/'validation')
                    self.store.job(jid,self.owner)
                    self.check_source(directory)
                    self.check_report(directory,report)
                    if proj_now['kind'] == 'contest-web-app-v1' and report['passed'] and report.get('acceptance_version') != 2:
                        raise FlowError('VERIFIER_UNAVAILABLE', '验证器缺少业务检查，已保留候选作品。')
                    self.store.validation(jid,self.owner,aid,report)
                    if report['passed']:
                        self.store.stage(jid,self.owner,'package');continue
                    if report.get('infrastructure_error') or any(c.get('name') in ('verifier-runtime','browser-launch','worker-timeout') and not c.get('passed') for c in report.get('checks',[])):
                        raise FlowError('VERIFIER_UNAVAILABLE','验证环境失败；保留产物，修复环境后可以继续验证。')
                    issues = [str(c['detail']) for c in report['checks'] if not c['passed']]
                    if any(c['name'] == 'plan:cases' and not c['passed'] for c in report['checks']):
                        raise FlowError('PLAN_REQUIRED', issues[-1])
                    limit = proj_now['spec_data'].get('max_attempts', 3)
                    if len(proj_now['attempts']) >= limit or proj_now['spent'] + 1 > proj_now['budget_limit']:
                        raise FlowError('VALIDATION_FAILED', '本轮已保留待修复版本。' + '；'.join(issues[:3])[:500])
                    self.store.stage(jid,self.owner,'generate');continue
                if job['stage']=='package':
                    self.store.set_substage(job['project_id'], 'package', '阶段 6/6：正在基于蓝图与实测指标合成项目申报书及路演答辩材料包…')
                    report=json.loads((directory/'validation/validation.json').read_text(encoding='utf-8'))
                    self.check_report(directory,report)
                    if report.get('passed') is not True:raise FlowError('VALIDATION_FAILED','当前版本没有通过独立验证。')
                    project = self.store.get(job['project_id'])
                    if project['kind'] == 'contest-web-app-v1':
                        contract = project_contract(project)
                        if report.get('acceptance_version') != 2 or report.get('basis_hash') != contract['basis_hash']:
                            if report.get('acceptance_version') == 2:
                                raise FlowError('SPEC_CHANGED', '验收依据已变化，需要针对当前规格重新研发。')
                            self.store.stage(jid, self.owner, 'verify')
                            continue
                    artifact=self.package(job['project_id'],aid,report)
                    self.store.set_substage(job['project_id'], 'done')
                    self.store.finish(jid,self.owner,'ready',artifact=artifact);return
                raise FlowError('INVALID_STATE','未知执行阶段。')
        except FlowError as exc:
            if exc.code!='LEASE_LOST':
                try:self.store.finish(jid,self.owner,'cancelled' if exc.code=='CANCELLED' else 'blocked',str(exc))
                except FlowError:pass
        except Exception as exc:
            try:self.store.finish(jid,self.owner,'blocked',f'执行中出现 {type(exc).__name__}，记录已保留。')
            except FlowError:pass
        finally:
            stop.set();heartbeat.join(timeout=1)

    def attempt_dir(self,pid,aid):
        return self.store.root/'projects'/pid/'attempts'/aid

    def previous(self,pid,exclude=None):
        project = self.store.get(pid)
        attempts, audit = project['attempts'], project.get('recheck')
        recent_error = None
        for attempt in reversed(attempts):
            if attempt['id'] == exclude or attempt['number'] <= int(project.get('spec_data', {}).get('retry_baseline', 0)):
                continue
            path = self.attempt_dir(pid, attempt['id']) / 'source'
            if (path / 'index.html').is_file():
                feedback = audit['report'] if audit and audit['attempt_id'] == attempt['id'] else attempt['validation']
                feedback = dict(feedback or {})
                if recent_error or attempt['error']:
                    feedback['last_error'] = recent_error or attempt['error']
                return {name: (path / name).read_text(encoding='utf-8') for name in ('index.html', 'README.md')}, feedback
            recent_error = recent_error or attempt['error']
        return None, {'error': recent_error} if recent_error else None

    def recheck(self, pid, revision):
        project = self.store.get(pid)
        if project['revision'] != revision or (project.get('job') or {}).get('status') in ('queued', 'running'):
            raise FlowError('REVISION_CONFLICT', '版本已变化或正在研发，请等待后刷新。')
        for attempt in reversed(project['attempts']):
            base = self.attempt_dir(pid, attempt['id'])
            if (base / 'source-manifest.json').is_file():
                break
        else:
            raise FlowError('NO_SOURCE', '暂无可复核源码。')
        self.check_source(base)
        output = base / 'rechecks' / str(uuid.uuid4())
        report = self.verifier.verify_project(project, base / 'source', output)
        self.check_source(base)
        self.check_report(base, report)
        with self.store.tx() as db:
            self.store._project(db, pid, revision)
            db.execute('INSERT OR REPLACE INTO work_rechecks VALUES(?,?,?)',
                       (attempt['id'], project['spec_hash'], json.dumps(report, ensure_ascii=False)))
        return self.store.get(pid)

    def recover_response(self,pid):
        project=self.store.get(pid)
        aid=project['job']['attempt_id'] if project['job'] else None
        if not aid:raise FlowError('RECONCILE_STATE','项目没有待核对的调用。')
        attempt=self.store.attempt(aid)
        response=self.executor.read_response(self.store.root/attempt['response_path'])
        return self.store.reconcile_response(pid,project['revision'],aid,response['total_cost_usd'],','.join(response.get('modelUsage',{})))

    @staticmethod
    def check_report(directory,report):
        checks=report.get('checks') if isinstance(report,dict) else None
        if not checks or not all(isinstance(c,dict) and type(c.get('passed')) is bool for c in checks) or type(report.get('passed')) is not bool:
            raise FlowError('INVALID_VALIDATION','验证器报告结构无效，不能据此交付。')
        if report['passed'] and (not all(c['passed'] for c in checks) or report.get('input_hashes')!=json.loads((directory/'source-manifest.json').read_text(encoding='utf-8'))):
            raise FlowError('INVALID_VALIDATION','验证结论与检查项或源码版本不一致。')

    @staticmethod
    def check_source(directory):
        try:
            expected=json.loads((directory/'source-manifest.json').read_text(encoding='utf-8'))
            if set(expected)!={'index.html','README.md'}:raise ValueError()
            for name,value in expected.items():
                file=directory/'source'/name
                if file.is_symlink() or not file.is_file() or sha(file)!=value:raise ValueError()
        except (OSError,ValueError):
            raise FlowError('ARTIFACT_CHANGED','生成后的源码发生改变，不能沿用之前的测试或审核。') from None

    def package(self,pid,aid,report):
        base=self.attempt_dir(pid,aid);delivery=base/'delivery';delivery.mkdir(exist_ok=True)
        app=delivery/'app';app.mkdir(exist_ok=True)
        for name in ('index.html','README.md'):shutil.copyfile(base/'source'/name,app/name)
        ev=delivery/'evidence';ev.mkdir(exist_ok=True)
        atomic_json(ev/'validation.json',report)
        for name in report.get('screenshots',[]):
            if name not in ('desktop.png','mobile.png'):raise FlowError('INVALID_EVIDENCE','验证器返回了不支持的截图路径。')
            file=base/'validation'/name
            if file.is_symlink() or not file.is_file():raise FlowError('INVALID_EVIDENCE','缺少实际截图。')
            shutil.copyfile(file,ev/name)
        project=self.store.get(pid)
        atomic_json(ev/'run.json',{'project_id':pid,'attempt_id':aid,'spec_hash':project['spec_hash'],
            'kind':project['kind'],'attempts':[{k:a[k] for k in ('id','number','status','model','cost_usd','error')} for a in project['attempts']],
            'cost_basis':'executor-reported estimate, not reconciled invoice','created_at':now(),
            'submission':'not submitted; development sample'})
        verification=delivery/'verification';verification.mkdir(exist_ok=True)
        verifier=ROOT/'tools/verify-artifact.mjs'
        if verifier.is_file():shutil.copyfile(verifier,verification/'verify-artifact.mjs')
        for helper in ('business-checks.mjs', 'check-workbook.py'):
            shutil.copyfile(ROOT / 'tools' / helper, verification / helper)
        replay_args = ''
        if project['kind'] == 'contest-web-app-v1':
            shutil.copyfile(base / 'validation' / 'contract-spec.json', verification / 'contract-spec.json')
            replay_args = '--contract verification/contract-spec.json '
            for sample in report.get('sample_files', []):
                name = sample['name']
                if name not in ('sample-1.xlsx', 'sample-2.xlsx', 'sample-notes.md', 'sample-result.md', 'sample-result.txt', 'sample-result.json', 'sample-result.csv', 'sample-result.xlsx'):
                    raise FlowError('INVALID_EVIDENCE', '样本文件名无法核对。')
                src = base / 'validation' / name
                if src.is_symlink() or sha(src) != sample['sha256']:
                    raise FlowError('INVALID_EVIDENCE', '样本输出与验证版本不匹配。')
                shutil.copyfile(src, ev / name)
        shutil.copyfile(ROOT/'package.json',delivery/'package.json')
        if (ROOT/'package-lock.json').is_file():shutil.copyfile(ROOT/'package-lock.json',delivery/'package-lock.json')
        (delivery/'REPRODUCE.md').write_text(f'# 研发交付复现说明\n\n直接打开 app/index.html 使用；源码、参赛材料与测试结果分别保留。此包没有自动报名或投稿。\n\n需要重新验证时安装 Node.js 22+（Excel 回读还需 Python 3），执行 `npm ci`、`npx playwright install chromium`，再执行 `node verification/verify-artifact.mjs {replay_args}app replay-evidence`。测试输出另存，不能覆盖原证据。\n',encoding='utf-8')
        (delivery/'THIRD_PARTY.md').write_text('# 第三方许可与合规说明\n\n运行验证使用 Playwright（Apache-2.0）及 Chromium（其分发包包含独立许可声明），通过 npm lockfile 安装，不包含其二进制。未分发任何模型 API 密钥或会话。生成内容的权利与参赛可用性请结合 materials/AI_DISCLOSURE.md 与目标赛事章程核对。\n',encoding='utf-8')
        materials_meta = []
        studio_src = base / 'studio'
        if studio_src.is_dir():
            mod_out = delivery / 'src_modules'
            mod_out.mkdir(exist_ok=True)
            for mod_name in ('crowned_topic.json', 'blueprint.json', 'engine.js', 'styles.css', 'body.html', 'ui.js'):
                f_mod = studio_src / mod_name
                if f_mod.is_file():
                    shutil.copyfile(f_mod, mod_out / mod_name)
        if project.get('kind') == 'contest-web-app-v1':
            from .materials import build_submission_materials
            mat_dir = delivery / 'materials'
            mat_dir.mkdir(exist_ok=True)
            for fname, (mtitle, mbody) in build_submission_materials(project, aid, report).items():
                (mat_dir / fname).write_text(mbody, encoding='utf-8', newline='\n')
                materials_meta.append({'name': fname, 'title': mtitle})
            try:
                from .office_materials import export_office
                for fname, title in export_office(project, aid, report, mat_dir):
                    materials_meta.append({'name':fname,'title':title})
            except ImportError:
                atomic_json(mat_dir/'office-status.json', {'status':'unavailable','reason':'Install requirements-office.txt'})
        files=[]
        for path in sorted(delivery.rglob('*')):
            if path.is_file() and path.name!='manifest.json':
                files.append({'name':path.relative_to(delivery).as_posix(),'sha256':sha(path),'bytes':path.stat().st_size})
        manifest={'project_id':pid,'attempt_id':aid,'spec_hash':project['spec_hash'],'files':files}
        atomic_json(delivery/'manifest.json',manifest)
        manifest_hash=sha(delivery/'manifest.json')
        archive=base/'delivery.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
            for item in files:z.write(delivery/item['name'],item['name'])
            z.write(delivery/'manifest.json','manifest.json')
        out = {'attempt_id':aid,'manifest_hash':manifest_hash,'archive_hash':sha(archive),'files':files,
               'validation':report,'package_url':f'/api/projects/{pid}/package','preview_url':f'/api/projects/{pid}/preview'}
        if materials_meta:
            out['materials'] = materials_meta
        return out

    def verified_artifact(self,pid):
        p=self.store.get(pid);a=p['artifact']
        if p['phase'] not in ('ready','accepted') or not a:raise FlowError('NOT_READY','作品尚未通过独立验收。')
        base=self.attempt_dir(pid,a['attempt_id']);delivery=base/'delivery'
        try:
            self.check_source(base)
            if sha(delivery/'manifest.json')!=a['manifest_hash']:raise ValueError()
            manifest=json.loads((delivery/'manifest.json').read_text(encoding='utf-8'))
            if manifest['files']!=a['files'] or manifest['spec_hash']!=p['spec_hash']:raise ValueError()
            for item in a['files']:
                file=delivery/item['name']
                if not file.resolve().is_relative_to(delivery.resolve()) or file.is_symlink() or sha(file)!=item['sha256']:raise ValueError()
            if sha(base/'delivery.zip')!=a['archive_hash']:raise ValueError()
        except (OSError,ValueError,KeyError):
            raise FlowError('ARTIFACT_CHANGED','交付文件或压缩包发生改变，请勿沿用旧审核。') from None
        return p,base,delivery
