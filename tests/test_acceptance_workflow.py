import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from contest.acceptance import project_contract, valid_cases
from contest.executor import UnifiedExecutor
from contest.materials import build_submission_materials
from contest.organizers import tianchi_article
from contest.store import Store, FlowError


class AcceptanceWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root)

    def test_planning_precedes_code_and_survives_retry_quota_change(self):
        project = self.store.create('计价器', objective='根据件数和单价计算总价')
        executor = UnifiedExecutor(Mock())
        executor.provider.chat_text.return_value = {
            'content': json.dumps({'input_format': '数量 单价', 'cases': [
                {'input': '3 件，每件 17 元', 'expected': '51'},
                {'input': '5 件，每件 17 元', 'expected': '85'}]}),
            'cost_usd': .01,
        }
        here = self.root / 'projects' / project['id'] / 'attempts'
        plan, error, cost = executor._acceptance_plan(project, here / 'first', True)
        self.assertEqual((error, cost), ('', .01))
        project['spec_data']['max_attempts'] += 3
        self.assertEqual(executor._acceptance_plan(project, here / 'second', True), (plan, '', 0))
        executor.provider.chat_text.assert_called_once()
        self.assertEqual(self.store.get(project['id'])['spec_hash'], project['spec_hash'])
        project['spec_data']['revisions'].append('新增加权算法')
        self.assertNotEqual(project_contract(project)['basis_hash'], plan['basis_hash'])

    def test_no_echo_or_missing_oracle(self):
        self.assertFalse(valid_cases([{'input': '结果 7', 'expected': '7'}] * 2))
        self.assertFalse(valid_cases([]))

    def test_materials_take_facts_from_report(self):
        project = self.store.create('测试作品', objective='读取真实表格')
        project['proposal']['blueprint'] = {'core_innovation': '年节省人工成本超200万元'}
        report = {'checks': [{'name': 'domain:sum', 'passed': True, 'detail': '本轮金额合计 20'}]}
        docs = build_submission_materials(project, 'attempt-A', report)
        body = docs['PROPOSAL.md'][1]
        self.assertIn('本轮金额合计 20', body)
        self.assertNotIn('200万元', body)
        self.assertIn('attempt-A', body)

    def test_unknown_cost_survives_retry(self):
        p = self.store.create()
        p = self.store.approve(p['id'], p['revision'], p['spec_hash'])
        self.store.start(p['id'], p['revision'])
        job = self.store.claim('test')
        attempt = self.store.reserve(job['id'], 'test')
        self.store.unknown(job['id'], 'test', attempt['id'])
        self.store.finish(job['id'], 'test', 'blocked')
        p = self.store.get(p['id'])
        with self.assertRaises(FlowError):
            self.store.prepare_retry(p['id'], p['revision'])
        self.assertEqual(self.store.get(p['id'])['unknown'], p['unknown'])

    def test_season_end_is_not_registration_deadline(self):
        _, text, _ = tianchi_article({'raceId': 17, 'raceName': '测试',
                                      'currentSeasonEnd': '2026-12-15T10:00:00Z'}, '17')
        self.assertIn('赛季结束', text)
        self.assertNotIn('报名截止', text)

    def test_acceptance_plan_self_heals_echo_or_empty_first_response(self):
        project = self.store.create('引证CT', objective='交叉比对文献元数据并输出引证健康分')
        executor = UnifiedExecutor(Mock())
        executor.provider.chat_text.side_effect = [
            {
                'content': '```json\n{"input_format":"年份与匹配度","cases":[{"input":"2024 文献A","expected":"24"},{"input":"2023 文献B","expected":"23"}]}\n```',
                'prompt_tokens': 120,
                'completion_tokens': 50,
                'cost_usd': 0.002,
            },
            {
                'content': '```json\n{"input_format":"每行：完整度|支撑度；总分=完整度*2+支撑度","cases":[{"input":"60|17","expected":"137"},{"input":"80|33","expected":"193"}]}\n```',
                'prompt_tokens': 180,
                'completion_tokens': 60,
                'cost_usd': 0.003,
            },
        ]
        here = self.root / 'projects' / project['id'] / 'attempts'
        plan, error, cost = executor._acceptance_plan(project, here / 'first', True)
        self.assertEqual(error, '')
        self.assertAlmostEqual(cost, 0.005)
        self.assertEqual(len(plan['cases']), 2)
        self.assertEqual(executor.provider.chat_text.call_count, 2)
