"""Competition authority grading (MOE 84-item whitelist, top industry/society, commercial-trap detection)."""
import re
from urllib.parse import urlsplit

# Official domains of MOE whitelist competition committees
WHITELIST_HOSTS = (
    'tiaozhanbei.net',
    'jsjds.blcu.edu.cn',
    'c4best.cn',
    'ncss.cn',
    'mcm.edu.cn',
    'dasai.lanqiao.cn',
    'lanqiao.cn',
    'ciscn.cn',
    'cnsoftbei.com',
    'ciciec.com',
    'raicom.com.cn',
    'fwwb.org.cn',
    'ncda.org.cn',
    '3dds.cn',
    'sun-ada.net',
    'chinagpc.org.cn',
    'robomaster.com',
    'robocon.com.cn',
    'aisc.cn',
    'nuedc-training.com.cn',
    'smartcar.au.tsinghua.edu.cn',
    'patest.cn',
    'gplt.patest.cn',
    'cmec.org.cn',
    'ibizsim.cn',
    'chinammc.cn',
    'cmathc.cn',
    'culsc.cn',
    'ichem.edu.cn',
    'jieti.net',
)

# Top tech company & authoritative academic society hosts
TOP_INDUSTRY_HOSTS = (
    'tianchi.aliyun.com',
    'aliyun.com',
    'modelscope.cn',
    'aistudio.baidu.com',
    'star.baidu.com',
    'baidu.com',
    'datafountain.cn',
    'ccf.org.cn',
    'huaweicloud.com',
    'huawei.com',
    'qq.com',
    'tencent.com',
    'bytedance.com',
    'volcengine.com',
    'marscode.cn',
    'xfyun.cn',
    'openatom.org',
    'openatom.cn',
    'atomgit.com',
    'kaggle.com',
    'devpost.com',
)

# Representative 84-item China Higher Education Society (CAHE / 教育部认可白名单) national university competitions
# Tuple: (canonical_name, keywords_tuple, topic_tags_tuple)
MOE_WHITELIST = (
    ('中国国际大学生创新大赛', ('中国国际大学生创新大赛', '互联网+大学生创新创业大赛', '“互联网+”大学生创新创业'), ('创新创业',)),
    ('挑战杯课外学术科技作品竞赛', ('挑战杯全国大学生课外学术科技', '挑战杯课外学术科技', '大挑', '挑战杯人工智能+专项赛', '挑战杯竞赛'), ('学术科技', '创新创业', '人工智能')),
    ('挑战杯中国大学生创业计划竞赛', ('挑战杯中国大学生创业计划', '挑战杯创业计划', '小挑'), ('创新创业',)),
    ('ACM-ICPC国际大学生程序设计竞赛', ('acm-icpc', 'icpc国际大学生程序设计', '国际大学生程序设计竞赛'), ('算法竞赛',)),
    ('中国大学生计算机设计大赛', ('中国大学生计算机设计大赛',), ('软件开发', '人工智能', '数字创意', '数据挖掘', '电子设计')),
    ('蓝桥杯全国软件和信息技术专业人才大赛', ('蓝桥杯全国软件和信息技术', '蓝桥杯大赛', '蓝桥杯个人赛', '蓝桥杯视觉艺术'), ('算法竞赛', '软件开发', '电子设计', '人工智能')),
    ('中国高校计算机大赛', ('中国高校计算机大赛', '团体程序设计天梯赛', '大数据挑战赛', '移动应用创新赛', '网络技术挑战赛', '人工智能创意赛', '智能交互创新赛', 'aigc创新赛'), ('算法竞赛', '数据挖掘', '软件开发', '人工智能', '网络安全')),
    ('全国大学生数学建模竞赛', ('全国大学生数学建模竞赛', '高教社杯全国大学生数学建模'), ('数学建模',)),
    ('全国大学生统计建模大赛', ('全国大学生统计建模大赛',), ('数学建模', '数据挖掘')),
    ('全国大学生市场调查与分析大赛', ('全国大学生市场调查与分析大赛', '正大杯全国大学生市场调查'), ('数据挖掘', '数学建模', '创新创业')),
    ('全国大学生数学竞赛', ('全国大学生数学竞赛',), ('数学建模',)),
    ('全国大学生电子设计竞赛', ('全国大学生电子设计竞赛', 'ti杯全国大学生电子设计'), ('电子设计',)),
    ('全国大学生智能汽车竞赛', ('全国大学生智能汽车竞赛', '恩智浦杯智能汽车', '飞思卡尔智能车'), ('机器人', '电子设计')),
    ('全国大学生集成电路创新创业大赛', ('全国大学生集成电路创新创业大赛', '集创赛'), ('电子设计',)),
    ('全国大学生嵌入式芯片与系统设计竞赛', ('全国大学生嵌入式芯片与系统设计竞赛', '嵌入式芯片与系统设计'), ('电子设计',)),
    ('全国大学生物联网设计竞赛', ('全国大学生物联网设计竞赛', '华为杯物联网设计'), ('电子设计', '软件开发')),
    ('全国大学生信息安全竞赛', ('全国大学生信息安全竞赛',), ('网络安全',)),
    ('全国大学生信息安全与对抗技术竞赛', ('全国大学生信息安全与对抗技术竞赛', 'iscc信息安全'), ('网络安全',)),
    ('中国软件杯大学生软件设计大赛', ('中国软件杯大学生软件设计大赛', '“中国软件杯”大学生软件设计'), ('软件开发', '人工智能')),
    ('中国大学生服务外包创新创业大赛', ('中国大学生服务外包创新创业大赛', '服创大赛'), ('软件开发', '创新创业', '人工智能')),
    ('华为ICT大赛', ('华为ict大赛', 'huawei ict competition'), ('网络安全', '软件开发', '人工智能', '电子设计')),
    ('百度之星程序设计大赛', ('百度之星程序设计大赛', '百度之星大赛'), ('算法竞赛',)),
    ('睿抗机器人开发者大赛', ('睿抗机器人开发者大赛', 'raicom'), ('机器人', '人工智能')),
    ('全国大学生机器人大赛', ('全国大学生机器人大赛', 'robomaster', 'robocon', 'robotac', '机甲大师'), ('机器人',)),
    ('中国机器人及人工智能大赛', ('中国机器人及人工智能大赛',), ('机器人', '人工智能')),
    ('中国高校智能机器人创意大赛', ('中国高校智能机器人创意大赛',), ('机器人', '人工智能')),
    ('中国机器人大赛暨RoboCup中国赛', ('robocup机器人世界杯中国赛', '中国机器人大赛暨robocup'), ('机器人',)),
    ('国际水中机器人大赛', ('国际水中机器人大赛',), ('机器人',)),
    ('全球校园人工智能算法精英大赛', ('全球校园人工智能算法精英大赛',), ('人工智能', '算法竞赛')),
    ('全国大学生电子商务创新创意及创业挑战赛', ('全国大学生电子商务“创新、创意及创业”', '电子商务三创赛', '大学生电子商务创新创意及创业'), ('创新创业',)),
    ('全国大学生节能减排社会实践与科技竞赛', ('全国大学生节能减排社会实践与科技竞赛', '大学生节能减排大赛'), ('学术科技',)),
    ('全国大学生能源经济学术创意大赛', ('全国大学生能源经济学术创意大赛',), ('学术科技', '金融科技')),
    ('全国高校数字艺术设计大赛', ('全国高校数字艺术设计大赛', '未来设计师ncda', '未来设计师·全国高校数字艺术'), ('数字创意',)),
    ('全国大学生广告艺术大赛', ('全国大学生广告艺术大赛', '大广赛'), ('数字创意',)),
    ('中国好创意暨全国数字艺术设计大赛', ('中国好创意暨全国数字艺术设计大赛',), ('数字创意',)),
    ('米兰设计周中国高校设计学科师生优秀作品展', ('米兰设计周中国高校设计学科',), ('数字创意',)),
    ('两岸新锐设计竞赛华灿奖', ('两岸新锐设计竞赛', '华灿奖'), ('数字创意',)),
    ('全国大学生工业设计大赛', ('全国大学生工业设计大赛',), ('数字创意',)),
    ('全国三维数字化创新设计大赛', ('全国三维数字化创新设计大赛', '全国3d大赛'), ('数字创意', '电子设计')),
    ('全国大学生先进成图技术与产品信息建模创新大赛', ('全国大学生先进成图技术', '成图大赛'), ('学术科技',)),
    ('全国大学生机械创新设计大赛', ('全国大学生机械创新设计大赛',), ('机器人', '电子设计')),
    ('全国大学生工程实践与创新能力大赛', ('全国大学生工程实践与创新能力大赛', '全国大学生工程训练综合能力竞赛', '工创赛'), ('机器人', '电子设计', '创新创业')),
    ('全国大学生结构设计竞赛', ('全国大学生结构设计竞赛',), ('学术科技',)),
    ('全国大学生光电设计竞赛', ('全国大学生光电设计竞赛',), ('电子设计', '学术科技')),
    ('全国大学生生物医学工程创新设计竞赛', ('全国大学生生物医学工程创新设计竞赛',), ('电子设计', '人工智能', '学术科技')),
    ('全国大学生生命科学竞赛', ('全国大学生生命科学竞赛',), ('学术科技',)),
    ('全国大学生化工设计竞赛', ('全国大学生化工设计竞赛',), ('学术科技',)),
    ('全国大学生化学实验创新设计大赛', ('全国大学生化学实验创新设计大赛',), ('学术科技',)),
    ('全国大学生金相技能大赛', ('全国大学生金相技能大赛',), ('学术科技',)),
    ('全国大学生材料热处理创新创业大赛', ('全国大学生材料热处理创新创业大赛',), ('学术科技',)),
    ('全国大学生冶金科技竞赛', ('全国大学生冶金科技竞赛',), ('学术科技',)),
    ('全国大学生水利创新设计大赛', ('全国大学生水利创新设计大赛',), ('学术科技',)),
    ('全国大学生测绘学科创新创业智能大赛', ('全国大学生测绘学科创新创业智能大赛',), ('数据挖掘', '学术科技')),
    ('全国大学生交通运输科技大赛', ('全国大学生交通运输科技大赛',), ('学术科技',)),
    ('全国大学生物流设计大赛', ('全国大学生物流设计大赛',), ('数学建模', '创新创业')),
    ('国际大学生智能农业装备创新大赛', ('国际大学生智能农业装备创新大赛',), ('机器人', '学术科技')),
    ('全国大学生物理实验竞赛', ('全国大学生物理实验竞赛',), ('学术科技',)),
    ('全国大学生地质技能竞赛', ('全国大学生地质技能竞赛',), ('学术科技',)),
    ('全国大学生油气储运工程设计大赛', ('全国大学生油气储运工程设计大赛',), ('学术科技',)),
    ('全国企业竞争模拟大赛', ('全国企业竞争模拟大赛',), ('创新创业', '金融科技')),
    ('全国高等院校数智化企业经营沙盘大赛', ('数智化企业经营沙盘大赛', '企业经营沙盘大赛'), ('创新创业', '金融科技')),
    ('学创杯全国大学生创业综合模拟大赛', ('学创杯全国大学生创业综合模拟大赛', '“学创杯”全国大学生创业综合模拟'), ('创新创业',)),
    ('全国高校商业精英挑战赛', ('全国高校商业精英挑战赛',), ('创新创业', '金融科技')),
    ('全国本科院校纳税风险管控案例大赛', ('全国本科院校纳税风险管控案例大赛',), ('金融科技',)),
    ('全国高校BIM毕业设计创新大赛', ('全国高校bim毕业设计创新大赛',), ('学术科技',)),
    ('全国大学生工业化建筑与智慧建造竞赛', ('全国大学生工业化建筑与智慧建造竞赛',), ('学术科技',)),
    ('全国大学生新媒体创意大赛', ('全国大学生新媒体创意大赛',), ('数字创意',)),
    ('外研社国才杯全国大学生外语能力大赛', ('外研社·国才杯', '外研社国才杯'), ('学术科技',)),
    ('21世纪杯全国英语演讲比赛', ('21世纪杯全国英语演讲比赛',), ('学术科技',)),
    ('全国大学生创新创业训练计划年会', ('全国大学生创新创业训练计划年会', '国创年会'), ('创新创业', '学术科技')),
    ('中华职业教育创新创业大赛', ('中华职业教育创新创业大赛',), ('创新创业',)),
)

TOP_INDUSTRY_PATTERNS = re.compile(
    r'阿里云|天池大赛|魔搭|modelscope|华为云|华为开发者大赛|昇腾ai创新大赛|鲲鹏应用创新大赛|'
    r'百度飞桨|文心一言|腾讯犀牛鸟|腾讯开悟|微信小程序应用开发赛|微信公开课|'
    r'字节跳动|火山引擎|豆包|科大讯飞.*开发者大赛|开放原子大赛|开源之夏|'
    r'ccf\s*bdci|ccf大数据与计算智能|中国计算机学会|中国人工智能学会|kaggle',
    re.I,
)

# Spoofing / non-official training qualifiers that disqualify a title from claiming MOE whitelist status
SPOOF_QUALIFIERS = re.compile(r'模拟赛|热身赛|培训班|集训营|辅导营|押题|代做|保奖|研学营')

# High-risk commercial pay-to-win / voting trap signals
HARD_TRAP_RE = re.compile(
    r'未获奖.{0,6}退费|包获奖|保拿奖|交费即可领证|付费申领纸质证书|拉票助力|转发集赞|充值投票|商业研学营'
)
FEE_CAUTION_RE = re.compile(
    r'(?:缴纳|收取|支付).{0,8}(?:评审费|参赛费|考务费|证书工本费)|(?:评审费|报名费|参赛费)[：:为]\s*\d{2,4}\s*元'
)


def _host_matches(host, suffixes):
    host = (host or '').lower().rstrip('.')
    return any(host == s or host.endswith('.' + s) for s in suffixes)


def whitelist_names_for_topics(topics):
    """Return representative MOE whitelist contest names matching user topics for targeted search."""
    if not topics:
        return ['中国国际大学生创新大赛', '挑战杯', '中国大学生计算机设计大赛', '全国大学生数学建模竞赛']
    topic_set = set(topics)
    matched = [name for name, _, tags in MOE_WHITELIST if topic_set & set(tags)]
    return matched[:6] or ['中国国际大学生创新大赛', '挑战杯']


def classify_authority(url, title, evidence_text='', source_title=''):
    """Return dict(tier, label, caution) where tier in ('whitelist', 'top_industry', 'standard', 'caution')."""
    host = urlsplit(url or '').hostname or ''
    combined_title = f'{title or ""} {source_title or ""}'
    folded_title = combined_title.casefold().replace('“', '').replace('”', '').replace('"', '')
    full_text = f'{combined_title}\n{evidence_text or ""}'

    if HARD_TRAP_RE.search(full_text):
        return {
            'tier': 'caution',
            'label': '',
            'caution': '含商业保奖或拉票收费特征，请谨慎甄别',
        }

    is_spoof = bool(SPOOF_QUALIFIERS.search(combined_title))
    matched_whitelist = False
    if not is_spoof:
        if _host_matches(host, WHITELIST_HOSTS):
            matched_whitelist = True
        else:
            for _, keywords, _ in MOE_WHITELIST:
                if any(k in folded_title for k in keywords):
                    matched_whitelist = True
                    break

    if matched_whitelist:
        return {'tier': 'whitelist', 'label': '教育部白名单', 'caution': ''}

    is_top_industry = _host_matches(host, TOP_INDUSTRY_HOSTS) or bool(TOP_INDUSTRY_PATTERNS.search(combined_title))
    if is_top_industry:
        return {'tier': 'top_industry', 'label': '头部大厂赛', 'caution': ''}

    caution = ''
    if FEE_CAUTION_RE.search(full_text):
        caution = '含收费条款，请核实主办方资质'
    return {
        'tier': 'caution' if caution else 'standard',
        'label': '',
        'caution': caution,
    }
