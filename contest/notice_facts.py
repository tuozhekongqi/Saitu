"""Extract unconfirmed facts. Every result must point to a line of the source document."""
from datetime import date
import re

_MONTHS = 'january february march april may june july august september october november december'.split()
_MONTH_NAME = '(' + '|'.join(_MONTHS) + ')'
_DATE = re.compile(
    r'(?:(20\d\d)\s*[年./-]\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?'
    r'|(20\d\d)[./-](\d{1,2})[./-](\d{1,2})'
    r'|\b(?:' + _MONTH_NAME + r'\s+(\d{1,2})(?:st|nd|rd|th)?(?:,\s*|\s+)'
    r'|(\d{1,2})\s+' + _MONTH_NAME + r'\s+)(20\d\d)\b', re.I)
_TIMING = re.compile(
    r'(?P<submission>作品提交|材料提交|提交(?:作品|材料)|交件|上传作品|提交截止|submit\b|submission deadline)'
    r'|(?P<registration>报名|注册截止|申报时间|registration|apply by|applications? (?:close|deadline))'
    r'|(?P<event>决赛时间|答辩时间|比赛时间|活动时间|finals? (?:on|date))', re.I)
_MATERIAL = re.compile(
    r'计划书|展示文档|项目书|申报书|作品简介|项目说明|设计报告|技术(?:方案|报告)|演示|展示视频|源代码|源码|'
    r'财务报表|知识产权材料|附件清单|答辩稿|路演|架构图|视频|压缩包|PPT|\.zip|\.pdf|'
    r'pitch deck|demonstration video|demo video|architecture diagram|technical overview|written responses', re.I)
_SECTION = re.compile(r'材料(?:提交|要求|清单)|提交(?:作品|材料|内容)|作品提交要求|交付物|'
                      r'materials.{0,40}required|submit the following|submission requirements', re.I)
_BAN = re.compile(r'真实性|不得侵犯|必须为团队原创|版权声明|知识产权纠纷|严禁|未经许可|不得抄袭|与参赛材料内容一致')
_TEAM = re.compile(r'同一所院校|组队|每个?参赛队|每队|团队人数|在校(?:大学生|学生|本科生)|全日制本科生|'
                   r'仅限个人|单人参赛|不得跨校|team (?:must|size|members?|of )|eligib(?:le|ility).{0,45}students?', re.I)
_JUDGE = re.compile(r'评分标准|评审标准|评分细则|评审维度|评审要点|评分规则|占比\s*\d+|[（(]\d+\s*分[）)]|'
                    r'judges (?:assess|evaluate)|judging criteria|evaluation criteria', re.I)
_PLATFORM = re.compile(r'必须.{0,22}(?:调用|集成|接入|基于|使用)|(?:指定|须使用).{0,15}(?:平台|API|模型)|'
                       r'(?:must|required to).{0,80}(?:Azure|integrat|API|cloud service)', re.I)
_OPTIONAL = re.compile(r'若有|如有|可选|如适用|若已|已注册公司|optional|if (?:applicable|available)|may submit', re.I)


def _times(text, year):
    if re.search(r'原报名截止|发布日期|发布时间|published on', text, re.I):
        return
    parts = list(_TIMING.finditer(text))
    for i, label in enumerate(parts):
        end = parts[i + 1].start() if i + 1 < len(parts) else len(text)
        fragment = text[label.start():end]
        dates = list(_DATE.finditer(fragment))
        if not dates or re.search(r'开放报名|报名开始|开始报名|报名启动|registration opens', fragment, re.I) and len(dates) == 1:
            continue
        if len(dates) == 1 and not re.search(r'截止|截至|之前|以前|最晚|最后|时间|deadline|close|\bby\b|before', fragment, re.I):
            continue
        y, m, d, ny, nm, nd, month, day, first_day, second_month, ey = dates[-1].groups()
        y = y or ny or ey or dates[0][1] or dates[0][4] or year
        if not y:
            continue
        if month or second_month:
            m, d = _MONTHS.index((month or second_month).lower()) + 1, day or first_day
        try:
            value = date(int(y), int(m or nm), int(d or nd))
        except ValueError:
            continue
        if not (dates[-1][1] or ny or ey) and len(dates) > 1:
            start_month = dates[0][2] or dates[0][5]
            if start_month and int(start_month) > value.month:
                continue  # Ambiguous year boundary.
        yield label.lastgroup, value.isoformat()


def extract_facts(lines, title=''):
    years = set(re.findall(r'20\d{2}', title))
    year = next(iter(years)) if len(years) == 1 else None
    result, seen = [], set()
    material_until = team_until = -1
    for i, row in enumerate(lines):
        text = row['text'].strip()[:2400]
        if not text:
            continue

        def add(kind, value):
            key = kind, value
            if key not in seen and len(result) < 36:
                seen.add(key)
                result.append(dict(kind=kind, value=value, quote=text[:600], line=row['number'],
                                   conditional=bool(_OPTIONAL.search(text))))

        if re.match(r'^[一二三四五六七八九十]+、|^.{1,90}\?$', text):
            material_until = team_until = -1
        if re.search(r'组队要求|参赛资格|团队要求|team requirements', text, re.I) and len(text) < 45:
            team_until = i + 5
        if _SECTION.search(text):
            material_until = i + 10
        for kind, value in _times(text[:600], year):
            add(kind, value)
        if text.endswith(('?', '？')):
            continue
        if _TEAM.search(text) or (i <= team_until and re.search(r'跨校|同校|本科|学历|兼项|限报|不得.{0,10}队|\d+\s*[人名]', text)):
            add('team', text[:260])
        if _JUDGE.search(text):
            add('judging', text[:300])
        if _PLATFORM.search(text):
            add('platform', text[:260])
        if (_MATERIAL.search(text) and not _BAN.search(text) and '具体说明如下' not in text and
                (i <= material_until or re.search(r'(?:提交|上传|交付|文件类型|需提供|文件格式|必须提供|submit|must provide)', text, re.I))):
            add('material', text[:320])
        if len(result) >= 36:
            break
    return result
