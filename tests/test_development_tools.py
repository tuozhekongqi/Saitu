import json
import unittest
from unittest.mock import Mock

from contest.development_tools import observe, _browser_plan
from contest.isolated import IsolationError
from contest.workspace_agent import develop_workspace


def action(op, text='', match='', path='main.py'):
    return dict(op=op,path=path,text=text,match=match)


class DevelopmentTools(unittest.TestCase):
    def setUp(self):
        self.files = {'main.py':'value = 1\n','README.md':'Small Python application used for checks.'}
        self.argv = ['python','main.py']

    def test_real_check_drives_trial_and_rollback(self):
        events = []
        provider = Mock()
        provider.chat_json.side_effect = [
            dict(actions=[action('replace','(','1'),action('check')]),
            dict(actions=[action('rollback')]),
            dict(actions=[action('replace','3','1')])]
        updated,_ = develop_workspace(provider,'test',self.files,'{}',self.argv,None,on_actions=events.extend)
        self.assertEqual(updated['main.py'],'value = 3\n')
        self.assertEqual(self.files['main.py'],'value = 1\n')
        report = json.loads(provider.chat_json.call_args_list[1].args[1])['tools'][0]
        self.assertFalse(report['static_passed'])
        self.assertEqual(report['findings'][0]['line'],1)
        self.assertEqual([e['op'] for e in events],['replace','check','rollback','replace'])

    def test_check_then_finish_or_block(self):
        provider = Mock()
        provider.chat_json.side_effect = [
            dict(actions=[action('replace','4','1'),action('check')]),dict(actions=[action('finish')])]
        updated,_ = develop_workspace(provider,'test',self.files,'{}',self.argv,None)
        self.assertEqual(updated['main.py'],'value = 4\n')
        self.assertTrue(json.loads(provider.chat_json.call_args_list[1].args[1])['tools'][0]['static_passed'])
        report = observe(updated,action('build'),self.argv,'json')
        self.assertEqual(report['blocked'],'isolated_runner_unavailable')
        self.assertNotIn('exit_code',report)
        denied = Mock()
        for item in (action('test'),action('build','echo'),action('http','[{"path":"//remote","method":"GET"}]'),
                     action('browser','{"path":"https://example.org","width":350,"steps":[]}')):
            with self.assertRaises(IsolationError):
                observe(updated,item,self.argv,'http',denied)
        denied.run.assert_not_called()
        self.assertEqual(_browser_plan('{"path":"/","width":390,"steps":[["click","#submit",""]]}')['width'],390)
