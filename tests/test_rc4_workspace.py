import json
import unittest
from unittest.mock import Mock

from contest.isolated import IsolationError, mismatch_shape
from contest.multifile import json_output_locations
from contest.workspace_agent import apply_actions, develop_workspace


def action(op, path='app.py', text='', match=''):
    return {'op': op, 'path': path, 'text': text, 'match': match}


class WorkspaceActions(unittest.TestCase):
    def test_two_disjoint_edits_share_original_coordinates_and_overlap_is_atomic(self):
        files = {'app.py': 'first\nsecond\nthird\n'}
        one = action('replace', match='first', text='long first')
        two = action('replace_lines', match='3-3', text='last')
        result, _ = apply_actions(files, {'actions': [one, two]}, files, {'app.py': [(1, 3)]})
        self.assertEqual(result['app.py'], 'long first\nsecond\nlast\n')
        with self.assertRaisesRegex(IsolationError, 'overlap'):
            apply_actions(files, {'actions': [one, action('replace', match='first\nsecond', text='')]}, files)
        self.assertEqual(files['app.py'], 'first\nsecond\nthird\n')

    def test_component_retry_uses_completed_files_and_persists_new_stages(self):
        from contest.http_components import generate_components
        model = Mock()
        model.chat_json.side_effect = [{'text': 'def render_page(path): return None'},
                                      {'text': 'from business import dispatch'}, {'readme': 'Start with python web.py from this folder.'}]
        stage = Mock()
        sources, _ = generate_components(model, 'An HTML page and JSON API', {'business.py':'def dispatch(m,p,v): pass'},
                                         '', ['python','web.py'], None, stage, None, {})
        self.assertEqual(set(sources), {'business.py','pages.py','web.py','README.md'})
        self.assertEqual([c.args[0] for c in stage.call_args_list], ['component-2','component-3'])
        self.assertIn('dispatch(m, p, v)', model.chat_json.call_args_list[1].args[1])

    def test_contract_draft_rejects_unsourced_or_overlapping_cases(self):
        from contest.contract_draft import validate_draft
        from contest.store import FlowError
        quote = 'Return the input length.'
        def case(given, expected):
            return {'source_quote':quote, 'input_json':json.dumps(given), 'expected_json':json.dumps(expected)}
        draft = {'protocol':'json', 'criteria':[{'source_quote':quote,'verify':'length matches'}],
                 'development_steps':['implement input parsing'], 'defaults':[], 'open_questions':[],
                 'public':[case('ab',2)], 'held':[case('',0)]}
        image = 'python@sha256:'+'a'*64
        checked, analysis = validate_draft(draft, [quote], image)
        self.assertEqual(checked['holdout_cases'][0]['expected'], 0)
        self.assertEqual(analysis['case_sources']['held-1'], quote)
        with self.assertRaises(ValueError):
            validate_draft(draft, ['other'], image)
        with self.assertRaises(FlowError):
            validate_draft(dict(draft,held=draft['public']), [quote], image)

    def test_replace_rejects_ambiguous_anchor_and_preserves_source(self):
        files = {'app.py': 'aaa'}
        with self.assertRaisesRegex(IsolationError, 'exactly once'):
            apply_actions(files, {'actions': [action('replace', text='b', match='aa')]}, files)
        self.assertEqual(files, {'app.py': 'aaa'})

    def test_unsafe_or_uninspected_paths_are_rejected(self):
        files = {'app.py': 'print(1)', 'private.py': 'print(2)'}
        for requested in (action('read', '../outside'), action('write', 'private.py', 'print(3)')):
            with self.subTest(requested=requested), self.assertRaises(IsolationError):
                apply_actions(files, {'actions': [requested]}, {'app.py'})

    def test_search_then_patch_is_separate_and_audited(self):
        files = {'app.py': 'import parser\nprint(parser.read())',
                 'input.py': 'unused = True', 'parser.py': 'def read():\n    return 1\n'}
        provider = Mock()
        provider.chat_json.side_effect = [
            {'actions': [action('search', 'parser.py', match='return')]},
            {'actions': [action('replace', 'parser.py', 'return 2', 'return 1')]},
        ]
        audit = Mock()
        updated, _ = develop_workspace(
            provider, 'approved request', files, '{}', ['python', 'app.py'], None, on_actions=audit)
        self.assertEqual(updated['parser.py'], 'def read():\n    return 2\n')
        self.assertEqual(updated['app.py'], files['app.py'])
        first, second = [json.loads(call.args[1]) for call in provider.chat_json.call_args_list]
        self.assertNotIn('parser.py', first['inspected'])
        self.assertEqual(second['observations'], [{'path': 'parser.py', 'matches': [
            {'line': 2, 'text': '    return 1'}]}])
        self.assertEqual(audit.call_count, 2)
        self.assertEqual(audit.call_args.args[0], [{'op': 'replace', 'path': 'parser.py'}])

    def test_mixed_inspection_and_edit_never_applies_partially(self):
        files = {'app.py': 'print(1)'}
        with self.assertRaisesRegex(IsolationError, 'separate turn'):
            apply_actions(files, {'actions': [action('read'), action('replace', text='2', match='1')]}, files)
        self.assertEqual(files['app.py'], 'print(1)')

    def test_public_shape_hint_contains_no_expected_or_received_values(self):
        hint = mismatch_shape([{'body': {'amount': True}}], [{'body': {'amount': 914}}])
        self.assertEqual(hint, {'path': (0, 'body', 'amount'), 'reason': 'type',
                                'actual_type': 'bool', 'expected_type': 'int'})

    def test_static_finding_focuses_late_line_and_patch_must_stay_in_view(self):
        source = '# ' + 'x'*80 + '\n'
        source = source*54 + 'print(1]\n' + source*20
        files = {'app.py': source}
        provider = Mock()
        provider.chat_json.return_value = {'actions': [action('replace_lines', text='print(1)', match='55-55')]}
        failure = json.dumps({'findings': [{'file': 'app.py', 'line': 55, 'rule': 'Python syntax error'}]})
        fixed, _ = develop_workspace(provider, 'contract', files, failure, ['python', 'app.py'], None)
        snippet = json.loads(provider.chat_json.call_args.args[1])['inspected']['app.py']
        self.assertEqual(snippet['start'], 47)
        self.assertIn('print(1]', snippet['text'])
        self.assertEqual(fixed['app.py'].splitlines()[54], 'print(1)')
        with self.assertRaisesRegex(IsolationError, 'shown excerpt'):
            apply_actions(files, {'actions': [action('replace_lines', text='pass', match='20-20')]},
                          {'app.py'}, {'app.py': [(47, 75)]})

    def test_fallback_rewrites_only_the_selected_complete_source(self):
        files = {'app.py': 'print(False)', 'README.md': 'Use python app.py', 'helpers.py': 'keep = True'}
        provider = Mock()
        provider.chat_json.return_value = {'text': 'print("false")'}
        audit = Mock()
        fixed, _ = develop_workspace(provider, 'contract', files, '{}', ['python', 'app.py'], None,
                                     on_actions=audit, fallback=True)
        self.assertEqual(fixed, {**files, 'app.py': 'print("false")'})
        self.assertEqual(provider.chat_json.call_args.kwargs['stage'], 'repair_rewrite')
        self.assertEqual(json.loads(provider.chat_json.call_args.args[1])['target'], 'app.py')
        audit.assert_called_once_with([{'op': 'write', 'path': 'app.py'}])

    def test_long_file_fallback_only_replaces_visible_lines(self):
        src = '# ' + 'x'*80 + '\n'
        files = {'app.py': src*54 + 'print(result)\n' + src*20}
        provider = Mock()
        provider.chat_json.return_value = {'start': 55, 'end': 55, 'text': 'print(json.dumps(result))'}
        findings = json_output_locations(files, output_failure=True)
        fixed, _ = develop_workspace(provider, 'contract', files, json.dumps({'findings': findings}),
                                     ['python', 'app.py'], None, fallback=True)
        self.assertEqual(fixed['app.py'], src*54 + 'print(json.dumps(result))\n' + src*20)
        self.assertEqual(provider.chat_json.call_args.kwargs['stage'], 'repair_lines')
        self.assertEqual(json_output_locations(fixed, output_failure=True), [])
        provider.chat_json.return_value['start'] = 1
        with self.assertRaisesRegex(IsolationError, 'shown excerpt'):
            develop_workspace(provider, 'contract', files, json.dumps({'findings': findings}),
                              ['python', 'app.py'], None, fallback=True)
