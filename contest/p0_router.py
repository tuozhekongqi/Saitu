"""Budget-bound routing; cross-provider selection requires explicit operator profiles."""
import json
import math
import os
import re
import time
import uuid
from urllib.parse import urlsplit
from .store import FlowError, money


def require_benchmark_model(kind, base, model):
    if (kind != 'api' or model != 'deepseek-flash' or
            base.rstrip('/') not in ('https://api.deepseek.com', 'https://api.deepseek.com/v1')):
        raise FlowError('BENCHMARK_MODEL', '真实模型测试仅允许 DeepSeek 官方 V4.1 Flash（deepseek-flash）。')


def request_cost(price, prompt_bytes, output_limit=None):
    output = price['max_output_tokens']
    if output_limit is not None:
        output = min(output, output_limit)
    units = ((prompt_bytes + 1024) * money(price['input_usd_per_million'])
             + output * money(price['output_usd_per_million']))
    return math.ceil(units / 1e6) / 1e6


def select_model(provider, difficulty, stats, prompt_bytes, remaining_usd, output_limit=None):
    kind, base, model, _ = provider.config
    if kind not in ('api','local') or not provider.is_generation_ready():
        raise FlowError('MODEL_UNAVAILABLE','多文件研发需要已配置 API 或本地模型。')
    if kind == 'local':
        return {'model':model,'base':base,'reason':'configured local model','estimated_upper_usd':None}
    try:
        policy = json.loads((provider.store.root/'model-budget.json').read_text(encoding='utf-8'))
        allowed = policy.get('routing', {}).get('models', [model])
        if not isinstance(allowed,list) or not all(isinstance(x,str) for x in allowed):
            raise ValueError()
        candidates=[]
        budget_blocked = input_blocked = False
        for p in policy['prices']:
            m=p['model']
            if m not in allowed or p['base'].rstrip('/') != base: continue
            if sum(x['model']==m and x['base'].rstrip('/')==base for x in policy['prices']) != 1: continue
            if type(p['max_input_tokens']) is not int or type(p['max_output_tokens']) is not int or p['max_output_tokens'] <= 0: continue
            if p['max_input_tokens'] < prompt_bytes + 1024:
                input_blocked = True
                continue
            estimate = request_cost(p, prompt_bytes, output_limit)
            if estimate > remaining_usd:
                budget_blocked = True
                continue
            n, passed = stats.get(m,(0,0)); confidence=(passed+1)/(n+2)
            # Historical observations are sparse; prioritize cost for simple tasks, quality for complex tasks.
            score = confidence*(2 if difficulty=='complex' else 1)- (0.15 if difficulty=='complex' else 1)*estimate/max(remaining_usd,1e-9)
            candidates.append((score, -estimate, m, estimate, n))
        if not candidates and budget_blocked:
            raise FlowError('MODEL_BUDGET', '剩余项目金额不足以预留本次请求。')
        if not candidates and input_blocked:
            raise FlowError('MODEL_CONTEXT_LIMIT', f'本次请求需要预留 {prompt_bytes+1024} 输入量，超过模型价格档案的上限。')
        if not candidates: raise ValueError()
        _,_,m,cost,n=max(candidates)
        return {'model':m,'base':base,'reason':'same-provider allowlist, conservative cost and observed acceptance','estimated_upper_usd':cost,'observations':n}
    except (OSError,KeyError,ValueError,TypeError,ArithmeticError) as exc:
        raise FlowError('MODEL_ROUTE','没有符合预算和输入限制的已定价模型。') from exc


def cross_provider_candidates(provider, difficulty, stats, prompt_bytes, remaining_usd, output_limit=None):
    """Explicit opt-in operator profiles; each credential belongs to exactly one base.
    No trial calls, silent fallback, or persistence of credentials.
    """
    from .provider import Provider
    try:
        policy=json.loads((provider.store.root/'model-budget.json').read_text(encoding='utf-8'))
    except (OSError,ValueError): return None
    routing=policy.get('routing',{})
    if 'profiles' not in routing: return None
    profiles=routing['profiles']
    try:
        if not isinstance(profiles,list) or not 1<=len(profiles)<=12:raise ValueError()
        candidates=[]; seen=set(); env_bases={}
        for x in profiles:
            if not isinstance(x,dict) or set(x)!={'base','model','key_env'}:raise ValueError()
            base,model,env=x['base'],x['model'],x['key_env']
            if not all(isinstance(v,str) and v and len(v)<=512 and not any(ord(c)<33 for c in v) for v in (base,model,env)):raise ValueError()
            base=base.rstrip('/'); url=urlsplit(base)
            if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment or url.port not in (None,443) or not re.fullmatch(r'SAITU_PROVIDER_[A-Z0-9_]+',env):raise ValueError()
            if (base,model) in seen or (env in env_bases and env_bases[env]!=base):raise ValueError()
            seen.add((base,model));env_bases[env]=base
            key=os.getenv(env,'')
            if not key.strip() or len(key)>4096 or any(ord(c)<32 for c in key):continue
            matches=[p for p in policy['prices'] if p['base'].rstrip('/')==base and p['model']==model]
            if len(matches)!=1:continue
            p=matches[0];a,b=p['max_input_tokens'],p['max_output_tokens']
            if type(a) is not int or type(b) is not int or a<prompt_bytes+1024 or b<=0:continue
            est=request_cost(p, prompt_bytes, output_limit)
            if est>remaining_usd:continue
            n,passed=stats(base).get(model,(0,0));confidence=(passed+1)/(n+2)
            score=confidence*(2 if difficulty=='complex' else 1)-(0.15 if difficulty=='complex' else 1)*est/max(remaining_usd,1e-9)
            candidates.append((score,-est,base,model,key,n))
        if not candidates:raise ValueError()
        _,neg,base,model,key,n=max(candidates,key=lambda x:x[:4])
        # Separate client: other requests cannot observe a transient config or credential.
        client=Provider(load_environment=False);client.store=provider.store;client.gateway=provider.gateway
        client.config=('api',base,model,key);client.preset=''
        return client,{'model':model,'base':base,'reason':'explicit cross-provider profiles, conservative cost and observed acceptance','estimated_upper_usd':-neg,'observations':n}
    except (OSError,KeyError,ValueError,TypeError,ArithmeticError) as exc:
        raise FlowError('MODEL_ROUTE','跨服务商配置无效或没有满足预算的模型。') from exc


def capability(client):
    path = client.store.root / 'model-capabilities.json'
    try:
        profiles = json.loads(path.read_text(encoding='utf-8'))['profiles']
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise FlowError('MODEL_CONFIG', '模型能力档案不可读。') from exc
    _, base, model, _ = client.config
    try:
        matching = [p for p in profiles if (p['base'], p['model']) == (base, model)]
        if len(matching) > 1:
            raise ValueError()
        out = matching[0] if matching else {}
        if out.get('structured', 'none') not in ('none', 'llama', 'openai'):
            raise ValueError()
        for key, minimum, maximum in (('context_tokens', 1024, 1_000_000),
                                      ('max_output_tokens', 64, 32768),
                                      ('initial_max_output_tokens', 16, 32768),
                                      ('first_token_seconds', 5, 120),
                                      ('stream_idle_seconds', 3, 90)):
            if key in out and (type(out[key]) is not int or not minimum <= out[key] <= maximum):
                raise ValueError()
        speed = out.get('output_tokens_per_second')
        if speed is not None and (type(speed) not in (float, int) or not 1 <= speed <= 1000):
            raise ValueError()
        if 'staged_generation' in out and type(out['staged_generation']) is not bool:
            raise ValueError()
        for switch in ('http_components','project_modules','module_decode','public_type_hints'):
            if switch in out and type(out[switch]) is not bool:
                raise ValueError()
        return out
    except (ValueError, TypeError, KeyError) as exc:
        raise FlowError('MODEL_CONFIG', '模型能力档案包含重复或无效配置。') from exc


def token_charge(route, receipt):
    counts = (receipt.get('prompt_tokens'), receipt.get('completion_tokens'))
    if receipt.get('source') == 'provider_reported' and all(type(x) is int and x >= 0 for x in counts):
        return sum(counts)
    return route.get('input_bound', 0) + route['output_limit']


class RoutedProvider:
    def __init__(self, provider, difficulty, stats, remaining, on_route, on_result=None, *,
                 on_receipt=None, on_progress=None, on_output=None, max_calls=12, max_seconds=540, max_tokens=120000):
        self.provider, self.store, self.difficulty = provider, provider.store, difficulty
        self.stats, self.remaining = stats, remaining
        self.on_route, self.on_result, self.on_receipt = on_route, on_result, on_receipt
        self.on_progress = on_progress
        self.on_output = on_output
        self.deadline = time.monotonic() + max_seconds
        self.max_calls, self.tokens_left = max_calls, max_tokens
        self.calls = 0
        self.candidate = None
        self.call_ids = []
        self.prior_invocations = {}

    def plan_run(self, contract, proposal, routes, receipts):
        """Allow the approved stages and bounded corrections to finish, including after recovery."""
        attempts, strategy = contract['attempts'], contract['strategy']
        calls = 8 * attempts
        if strategy == 'workspace' and contract['protocol'] == 'http' and not contract.get('starter'):
            from .http_components import application_stages, supports_components
            if supports_components(self, contract['argv']):
                layers = self.plans_modules()
                count = len(application_stages(proposal, contract['argv'][1])) + (3 if layers else 0)
                # Two tries per module, architecture and README, one bounded generation retry.
                # Trial tools, final edits and correction share six calls per repair.
                calls = 2 * (2 * count + int(layers) + 1) + 6 * (attempts - 1)
        elif strategy == 'direct':
            calls = 1
        elif strategy == 'collaborative':
            calls = max(calls, 2 * len(contract.get('scopes', [])) * attempts)
        context = capability(self.provider).get('context_tokens', 100_000)
        self.max_calls = calls
        self.calls = len(routes)
        self.prior_invocations = {}
        for route in routes:
            self.prior_invocations.setdefault(route.get('candidate_attempt'),[]).append(route['invocation'])
        self.tokens_left = calls * context - sum(
            token_charge(r, receipts.get(r['invocation'], {})) for r in routes)
        self.deadline = time.monotonic() + max(1, calls - self.calls) * 300 + 60

    def start_candidate(self, attempt):
        self.candidate = attempt
        self.call_ids = list(self.prior_invocations.get(attempt,()))

    def _chat_json(self, client, route, system, user, prompt_bytes, schema, stage, output_limit):
        from .structured import EDIT_SCHEMA, PROMPT_VERSION, exchange
        from .workspace_agent import WORKSPACE_SCHEMA, REWRITE_SCHEMA, LINE_REPAIR_SCHEMA
        workspace_format = any(schema is supported for supported in (WORKSPACE_SCHEMA, REWRITE_SCHEMA, LINE_REPAIR_SCHEMA))
        profile = capability(client)
        dialect = profile.get('structured', 'none')
        wire_format = None
        if schema and dialect == 'llama':
            wire_format = {'type': 'json_schema', 'schema': schema}
        elif (schema is EDIT_SCHEMA or workspace_format) and dialect == 'openai':
            wire_format = {'type': 'json_schema', 'json_schema': {
                'name': 'saitu_workspace' if workspace_format else 'saitu_edits',
                'strict': True, 'schema': schema,
            }}
        if wire_format:
            prompt_bytes += len(json.dumps(wire_format).encode())
        limit = profile.get('max_output_tokens', 2048)
        if self.calls == 0:
            limit = min(limit, profile.get('initial_max_output_tokens', limit))
        if output_limit is not None:
            limit = min(limit, output_limit)
        input_bound = prompt_bytes + 1024
        context_left = profile.get('context_tokens', 100000) - input_bound
        if context_left < 16:
            raise FlowError('MODEL_CONTEXT_LIMIT', '请求超过模型档案的保守上下文上限。')
        limit = min(limit, self.tokens_left - input_bound, context_left)
        left = self.deadline - time.monotonic()
        speed = profile.get('output_tokens_per_second')
        first = profile.get('first_token_seconds', 75)
        idle = profile.get('stream_idle_seconds', 30)
        if speed:
            limit = min(limit, int(speed * max(0, left - first - 5)))
        if self.calls >= self.max_calls:
            raise FlowError('MODEL_RUN_LIMIT', f'本次合同已使用全部 {self.max_calls} 次模型调用。')
        if left <= 0 or (speed and left <= first + 5):
            raise FlowError('MODEL_RUN_LIMIT', '已达到本轮研发时间上限。')
        if limit < 16:
            raise FlowError('MODEL_RUN_LIMIT', '本轮剩余 Token 或输出额度不足。')
        timeout = min(left, 300, first + limit / speed + 10) if speed else min(left, 300)
        event = {'invocation': uuid.uuid4().hex, 'candidate_attempt': self.candidate}
        module = (schema is REWRITE_SCHEMA and stage in ('component','component_repair')
                  and profile.get('module_decode', True))
        prompt_version = 'saitu-workspace-20261213' if workspace_format or stage == 'architecture' else PROMPT_VERSION
        route.update(event, single_python_module=module, prompt_version=prompt_version, output_limit=limit,
                     structured=dialect if wire_format else 'none',
                     context_limit=profile.get('context_tokens'), config_version=profile.get('version'),
                     stage=stage, input_bound=input_bound, total_seconds=round(timeout, 3), output_tokens_per_second=speed)
        self.on_route(route)
        self.calls += 1
        self.tokens_left -= input_bound + limit
        self.call_ids.append(event['invocation'])
        started = time.monotonic()
        receipt = {}
        def save_receipt(usage):
            receipt.update(usage)
            if self.on_receipt:
                self.on_receipt(dict(event, usage=usage))
        def progress(phase, timing):
            if self.on_progress:
                self.on_progress(dict(event, stage=stage, phase=phase,
                                      elapsed_seconds=round(time.monotonic() - started, 3),
                                      first_token_seconds=timing.get('streaming_seconds')))

        def save_output(content):
            if self.on_output and isinstance(content, str):
                self.on_output(event['invocation'], content)
        token = exchange.set({'bounded': True, 'receipt': save_receipt, 'output':save_output, 'limit': limit,
                              'timeout': timeout, 'deadline': min(self.deadline, started + timeout),
                              'connect_timeout': 12, 'first_timeout': first, 'idle_timeout': idle,
                              'progress': progress, 'format': wire_format, 'single_python_module': module})
        try:
            result = client.chat_json(system, user)
        except FlowError as exc:
            if self.on_result:
                self.on_result(dict(event, status='failed', failure_code=exc.code,
                                    failure_reason=getattr(exc, 'diagnostic', exc.code.lower()),
                                    usage=getattr(exc, 'usage', None) or receipt or None,
                                    call_id=getattr(exc, 'call_id', None),
                                    elapsed_seconds=round(time.monotonic() - started, 3)))
            raise
        finally:
            exchange.reset(token)
            self.tokens_left += input_bound + limit - token_charge(route, receipt)
        if self.on_result:
            self.on_result(dict(event, status='received', usage=receipt or result.get('_usage') or {},
                                elapsed_seconds=round(time.monotonic() - started, 3)))
        return result

    def uses_stages(self):
        p = self.provider
        with p._config_lock:
            return self.difficulty == 'complex' and p.config[0] == 'local' and capability(p).get('staged_generation', False)

    def uses_components(self):
        p = self.provider
        with p._config_lock:
            profile = capability(p)
            return self.difficulty == 'complex' and profile.get('http_components',
                p.config[0] == 'api' and profile.get('max_output_tokens', 2048) >= 3000)

    def plans_modules(self):
        with self.provider._config_lock:
            return capability(self.provider).get('project_modules', False)

    def type_hints(self):
        with self.provider._config_lock:
            return capability(self.provider).get('public_type_hints', True)

    def chat_json(self, system, user, *, schema=None, stage='implementation', output_limit=None):
        p = self.provider
        remaining_time = max(0, self.deadline - time.monotonic())
        if not p._config_lock.acquire(timeout=remaining_time):
            raise FlowError('MODEL_RUN_LIMIT', '等待模型配置锁已耗尽研发时限。')
        try:
            prior = p.config
            prompt_bytes = len(json.dumps([{'role':'system','content':system},{'role':'user','content':user}],
                                          ensure_ascii=False).encode())
            remaining = self.remaining()
            cross = (cross_provider_candidates(p, self.difficulty, self.stats, prompt_bytes, remaining, output_limit)
                     if prior[0] == 'api' else None)
            if cross is not None:
                client, route = cross
                return self._chat_json(client, route, system, user, prompt_bytes, schema, stage, output_limit)
            route = select_model(p, self.difficulty, self.stats(), prompt_bytes, remaining, output_limit)
            try:
                p.config = (prior[0], prior[1], route['model'], prior[3])
                return self._chat_json(p, route, system, user, prompt_bytes, schema, stage, output_limit)
            finally:
                p.config = prior
        finally:
            p._config_lock.release()
