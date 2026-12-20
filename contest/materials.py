"""Compose review drafts from the approved objective and the verifier's record."""


def build_submission_materials(project, attempt_id, validation_report):
    prop = project.get('proposal') or project.get('spec_data', {}).get('proposal', {})
    contest = prop.get('contest') or {}
    title = project.get('title') or '作品'
    checks = validation_report.get('checks') or []
    passed = [c for c in checks if c.get('passed')]
    failed = [c for c in checks if not c.get('passed')]
    domain = [c for c in passed if c['name'].startswith(('domain:', 'import:', 'export:'))]
    evidence = [f"- {c['detail']}（{c['name']}）" for c in domain] or ['- 本版仅有通用检查记录。']
    objective = prop.get('description') or project.get('brief', '')
    models = sorted({a['model'] for a in project.get('attempts', []) if a.get('model')})
    rules = [f"- {c.get('label', c.get('field', '规则'))}：{c['value']}"
             for c in contest.get('criteria', []) if c.get('value') is not None]
    rules += [f"- {s['quote']}" for s in contest.get('deep_insights', []) if s.get('quote')]
    review = validation_report.get('review_items') or prop.get('requirements') or []
    pending = [f"- [ ] {r}" for r in review]
    trace = f"尝试 {attempt_id}，规格 {project.get('spec_hash', '未记录')}。详见 evidence/validation.json。"
    proposal = '\n'.join([f'# {title} · 申报书初稿', '', '## 立项目标', objective,
        '', '## 赛道依据', contest.get('title') or title, contest.get('source_url') or '独立命题', *rules,
        '', '## 已复现的能力', *evidence, '', '## 工程验证',
        f'本版检查通过 {len(passed)}/{len(checks)} 项。', trace,
        '', '## 待逐项核对的立项承诺', *pending,
        '', '## 应用效果', '待补充独立标注、实测耗时或用户试用记录。'])
    pitch = '\n'.join([f'# {title} · 路演大纲与讲稿草案', '', '## 八页大纲',
        '1. 作品名称与赛道', '2. 用户与具体任务', '3. 输入、操作和期望结果',
        '4. 现场演示一组样本', '5. 改变输入，解释结果差异', '6. 展示导出物或异常处理',
        '7. 展示验证记录与适用边界', '8. 尚待验证的需求与下一步',
        '', '## 三分钟讲稿', f'**前 30 秒**　我们希望解决的任务是：{objective}',
        '**30–100 秒**　请看本版的复现实例：', *evidence,
        '**100–150 秒**　换一份输入，核对输出和验证报告中的预期值。',
        f'**最后 30 秒**　本版记录了 {len(checks)} 项检查，具体适用范围请见以下待核对事项。', *pending[:3], trace])
    pitch += '\n\n## 评委追问\n换一份输入能否复现？请用上述样本演示，并展示同版本输出文件与验证记录。\n仍有哪些工作待核对？请逐项对照提交前清单。'
    disclosure = '\n'.join([f'# {title} · AI 使用记录', '',
        '研发尝试中记录的模型：' + ('、'.join(models) or '未记录'),
        '自动化执行内容包括生成候选作品与运行验证器。', trace,
        '', '提交前由作者补充本人实际贡献、使用工具及赛事要求的署名信息。'])
    checklist = '\n'.join([f'# {title} · 提交前核对', '', '## 赛事交付与原始要求',
        *pending, *[f"- [ ] {c['detail']}" for c in failed],
        '- [ ] 与本届官方样例逐项核对最终交付物、工具限制和截止时间。',
        '- [ ] 复核上述版本、作者分工和题目要求后完成总审。', trace])
    plan = prop.get('plan')
    if plan:
        guide = contest.get('guide') or {}
        facts = guide.get('facts', [])
        references = [f"- 第 {f['line']} 行 · {f['quote']}" for f in facts if f['kind'] in ('platform', 'judging')]
        pending_items = [f'- [ ] {item}' for item in prop.get('deliverables', [])]
        pending_items += [f'- [ ] 重新核对：{item}' for item in prop.get('limitations', [])]
        checklist += '\n\n## 当前赛项与立项清单\n' + '\n'.join(pending_items)
        demo = [f"{i}. {rule['quote']} —— {rule['demo']}" for i, rule in enumerate(plan['rules'], 1)]
        verified = []
        for row in validation_report.get('requirement_trace') or []:
            results = row.get('checks') or {}
            status = ('未通过' if any(v is False for v in results.values()) else
                      '关联检查通过' if results and all(v is True for v in results.values()) else '待核对')
            verified.append(f"- {row['source_quote']} · {row['verify']} · {status}（{', '.join(results) or '无关联记录'}）")
        comparison = '选取同一任务，对照原有做法与本版的耗时、失败次数与返工原因。记录样本量及不利结果。'
        proposal += '\n\n## 需求与同版证据\n' + '\n'.join(verified or ['逐项实测尚待补充。'])
        proposal += '\n\n## 用户价值与对照方案\n' + comparison
        if prop.get('business'):
            business = prop['business']
            design = business['design']
            scope = ['## 业务设计与目标规模', *business['scale']] if business['scale'] else ['## 业务设计']
            if design['actors']:
                scope.append('涉及角色有' + '、'.join(design['actors']) + '。')
            for entity in design['entities']:
                fields = [f['label'] + ('（隐私）' if f['private'] else '') for f in entity['fields']]
                scope.append(f"- {entity['name']} · 初始状态为{entity['initial']} · " + ('、'.join(fields) or '字段待确认'))
                scope.extend(f"  - {e['source']} → {e['target']} · {e['role'] or '待授权'} · {e['event']}"
                             for e in entity['transitions'])
            scope.extend(f"- {r['from']} {r['cardinality']} {r['to']}" for r in design['relations'])
            proposal += '\n\n' + '\n'.join(scope)
            if design['questions']:
                checklist += '\n\n## 业务设计待确认\n' + '\n'.join('- [ ] ' + q for q in design['questions'])
        if guide:
            proposal += f"\n\n## 赛项依据 · 待复核\n来源 {contest.get('source_url')}，采集时间 {guide.get('captured_at') or '未知'}。\n"
            proposal += '\n'.join(references)
        pitch = '\n'.join([f'# {title} · 演示与答辩初稿', objective, '## 现场演示建议', *demo,
                           '## 评委可能追问', *plan['questions'], *references,
                           '## 技术选择与用户价值', comparison, '## 同版本证据', trace,
                           *(verified or evidence), '## 材料与时长 · 请按赛事要求核准', *pending_items])
    return {'PROPOSAL.md': ('项目申报书', proposal), 'PITCH_OUTLINE.md': ('路演与答辩', pitch),
            'AI_DISCLOSURE.md': ('AI 使用记录', disclosure), 'SUBMISSION_CHECKLIST.md': ('赛前核对单', checklist)}
