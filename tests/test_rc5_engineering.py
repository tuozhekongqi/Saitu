import json
import unittest
from unittest.mock import Mock

from contest.http_components import component_issue, generate_components, module_plan
from contest.p0_router import require_benchmark_model
from contest.store import FlowError
from contest.structured import decode_module, ModelResponseError, decode
from contest.repository_map import http_surface, repository_map


class EngineeringTests(unittest.TestCase):
    def test_page_uses_reachable_response_shapes_on_resume(self):
        files = {
            'business.py': "from domain import snapshot as read\n"
                           "def dispatch(m,p,v):\n if p == '/board': return 200, read()\n return 404, {}",
            'domain.py': "raise RuntimeError('never execute')\n"
                         "def snapshot(): return {'items': [[1, None]]}\n"
                         "def unrelated(): return 'unrelated'",
        }
        provider = Mock()
        provider.plans_modules.return_value = False
        provider.chat_json.side_effect = [
            {'text': 'def render_page(path): return None'}, {'text': 'from business import dispatch'},
            {'readme': 'Run with python app.py from the project directory.'}]
        generate_components(provider, 'HTML frontend', files, '', ['python', 'app.py'], None, None, None, {})
        hints = json.loads(provider.chat_json.call_args_list[0].args[1])['http_source_hints']
        self.assertIn('/board', str(hints['business.dispatch']))
        self.assertIn('items', str(hints['domain.snapshot']))
        self.assertNotIn('unrelated', str(hints))
        self.assertLessEqual(len(json.dumps(http_surface(files, 80), ensure_ascii=False).encode()), 80)
        self.assertEqual(provider.chat_json.call_count, 3)

    def test_short_plan_fallback_is_saved_but_refusal_stops(self):
        provider = Mock(saved_plan=None)
        provider.plans_modules.return_value = True
        provider.chat_json.side_effect = ModelResponseError('truncated')
        actions = []
        stages = [('business.py', 'dispatch'), ('app.py', 'HTTP')]
        first = module_plan(provider, 'brief', stages, None, actions.extend)
        self.assertEqual(actions[0]['reason'], 'truncated')
        self.assertEqual(module_plan(provider, 'brief', stages, None, None), first)
        provider.chat_json.assert_called_once()
        provider.saved_plan = None
        provider.chat_json.side_effect = ModelResponseError('refusal')
        with self.assertRaises(ModelResponseError):
            module_plan(provider, 'brief', stages, None, None)

    def test_benchmark_targets_only_official_flash(self):
        base = 'https://api.deepseek.com/v1'
        require_benchmark_model('api', base, 'deepseek-flash')
        for config in [('local', base, 'deepseek-flash'), ('api', base, 'other'),
                       ('api', 'https://api.deepseek.com.invalid', 'deepseek-flash')]:
            with self.assertRaises(FlowError):
                require_benchmark_model(*config)

    def test_only_complete_single_module_may_use_plain_source(self):
        source = 'def dispatch(a,b,c): return a'
        for value in (source, '```python\n'+source+'\n```'):
            result = dict(content=value,finish_reason='stop')
            self.assertEqual(decode_module(result, {}), {'text':source})
            with self.assertRaises(ModelResponseError):
                decode(result,{})
        for value,reason in [(source,'length'),(source,'refusal'),('x = 3','stop'),
                             (source+'\n###\ninvalid text','stop'),('{"text":"a","text":"b"}','stop')]:
            with self.assertRaises(ModelResponseError):
                decode_module(dict(content=value,finish_reason=reason),{})

    def test_module_boundaries_and_plan_reuse(self):
        provider = Mock(saved_plan=None)
        provider.plans_modules.return_value = True
        provider.chat_json.return_value = dict(storage='storage boundaries',domain='domain invariants',
                                               integration='delegate requests')
        stages = [('business.py','API'),('app.py','server')]
        first = module_plan(provider,'project',stages,None,None)
        self.assertEqual([p for p,_ in first],['storage.py','domain.py','business.py','app.py','test_domain.py'])
        self.assertEqual(module_plan(provider,'project',stages,None,None), first)
        provider.chat_json.assert_called_once()
        self.assertTrue(component_issue('business.py','def dispatch(a,b): pass'))
        self.assertEqual(component_issue('pages.py','def bad(:')['error'],'SyntaxError')

    def test_map_parses_without_executing(self):
        result = repository_map({'domain.py':'import os\nclass Entity: pass\nraise SystemExit(1)',
                                 'test_domain.py':'from domain import Entity\nEntity()'})
        self.assertIn('Entity',str(result))
        self.assertIn('domain.py',str(result))
