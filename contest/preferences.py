"""Participant profile, synonym expansion, search query builder, and eligibility matching for SaiTu."""
from datetime import datetime, timezone
import json
import re

from .research import bounded_text
from .store import FlowError, encoded, now

IDENTITIES = ('any', 'undergrad', 'grad', 'developer')
FORMATS = ('any', 'online', 'offline')
TEAM_MODES = ('any', 'solo_only', 'cross_school')
DELIVERABLE_KINDS = ('software', 'algorithm', 'hardware', 'paper_plan')
REUSE_MODES = ('any', 'allow_existing', 'keep_closed')
QUALITY_TIERS = ('any', 'trusted', 'whitelist')

PROVINCES = (
    '北京', '天津', '河北', '山西', '内蒙古', '辽宁', '吉林', '黑龙江',
    '上海', '江苏', '浙江', '安徽', '福建', '江西', '山东', '河南',
    '湖北', '湖南', '广东', '广西', '海南', '重庆', '四川', '贵州',
    '云南', '西藏', '陕西', '甘肃', '青海', '宁夏', '新疆', '香港', '澳门', '台湾',
)

SYNONYM_GROUPS = (
    ('人工智能', '大模型', '人工智能 / 大模型', '智能体', 'agent', 'ai agent', 'multi-agent', '多智能体',
     'llm', '大语言模型', 'aigc', '生成式ai', 'rag', 'mcp', '计算机视觉', '多模态', 'ai应用', '人工智能+'),
    ('软件开发', '开源', '软件与开源开发', '软件', '软件设计', '应用开发', '前端', '全栈', 'web开发', 'web应用',
     '小程序', 'app开发', '开源之夏', 'open source', 'github', '软件杯', '系统开发'),
    ('算法竞赛', '程序设计', '算法程序设计', 'acm', 'icpc', 'ccpc', '蓝桥杯', '天梯赛', 'csp', 'pat', '算子', '推理优化'),
    ('数据挖掘', '大数据', '大数据与数据挖掘', '数据科学', '机器学习', '深度学习', '数据分析', '天池', 'kaggle', '泰迪杯', '市场调查'),
    ('数学建模', '统计建模', '数学与统计建模', '数模', 'cumcm', 'mcm', 'icm', 'mathorcup', '华为杯研赛', '运筹优化'),
    ('电子设计', '嵌入式', '电子 / 芯片 / 物联网', '电赛', '芯片', '集成电路', '集创赛', 'fpga', '单片机', 'eda',
     '物联网', 'iot', '硬件', '智能硬件', '通信', 'ict大赛'),
    ('机器人', '智能汽车', '机器人与智能车', '智能车', 'robomaster', 'robocon', 'raicom', '睿抗', '无人机', '具身智能', '机械臂', 'ros'),
    ('网络安全', 'CTF', '网络安全 / CTF', '信息安全', '数据安全', '强网杯', '攻防', '漏洞', '密码技术', '信安'),
    ('创新创业', '挑战杯', '创新创业 / 商赛', '互联网+', '国际大学生创新大赛', '创业计划', '三创赛', '商业精英', '揭榜挂帅', '创业大赛', '路演', '创客'),
    ('数字创意', '游戏开发', '游戏与数字创意', '游戏', '游戏创作', 'ai造游戏', '独立游戏', 'gamejam', 'game jam',
     '数字媒体', '交互设计', 'ui设计', '未来设计师', '大广赛', '数字艺术', '工业设计', '动漫'),
    ('学术科技', '节能减排', '学术科技 / 节能减排', '课外学术科技', '科技创新作品', '学术论文', '社会调查报告', '双碳', '新能源'),
    ('金融科技', '量化', '金融科技 / 量化', 'fintech', '量化交易', '金融建模', '区块链', 'web3'),
)

PRESET_TOPICS = [group[0] for group in SYNONYM_GROUPS]

LEGACY_TOPIC_MAP = {
    '人工智能 / 大模型': '人工智能',
    '软件与开源开发': '软件开发',
    '算法程序设计': '算法竞赛',
    '大数据与数据挖掘': '数据挖掘',
    '数学与统计建模': '数学建模',
    '电子 / 芯片 / 物联网': '电子设计',
    '机器人与智能车': '机器人',
    '网络安全 / CTF': '网络安全',
    '创新创业 / 商赛': '创新创业',
    '游戏与数字创意': '数字创意',
    '学术科技 / 节能减排': '学术科技',
    '金融科技 / 量化': '金融科技',
}

DEFAULT_PREFERENCES = {
    'topics': [],
    'participation_format': 'any',
    'identity': 'any',
    'quality_tier': 'any',
    'team_mode': 'any',
    'deliverables': [],
    'reuse_preference': 'any',
    'province': '',
    'school': '',
    'blocked_keywords': [],
    'active_search': True,
}

NOISE_DOMAINS = (
    'bilibili.com', 'douyin.com', 'zhihu.com', 'baike.baidu.com', 'tieba.baidu.com',
    'csdn.net', 'jianshu.com', 'sohu.com', '163.com', 'sina.com.cn', 'weibo.com',
)

STUDENT_ONLY_RE = re.compile(
    r'(?:仅限|限|须为).{0,14}(?:全日制|普通高校|高等院校|高校)?(?:在校|在读)(?:大学生|学生|本科|专科|硕|博|研究生)'
    r'|全日制非成人教育的各类高等院校在校.{0,24}均可申报'
)
OPEN_SOCIETY_RE = re.compile(r'社会(?:各界|人士|开发者)|企业(?:开发者|团队|人员)|初创企业|在职|不设(?:学历|身份|职业)|无.{0,6}职业限制')
UNDERGRAD_ONLY_RE = re.compile(r'(?:限|仅限|须为).{0,8}(?:全日制)?(?:本专科生|本科生)|作者限本专科生')
GRAD_ONLY_RE = re.compile(r'(?:限|仅限|须为).{0,8}(?:全日制)?(?:硕士|博士|硕博|研究生)')
MULTI_PERSON_RE = re.compile(
    r'(?:每队|每个团队|团队人数|参赛队伍|由同一所院校的)\s*(?:限|为|须为|不少于)?\s*(?:[2-9]|[二三四五六])'
    r'\s*(?:[-~～至到—]\s*\d+\s*)?(?:名|人)'
)
SOLO_ALLOWED_RE = re.compile(r'个人(?:或团队)?(?:形式)?参赛|单人(?:或团队)?|独立参赛|1\s*[-~～至到—]\s*\d+\s*[人名]|1\s*[人名]及以上')
SAME_SCHOOL_RE = re.compile(r'同一所(?:院校|学校|高校)|同校组队|不得跨校|限本校')
CROSS_SCHOOL_OK_RE = re.compile(r'(?:允许|可以|支持|鼓励)跨(?:校|学校|院校)')


def normalize_topics(values):
    return list(dict.fromkeys(LEGACY_TOPIC_MAP.get(v, v) for v in values if isinstance(v, str) and v.strip()))


def clean_list(values, label, item_limit=40, max_items=12):
    if not isinstance(values, list) or len(values) > max_items:
        raise FlowError('INPUT', f'{label}需为不超过 {max_items} 项的列表。', 400)
    return list(dict.fromkeys(bounded_text(v, label, item_limit) for v in values if isinstance(v, str) and v.strip()))


def validate_preferences(payload, current=None):
    base = dict(DEFAULT_PREFERENCES, **(current or {}))
    if not isinstance(payload, dict) or not (set(payload) & set(DEFAULT_PREFERENCES)):
        raise FlowError('INPUT', '偏好参数无效。', 400)

    topics = normalize_topics(clean_list(payload['topics'], '关注方向', 40, 12)) if 'topics' in payload else normalize_topics(base['topics'])
    mode = payload.get('participation_format', base['participation_format'])
    identity = payload.get('identity', base['identity'])
    quality_tier = payload.get('quality_tier', base['quality_tier'])
    team_mode = payload.get('team_mode', base['team_mode'])
    reuse = payload.get('reuse_preference', base['reuse_preference'])
    if (mode not in FORMATS or identity not in IDENTITIES or quality_tier not in QUALITY_TIERS
            or team_mode not in TEAM_MODES or reuse not in REUSE_MODES):
        raise FlowError('INPUT', '参赛形式、身份、赛事等级或组队选项无效。', 400)

    deliverables = payload.get('deliverables', base['deliverables'])
    if not isinstance(deliverables, list) or any(d not in DELIVERABLE_KINDS for d in deliverables):
        raise FlowError('INPUT', '交付物类型无效。', 400)
    deliverables = list(dict.fromkeys(deliverables))

    province = bounded_text(payload.get('province', base['province']), '省份', 20, empty=True)
    province = re.sub(r'(?:省|市|自治区|特别行政区|壮族|回族|维吾尔)$', '', province)
    if province and province not in PROVINCES:
        raise FlowError('INPUT', '请选择有效的省份名称。', 400)

    school = bounded_text(payload.get('school', base['school']), '学校', 50, empty=True)
    blocked = clean_list(payload['blocked_keywords'], '排除词', 24, 15) if 'blocked_keywords' in payload else base['blocked_keywords']
    active_search = payload.get('active_search', base['active_search'])
    if type(active_search) is not bool:
        raise FlowError('INPUT', '主动搜索开关需为布尔值。', 400)

    return {
        'topics': topics,
        'participation_format': mode,
        'identity': identity,
        'quality_tier': quality_tier,
        'team_mode': team_mode,
        'deliverables': deliverables,
        'reuse_preference': reuse,
        'province': province,
        'school': school,
        'blocked_keywords': blocked,
        'active_search': active_search,
    }


def init_preferences_table(db):
    db.execute('''CREATE TABLE IF NOT EXISTS radar_preferences(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        updated_at TEXT NOT NULL,
        profile TEXT NOT NULL
    )''')
    db.execute('INSERT OR IGNORE INTO radar_preferences VALUES(1, ?, ?)', (now(), encoded(DEFAULT_PREFERENCES)))


def read_merged_preferences(db, research_store):
    row = db.execute('SELECT updated_at, profile FROM radar_preferences WHERE singleton=1').fetchone()
    radar_prof = dict(DEFAULT_PREFERENCES, **(json.loads(row['profile']) if row and row['profile'] else {}))
    radar_prof['topics'] = normalize_topics(radar_prof.get('topics') or [])
    res = research_store.profile(db)
    rp = res['profile']
    # If research_profile was updated more recently (e.g. via /api/profile), Overlay its core fields cleanly:
    if res['revision'] > 1 and (not row or res['updated_at'] >= row['updated_at']):
        if 'topics' in rp:
            radar_prof['topics'] = normalize_topics(rp['topics'])
        fmt = rp.get('participation_format')
        if fmt is None and rp.get('online_only') is not None:
            fmt = 'online' if rp['online_only'] else 'any'
        if fmt in FORMATS:
            radar_prof['participation_format'] = fmt
        stu = rp.get('student_status')
        if stu == 'not_student':
            radar_prof['identity'] = 'developer'
        elif stu == 'student' and radar_prof['identity'] not in ('undergrad', 'grad'):
            radar_prof['identity'] = 'undergrad'
        loc = (rp.get('location') or '').strip()
        clean_loc = re.sub(r'(?:省|市|自治区|特别行政区)$', '', loc)
        if clean_loc in PROVINCES:
            radar_prof['province'] = clean_loc
    return radar_prof


def save_merged_preferences(store, research_store, payload):
    with store.tx() as db:
        current = read_merged_preferences(db, research_store)
        clean = validate_preferences(payload, current)
        stamp = now()
        db.execute('UPDATE radar_preferences SET updated_at=?, profile=? WHERE singleton=1', (stamp, encoded(clean)))
        # Sync overlapping fields into research_profile so /research and /api/profile stay 100% aligned
        cur_res = research_store.profile(db)
        rp = dict(cur_res['profile'])
        rp['topics'] = clean['topics'][:10]
        rp['participation_format'] = clean['participation_format']
        rp['online_only'] = (clean['participation_format'] == 'online')
        if clean['identity'] in ('undergrad', 'grad'):
            rp['student_status'] = 'student'
        elif clean['identity'] == 'developer':
            rp['student_status'] = 'not_student'
        else:
            rp['student_status'] = 'unknown'
        if clean['province'] or clean['school']:
            rp['location'] = ' '.join(x for x in (clean['province'], clean['school']) if x)[:80]
        else:
            rp['location'] = ''
        db.execute('UPDATE research_profile SET revision=revision+1, updated_at=?, profile=? WHERE singleton=1',
                   (stamp, encoded(rp)))
    return clean


def expand_topic(topic):
    folded = topic.strip().casefold()
    if not folded:
        return []
    terms = [folded]
    for group in SYNONYM_GROUPS:
        lowered = [g.casefold() for g in group]
        if folded in lowered or any(len(folded) >= 2 and (folded in g or g in folded) for g in lowered[:3]):
            for item in lowered:
                if item not in terms:
                    terms.append(item)
    return terms


def search_terms_for_topic(topic):
    folded = topic.strip().casefold()
    for group in SYNONYM_GROUPS:
        lowered = [g.casefold() for g in group]
        if folded in lowered:
            if folded != lowered[0] and '/' not in topic and len(topic.strip()) <= 8:
                ascii_alt = next((g for g in group[1:] if g.isascii() and ' ' not in g), '')
                return f'({topic.strip()} OR {ascii_alt})' if ascii_alt else topic.strip()
            return f'({group[0]} OR {group[1]})' if len(group) > 1 else group[0]
    return topic.strip().split('/')[0].strip()


def build_search_queries(profile, now_dt=None):
    now_dt = now_dt or datetime.now(timezone.utc)
    year = now_dt.year
    year_expr = f'{year} {year + 1}' if now_dt.month >= 10 else str(year)

    identity = profile.get('identity', 'any')
    quality_tier = profile.get('quality_tier', 'any')
    mode = profile.get('participation_format', 'any')
    team_mode = profile.get('team_mode', 'any')
    deliverables = profile.get('deliverables') or []
    topics = profile.get('topics') or []
    blocked = profile.get('blocked_keywords') or []
    province = profile.get('province', '')
    school = profile.get('school', '')

    if quality_tier == 'whitelist':
        carrier = '全国大学生 大赛 OR 竞赛'
    elif identity == 'developer':
        carrier = '黑客松 OR 开发者大赛 OR 创新大赛'
    elif identity in ('undergrad', 'grad'):
        carrier = '大学生 大赛 OR 挑战赛 OR 专项赛'
    elif 'algorithm' in deliverables and 'software' not in deliverables:
        carrier = '算法大赛 OR 挑战赛'
    else:
        carrier = '大赛 OR 黑客松 OR 挑战赛'

    modifiers = ['报名']
    if mode == 'online':
        modifiers.append('线上')
    elif mode == 'offline':
        modifiers.append('线下')
    if team_mode == 'solo_only' and identity == 'developer':
        modifiers.append('个人 OR 开发者')

    negatives = ['-获奖名单', '-结果公示', '-圆满落幕', '-中标']
    for word in blocked[:5]:
        token = re.sub(r'\s+', '', word)
        if token:
            negatives.append('-' + token)
    neg_str = ' '.join(negatives)
    mod_str = ' '.join(modifiers)

    queries = []
    if quality_tier == 'whitelist':
        from .authority import whitelist_names_for_topics
        wl_names = whitelist_names_for_topics(topics)
        for idx in range(0, min(len(wl_names), 6), 2):
            pair = ' OR '.join(f'"{n}"' for n in wl_names[idx:idx + 2])
            queries.append(f'({pair}) 报名 通知 {year_expr} {neg_str}'.strip())
    elif topics:
        for idx in range(0, min(len(topics), 6), 2):
            chunk = topics[idx:idx + 2]
            theme = ' '.join(search_terms_for_topic(t) for t in chunk)
            queries.append(f'{theme} ({carrier}) {mod_str} {year_expr} {neg_str}'.strip())
    elif identity != 'any' or deliverables or mode != 'any':
        seed = {'software': 'AI 应用 软件开发', 'algorithm': 'AI 算法 数据竞赛',
                'hardware': '智能硬件 嵌入式 机器人', 'paper_plan': '大学生 创新创业 挑战赛'}
        picked = ' '.join(seed[d] for d in deliverables[:2] if d in seed) or ('开发者 AI 编程' if identity == 'developer' else '大学生 计算机 AI')
        queries.append(f'{picked} ({carrier}) {mod_str} {year_expr} {neg_str}'.strip())

    if school:
        topic_hint = topics[0].split('/')[0] if topics else '竞赛'
        queries.append(f'{school} {topic_hint} 报名 通知 {year_expr} -获奖名单'.strip())
    elif province and identity in ('any', 'undergrad', 'grad'):
        topic_hint = topics[0].split('/')[0] if topics else '大学生 计算机'
        queries.append(f'{province} {topic_hint} 省级赛 OR 省赛 报名 通知 {year} -获奖名单'.strip())

    return list(dict.fromkeys(queries))[:4]


def evaluate_candidate(candidate, result, profile, source_title=''):
    from .authority import classify_authority
    title = candidate['title']
    facts = candidate.get('facts') or {}
    report = candidate.get('report') or {}
    tracks = report.get('tracks') or []
    all_points = [
        *(report.get('times') or []),
        *(report.get('notes') or []),
        *(p for t in tracks for p in [*(t.get('times') or []), *(t.get('conditions') or [])]),
        *((report.get('common') or {}).get('conditions') or []),
    ]
    evidence_text = ' '.join([
        title,
        report.get('name') or '',
        report.get('summary') or '',
        *facts.values(),
        *(p.get('quote', '') for p in all_points),
    ])
    folded = evidence_text.casefold()
    authority = classify_authority(candidate.get('url', ''), report.get('name') or title, evidence_text, source_title)

    for kw in profile.get('blocked_keywords') or []:
        if kw.casefold() in title.casefold():
            return f'包含排除词：{kw}', [], [], [], authority

    quality_tier = profile.get('quality_tier', 'any')
    if quality_tier == 'whitelist' and authority['tier'] != 'whitelist':
        return '非教育部白名单赛事', [], [], [], authority
    if quality_tier == 'trusted' and authority['tier'] not in ('whitelist', 'top_industry'):
        return '非白名单或头部大厂赛事', [], [], [], authority
    if authority['tier'] == 'caution' and '商业保奖' in authority['caution']:
        return authority['caution'], [], [], [], authority

    user_prov = profile.get('province', '')
    if user_prov and '省级赛通知' in title:
        prov_match = re.search(r'·\s*([^\s·]{2,8}?)省级赛通知', title)
        if prov_match:
            notice_prov = re.sub(r'(?:省|市|自治区)$', '', prov_match[1])
            if notice_prov and notice_prov != user_prov and user_prov not in notice_prov:
                return f'非所在省赛区（{notice_prov}）', [], [], [], authority

    mode = profile.get('participation_format', 'any')
    confirmed = candidate.get('confirmed') or {}
    if 'format' not in confirmed and ((mode == 'online' and result.get('mode') == 'onsite_required') or (
            mode == 'offline' and result.get('mode') == 'online_only')):
        return '参赛形式不符 · ' + facts.get('format', ''), [], [], [], authority

    identity = profile.get('identity', 'any')
    if identity == 'developer' and STUDENT_ONLY_RE.search(evidence_text) and not OPEN_SOCIETY_RE.search(evidence_text):
        return '仅限高校在校学生参赛', [], [], [], authority
    if identity == 'undergrad' and GRAD_ONLY_RE.search(evidence_text) and '本科' not in evidence_text:
        return '仅限研究生参赛', [], [], [], authority
    if identity == 'grad' and UNDERGRAD_ONLY_RE.search(evidence_text) and '研究生' not in evidence_text:
        return '仅限本专科生参赛', [], [], [], authority

    team_mode = profile.get('team_mode', 'any')
    if team_mode == 'solo_only' and MULTI_PERSON_RE.search(evidence_text) and not SOLO_ALLOWED_RE.search(evidence_text):
        return '要求多人组队参赛', [], [], [], authority
    if team_mode == 'cross_school' and SAME_SCHOOL_RE.search(evidence_text) and not CROSS_SCHOOL_OK_RE.search(evidence_text):
        return '要求同校组队（不可跨校）', [], [], [], authority

    deliverables = profile.get('deliverables') or []
    if deliverables and 'hardware' not in deliverables:
        if re.search(r'有可展示、可验证的.{0,8}硬件样机即可参赛|必须提交.{0,8}(?:硬件样机|实物样机)', evidence_text):
            return '需提供硬件样机', [], [], [], authority

    matched_topics = []
    for topic in profile.get('topics') or []:
        if any(term in folded for term in expand_topic(topic)):
            matched_topics.append(topic)

    reasons = []
    if matched_topics:
        reasons.append('方向匹配：' + '、'.join(matched_topics[:3]))
    if profile.get('school') and profile['school'] in evidence_text:
        reasons.append('命中本校：' + profile['school'])
    elif user_prov and (f'{user_prov}省' in evidence_text or f'· {user_prov}' in title):
        reasons.append(f'{user_prov}赛区')
    if (mode, result.get('mode')) in (('online', 'online_only'), ('offline', 'onsite_required')):
        reasons.append('参赛形式符合偏好')
    elif mode == 'online' and re.search(r'全程支持云参赛|全程线上|线上提交作品', evidence_text):
        reasons.append('支持线上参赛')
    if team_mode == 'solo_only' and SOLO_ALLOWED_RE.search(evidence_text):
        reasons.append('支持个人参赛')
    elif team_mode == 'cross_school' and CROSS_SCHOOL_OK_RE.search(evidence_text):
        reasons.append('允许跨校组队')

    warnings = []
    if authority['caution']:
        warnings.append(authority['caution'])
    reuse = profile.get('reuse_preference', 'any')
    if reuse == 'allow_existing' and re.search(r'不得使用赛前已有|须为赛事期间全新|往届作品不得', evidence_text):
        warnings.append('要求全新创作（限制复用旧项目）')
    elif reuse == 'keep_closed' and re.search(r'必须开源|开源许可证|公开代码仓库', evidence_text):
        warnings.append('要求开源公开代码')

    return '', matched_topics, reasons, warnings, authority
