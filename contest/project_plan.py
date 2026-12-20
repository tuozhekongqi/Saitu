"""Bind extracted evidence and reviewable engineering decisions to the project spec."""
from datetime import datetime, timedelta, timezone
import json
import re

from .intent_plan import plan_intent
from .notice_facts import extract_facts
from .preferences import MULTI_PERSON_RE, SOLO_ALLOWED_RE, SAME_SCHOOL_RE, CROSS_SCHOOL_OK_RE

_DATE_LABEL = {'registration': '报名', 'submission': '材料提交'}
_SOLO = re.compile(r'仅单人|个人参赛|单人参赛|独自参赛|只有我一人|solo entry', re.I)


def preferences(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='radar_preferences'").fetchone():
        row = db.execute('SELECT profile FROM radar_preferences WHERE singleton=1').fetchone()
        if row:
            return json.loads(row[0])
    return {}


def warnings_for(guide, profile, objective=''):
    warnings = list(guide.get('review_warnings', []))
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    solo = profile.get('team_mode') == 'solo_only' or bool(_SOLO.search(objective))
    for fact in guide.get('facts', []):
        kind, value, raw = fact['kind'], fact['value'], fact['quote']
        if kind in _DATE_LABEL and value < today:
            warnings.append(f"第 {fact['line']} 行的{_DATE_LABEL[kind]}日期 {value} 已过，请核对赛道、时区与延期通知。")
        if kind != 'team':
            continue
        if solo and (MULTI_PERSON_RE.search(raw) or re.search(
                r'(?:队|组|团队|team).{0,40}(?:[2-9]\s*[-~～至到—]\s*\d+\s*(?:人|名|members)|至少\s*[2-9]\s*[人名]|at least [2-9])', raw, re.I)
                ) and not SOLO_ALLOWED_RE.search(raw):
            warnings.append(f"第 {fact['line']} 行要求多人组队，与单人参赛冲突。")
        if profile.get('team_mode') == 'cross_school' and SAME_SCHOOL_RE.search(raw) and not CROSS_SCHOOL_OK_RE.search(raw):
            warnings.append('要求同校组队，请核对跨校资格。')
        if profile.get('identity') == 'developer' and re.search(r'全日制本科生|仅限在校|在校大学生', raw):
            warnings.append('参赛身份可能限在校学生，请核实社会开发者资格。')
    return list(dict.fromkeys(warnings))


def rule_guide(detail, profile):
    current = detail.get('current') or {}
    assessment = detail.get('assessment') or {}
    review = detail.get('review') or {}
    guide = dict(facts=extract_facts(current.get('lines') or [], detail['title']),
                 origin=current.get('origin'),
                 source_hash=current.get('text_sha256'), url=current.get('final_url'),
                 captured_at=next((r['created_at'] for r in detail['snapshots']
                                   if r['id'] == detail['current_snapshot_id']), None),
                 review_id=review.get('id') if detail.get('review_current') else None,
                 review_warnings=assessment.get('reasons', []) if assessment.get('status') == 'blocked' else [])
    guide['warnings'] = warnings_for(guide, profile)
    return guide


def outdated(db, contest):
    """Compare content and effective review, ignoring repeated identical fetches."""
    guide = contest.get('guide')
    if not guide or not contest.get('opportunity_id'):
        return False
    row = db.execute('''SELECT s.text_sha256, json_extract(s.document, '$.final_url') AS url,
                        (SELECT id FROM rule_reviews WHERE opportunity_id=o.id
                         AND text_sha256=s.text_sha256 AND source_url=json_extract(s.document, '$.final_url')
                         ORDER BY id DESC LIMIT 1) AS review_id
                        FROM opportunities o LEFT JOIN source_snapshots s ON s.id=o.current_snapshot_id
                        WHERE o.id=?''', (contest['opportunity_id'],)).fetchone()
    return not row or (row['text_sha256'], row['url'], row['review_id']) != (
        guide['source_hash'], guide['url'], guide['review_id'])


def apply_plan(proposal, opportunity, confirmed_material, route):
    from .business_spec import build_business
    objective = proposal['description']
    plan = plan_intent(objective)
    if route != 'auto':
        plan.update(route=route, manual=True, reason='根据你在修改构想时选择的路线执行。')
    proposal['plan'] = plan
    proposal['business'] = build_business(proposal)
    design = proposal['business']['design']
    if route == 'auto' and plan['route'] == 'offline' and (design['execution']['grants'] or any(
            e['transitions'] for e in design['entities'])) and not re.search(
                r'纯本地|单机|离线|纯前端|无需后端|offline', objective, re.I):
        plan.update(route='http', reason='需要按角色或事件管理业务操作，建议使用服务端集中执行变更。')
    guide = (opportunity or {}).get('rule_guide')
    facts = []
    if guide:
        facts = guide['facts']
        guide = dict(guide, warnings=list(dict.fromkeys(guide['warnings'] + warnings_for(guide, {}, objective))))
        proposal['contest']['guide'] = guide
        proposal['limitations'] = guide['warnings']
    reqs = [objective]
    if plan['route'] != 'offline':
        reqs.append('提供可操作的网页和 HTTP 接口，前端提交后从服务端读回实际状态，失败时保留输入。')
    if plan['route'] == 'integration':
        reqs.append('外部依赖通过独立适配器接入，离线演示标明数据来源和未连接状态，禁止捏造真实调用。')
    reqs.extend(dict.fromkeys(rule['behavior'] for rule in plan['rules']))
    reqs.extend(f"核对指定平台要求（原文第 {f['line']} 行）：{f['value']}" for f in facts if f['kind'] == 'platform')
    proposal['requirements'] = reqs
    deliverables = [confirmed_material] if confirmed_material else [
        ('条件项，核对适用性：' if f['conditional'] else '') + f['value'] for f in facts if f['kind'] == 'material']
    if deliverables:
        proposal['deliverables'] = list(dict.fromkeys(deliverables)) + ['辅助材料：复现说明、AI 使用记录与提交前核对单']
    else:
        app = '前后端工程源码、运行说明与核心流程演示' if plan['route'] != 'offline' else '可交互离线原型与使用说明'
        proposal['deliverables'] = [app, '项目申报书与技术方案初稿', '演示步骤、对照方案与答辩提纲',
                                    'AI 使用记录与提交前核对单']
