"""Fail-closed paid API gateway. Prices are operator supplied, never guessed."""
from contextvars import ContextVar
from contextlib import contextmanager
import hashlib
import json
from .budget_ledger import BudgetLedger, BudgetError
from .store import FlowError, money

_scope = ContextVar('model_project', default=None)

@contextmanager
def project_scope(project):
    token = _scope.set(project)
    try:
        yield
    finally:
        _scope.reset(token)

class ModelGateway:
    def __init__(self, store):
        self.store = store
        self.ledger = BudgetLedger(store.root / 'model-calls.sqlite3')

    def call(self, config, messages, requested_limit, invoke):
        from .structured import exchange, response_receipt
        _, base, model, _ = config
        project = _scope.get()
        try:
            policy = json.loads((self.store.root / 'model-budget.json').read_text(encoding='utf-8'))
            monthly = money(policy['monthly_usd'])
            research = money(policy['research_usd'])
            matches = [p for p in policy['prices'] if p['base'].rstrip('/') == base and p['model'] == model]
            if len(matches) != 1:
                raise ValueError('exactly one matching price required')
            p = matches[0]
            in_rate, out_rate = money(p['input_usd_per_million']), money(p['output_usd_per_million'])
            inp, out = p['max_input_tokens'], p['max_output_tokens']
            self.ledger.check(inp, out)
            wire_schema = (exchange.get() or {}).get('format')
            request_tokens_bound = len(json.dumps(messages, ensure_ascii=False).encode('utf-8')) + 1024
            if wire_schema:
                request_tokens_bound += len(json.dumps(wire_schema).encode('utf-8'))
            if not inp or not out or request_tokens_bound > inp:
                raise FlowError('MODEL_CONTEXT_LIMIT', f'本次请求输入预留 {request_tokens_bound}，模型档案上限 {inp}。')
            limit = out if requested_limit is None else min(out, requested_limit)
            if type(limit) is not int or limit <= 0:
                raise ValueError('invalid output limit')
            if not isinstance(p['version'], str) or not p['version'].strip():
                raise ValueError('price version required')
            version = hashlib.sha256(json.dumps([base, model, p['version'], in_rate, out_rate], ensure_ascii=False).encode()).hexdigest()
            self.ledger.ensure_price(version, model, in_rate, out_rate)
            if project:
                current = self.store.get(project['id'])
                if current['spec_hash'] != project['spec_hash']:
                    raise ValueError('project changed')
                pid, cap = current['id'], money(current['budget_limit'])
                # Conservative: prior legacy/CLI spend may include already-accounted API spend.
                cap = max(0, cap - money(current['spent']))
            else:
                pid, cap = '__research__', research
            # The price profile is a ceiling, not the size of every prompt.
            key = self.ledger.reserve(pid, version, request_tokens_bound, limit, cap, monthly, exclusive=True)
        except BudgetError as exc:
            messages = {
                'Budget exhausted: project': '项目预算不足。' if project else '独立调研预算不足。',
                'Budget exhausted: month': '本月总预算不足。',
                'Unreconciled call': '已有进行中或待对账的调用，请先核对账本。',
                'Unacknowledged provider budget overrun': '上次服务商用量超过预留，请先核对账本。',
            }
            raise FlowError('MODEL_BUDGET', messages.get(str(exc), '预算账本或价格版本冲突。')) from exc
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise FlowError('MODEL_CONFIG', '检查 model-budget.json 的模型地址、模型名、单价和输入输出配置。') from exc
        result = None
        try:
            result = invoke(limit)
            usage = result.get('reported_usage') or {}
            a, b = usage.get('prompt_tokens'), usage.get('completion_tokens')
            if type(a) is not int or type(b) is not int or a < 0 or b < 0 or usage.get('unpriced_usage'):
                raise FlowError('COST_UNKNOWN', '服务未提供可计价的完整 Token 记录；请对账。')
            overrun = a > request_tokens_bound or b > limit
            actual = self.ledger.settle(key, a, b)
        except BaseException as exc:
            self.ledger.unknown(key)
            exc.call_id = key
            if result is not None and isinstance(exc, FlowError):
                exc.usage = response_receipt(dict(result, cost_usd=None, call_id=key))
            raise
        result.update(prompt_tokens=a, completion_tokens=b, cost_usd=actual/1e6, call_id=key)
        if overrun:
            exc = FlowError('MODEL_BUDGET_OVERRUN', '实际 Token 超过预留边界，费用已记录；请核对服务。')
            exc.call_id, exc.usage = key, response_receipt(result)
            raise exc
        return result
