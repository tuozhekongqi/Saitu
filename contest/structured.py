"""Strict, bounded decoding and receipts for model-generated JSON."""
from contextvars import ContextVar
import json
import re

from .store import FlowError

MAX_JSON_BYTES = 4_000_000
MAX_WIRE_BYTES = 8_000_000
PROMPT_VERSION = 'saitu-development-rc5-2'
exchange = ContextVar('structured_model_exchange', default=None)

EDIT_SCHEMA = {
    'type': 'object', 'properties': {
        'edits': {'type': 'array', 'items': {
            'type': 'object', 'properties': {
                'op': {'type': 'string', 'enum': ['write', 'delete']},
                'path': {'type': 'string'},
                'before_sha256': {'type': ['string', 'null']},
                'text': {'type': ['string', 'null']},
            },
            'required': ['op', 'path', 'before_sha256', 'text'], 'additionalProperties': False,
        }},
    }, 'required': ['edits'], 'additionalProperties': False,
}
SNAPSHOT_SCHEMA = {
    'type': 'object', 'properties': {'files': {'type': 'object', 'additionalProperties': {'type': 'string'}}},
    'required': ['files'], 'additionalProperties': False,
}
README_SCHEMA = {
    'type': 'object', 'properties': {'readme': {'type': 'string'}},
    'required': ['readme'], 'additionalProperties': False,
}


class ModelResponseError(FlowError):
    def __init__(self, diagnostic, usage=None):
        super().__init__('MODEL_OUTPUT', '模型结构化响应未通过校验。', 502)
        self.diagnostic = diagnostic
        self.usage = usage


def provider_id(value):
    if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', value):
        return value
    return None


def response_receipt(result):
    reported = result.get('reported_usage') or {}
    use = {k: reported.get(k) for k in ('prompt_tokens', 'completion_tokens')}
    for key, n in use.items():
        if type(n) is not int or n < 0:
            use[key] = None
    finish = result.get('finish_reason')
    if finish not in ('stop', 'length', 'end_turn', 'stop_sequence', 'refusal', 'content_filter', 'tool_calls', 'incomplete'):
        finish = None
    timing = result.get('timing') or {}
    return dict(use, model=result.get('model'), call_id=result.get('call_id'),
                cost_usd=result.get('cost_usd'), provider_id=provider_id(result.get('provider_id')),
                timing={key: timing[key] for key in ('waiting_first_token_seconds', 'streaming_seconds')
                        if key in timing},
                finish_reason=finish,
                source='provider_reported' if None not in use.values() else 'unknown')


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelResponseError('duplicate_field')
        result[key] = value
    return result


def _invalid_number(_value):
    raise ModelResponseError('invalid_json')


def decode_module(result, usage):
    """One fixed destination only. Never reinterpret edits, tool calls or incomplete replies."""
    try:
        return decode(result, usage)
    except ModelResponseError as exc:
        if exc.diagnostic != 'invalid_json' or result.get('finish_reason') not in ('stop','end_turn'):
            raise
        import ast
        text = result['content'].strip()
        fenced = re.fullmatch(r'```(?:python|py)?[ \t]*\r?\n(.*)\r?\n```', text, re.S | re.I)
        if fenced:
            text = fenced[1]
        if not text or len(text.encode()) > 64000 or text.startswith(('{','[')):
            raise
        try:
            tree = ast.parse(text)
            compile(tree, '<module>', 'exec')
        except (SyntaxError, ValueError, RecursionError, OverflowError):
            raise exc from None
        if not any(isinstance(node, (ast.ClassDef, ast.FunctionDef)) for node in tree.body):
            raise
        return {'text': text}


def decode(result, usage, *, object_only=True):
    finish = result.get('finish_reason')
    if finish in ('refusal', 'content_filter'):
        raise ModelResponseError('refusal', usage)
    if finish in ('length', 'incomplete'):
        raise ModelResponseError('truncated', usage)
    if finish == 'tool_calls':
        raise ModelResponseError('unexpected_tool_call', usage)
    value = result.get('content')
    if not isinstance(value, str):
        raise ModelResponseError('wrong_type', usage)
    try:
        if len(value.encode('utf-8')) > MAX_JSON_BYTES:
            raise ModelResponseError('oversize', usage)
        value = value.strip()
        match = re.fullmatch(r'```(?:json)?[ \t]*\r?\n(.*)\r?\n```', value, re.S | re.I)
        if match:
            value = match[1]
        parsed = json.loads(value, object_pairs_hook=_unique_pairs, parse_constant=_invalid_number)
    except ModelResponseError as exc:
        exc.usage = usage
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise ModelResponseError('invalid_json', usage) from None
    if not isinstance(parsed, dict if object_only else (dict, list)):
        raise ModelResponseError('wrong_type', usage)
    return parsed
