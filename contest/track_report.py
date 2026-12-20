"""Deterministic, source-scoped registration and requirement summaries."""
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import re


DATE = re.compile(
    r'(?<!\d)(?P<year>20\d\d)[年./-](?P<month>\d{1,2})[月./-](?P<day>\d{1,2})日?'
    r'(?:[ T]*(?P<hour>\d{1,2})[:：](?P<minute>\d{2})(?::\d{2})?)?'
)
ENROLL = re.compile(r'报名|注册参赛|registration', re.I)
CLOSE = re.compile(r'截止|截至|关闭|结束|最晚|deadline|closes?', re.I)
START = re.compile(r'开[放启始]|启动|开始|opens?|starts?', re.I)
REG_END = re.compile(r'(?:报名|注册参赛)(?:时间|日期|通道|系统|阶段|工作)?(?:[&和与及]提交)?\s*(?:已|于|正式)?\s*(?:截止|截至|关闭|结束)|(?:截止|截至).{0,4}报名|registration\s+(?:deadline|closes?|ends?)',re.I)
REG_START = re.compile(r'报名(?:时间|日期|通道|系统|阶段|工作)?(?:正式|将于|现已|已|于)?(?:开[放启始]|启动|开始)|(?:开放|启动|开始)报名|registration\s+(?:opens?|begins?|starts?)',re.I)
UNCERTAIN = re.compile(r'暂定|待定|原定|拟于|预计|延期|顺延|另行|早鸟|第[一二三四五\d]+批')
IGNORED_TITLE = re.compile(r'获奖(?:名单|公告)|获奖团队|入围(?:作品|名单)|(?:结果|赛果)(?:公示|公告)|圆满(?:落幕|举办)|申诉投诉处理结果')
ORGANIZER = re.compile(r'榜题征集|赛题征集|向.{0,6}(?:企业|单位|机构).{0,6}征集.{0,5}(?:榜题|赛题)|征集.{0,8}(?:发榜|命题)单位|邀您发榜|赛题.{0,4}招标')
LABELS = {'unknown':'报名待核实','open':'报名中','closed':'报名已截止','upcoming':'报名未开始'}
DETAILS = (
    ('AI 使用', re.compile(r'(?:允许|鼓励|可以|可使用|不得|禁止|限制|披露|注明|必须使用).{0,15}(?:生成式|AI|人工智能)|(?:AI|人工智能).{0,15}(?:披露|辅助编程|辅助创作|使用限制)',re.I)),
    ('到场要求', re.compile(r'(?:必须|须|需|要求|决赛|答辩).{0,24}(?:到场|线下|现场)|(?:现场|线下)(?:答辩|展示|决赛)|全程线上')),
    ('选拔路径', re.compile(r'校内选拔|逐级选拔|校级.{0,14}选拔|直通国赛|上推|推荐.{0,8}(?:国赛|省赛)')),
    ('资格与组队', re.compile(r'参赛对象[：:]|参赛资格[：:]|同一所|同校|跨校|每队|每个团队|个人参赛|限.{0,5}(?:在校|本科生)|在校.{0,12}(?:可|均可)(?:参|申|报)')),
    ('作品公开与复用', re.compile(r'不(?:予|得)?公开|只(?:能)?提交给|公开.{0,8}(?:仓库|代码|项目)|开源.{0,8}(?:协议|许可证)|既有作品|往届作品|赛前.{0,8}(?:代码|作品)')),
    ('提交材料', re.compile(r'(?:须|需|必须|应当|应|请|仅|要求)提交.{0,35}(?:文件|代码|材料|视频|文档|链接|作品|PPT|README)|(?:材料|提交要求|作品要求)[：:]|(?:硬件|实物)样机',re.I)),
    ('费用与须知', re.compile(r'未获奖.{0,6}退费|包获奖|保拿奖|交费即可领证|付费申领|拉票助力|转发集赞|充值投票|商业研学营|(?:缴纳|收取|支付).{0,8}(?:评审费|参赛费|考务费|证书工本费)|(?:评审费|报名费|参赛费)[：:为]\s*\d{2,4}\s*元')),
)
STAGES = (
    ('报名',ENROLL),
    ('作品提交',re.compile(r'提交|交稿|上传')),
    ('资格审核',re.compile(r'资格审核|资格审查')),
    ('决赛',re.compile(r'总决赛|决赛|终审')),
    ('初赛',re.compile(r'初赛|初审')),
    ('结果公布',re.compile(r'公布.{0,4}(?:结果|赛果)|结果发布')),
)
HEADING = re.compile(r'(?:(?:赛道[一二三四五六七八九十\d]+|[A-Z]赛道)\s*[：:、]\s*(.{1,28})|([\w +·（）()\-]{1,22}?(?:组赛道|赛道|组)))[：:]?$')
GENERIC_HEADINGS = {'大赛赛道','竞赛赛道','比赛赛道','所有赛道','各赛道','参赛组','大赛组','本赛道','本组','参赛赛道','申请加入本赛道'}
SECTION_END = re.compile(r'^(?:大赛|赛事|竞赛)(?:日程|总则|规则|简介|奖项|说明|赛道)$|^(?:奖项设置|赛事日程|通用规则|共同要求|各赛道通用|组委会|联系方式|联系我们)$')


def document_snapshot(snapshot, title=''):
    """Persist only the evidence necessary to reproduce line/page locations."""
    lines = snapshot.get('lines')
    if not isinstance(lines, list):
        lines = [{'number':n,'text':line} for n,line in enumerate(snapshot.get('text','').splitlines(),1)]
    rows = []
    for n,line in enumerate(lines,1):
        if not isinstance(line,dict) or not isinstance(line.get('text'),str):
            continue
        row = {'number':n,'text':line['text']}
        if type(line.get('page')) is int:
            row['page']=line['page']
        rows.append(row)
    url = snapshot.get('final_url') or snapshot.get('url','')
    identity = json.dumps([url,rows],ensure_ascii=False,separators=(',',':')).encode()
    return {'url':url,'version':hashlib.sha256(identity).hexdigest(),
            'title':snapshot.get('title') or title,'fetched_at':snapshot.get('fetched_at',''),
            'lines':rows,'gaps':list(snapshot.get('gaps') or []),'quality':snapshot.get('quality','')}


def point(doc,row,label,quote=None):
    evidence = row['text']
    quote = quote or evidence
    return {'label':label,'quote':quote,'evidence':evidence,'line':row['number'],
            'url':doc['url'],'version':doc['version'],**({'page':row['page']} if 'page' in row else {})}


def heading(value):
    value = re.sub(r'^(?:#+\s*|[（(]?[一二三四五六七八九十\d]+[）)、.．]\s*)','',value.strip())
    match = HEADING.fullmatch(value)
    if not match or value.rstrip('：:') in GENERIC_HEADINGS:
        return ''
    name = (match[1] or match[2]).strip()
    if re.search(r'[。；，、：:]|赛道.{1,10}赛道|赛道(?:和|与|及)|两个|推荐|分为|奖项',name):
        return ''
    return name


def classify(title, lines):
    if ORGANIZER.search(title):
        return 'organizer_call'
    if IGNORED_TITLE.search(title) and not re.search(r'同时.{0,8}(?:开放|启动)报名',title):
        return 'result'
    if re.search(r'报名|参赛通知|挑战赛|创作赛|竞赛方案|参赛须知',title):
        return 'opportunity'
    if any(ENROLL.search(row['text']) and (CLOSE.search(row['text']) or START.search(row['text'])) for row in lines):
        return 'opportunity'
    return 'unknown'


def new_track(name):
    return {'name':name,'times':[],'conditions':[]}


def add_unique(items,entry):
    key = entry['evidence'], entry['label'], (entry.get('date_evidence') or {}).get('quote')
    if not any((p['evidence'],p['label'],(p.get('date_evidence') or {}).get('quote'))==key for p in items):
        items.append(entry)


def _bounds(match, text, *, closing=False):
    year, month, day, hour, minute = match.groups()
    value = date(int(year),int(month),int(day))
    explicit = bool(hour)
    earliest = datetime.combine(value,time(int(hour or 0),int(minute or 0)))
    latest = earliest
    if closing and not explicit:
        # The publication specifies a calendar day, not a precise instant on it.
        latest = datetime.combine(value,time.max)
    offset = re.search(r'UTC\s*([+-]\d{1,2})(?::?(\d{2}))?',text,re.I)
    if '北京时间' in text or '中国标准时间' in text:
        zone = timezone(timedelta(hours=8))
    elif offset:
        sign = -1 if offset[1].startswith('-') else 1
        zone = timezone(timedelta(minutes=sign*(abs(int(offset[1]))*60+int(offset[2] or 0))))
    elif re.search(r'\bUTC\b|(?<=\d)Z\b',text,re.I):
        zone = timezone.utc
    else:
        # An unknown zone has already closed only after the last possible instant.
        return earliest.replace(tzinfo=timezone(timedelta(hours=14))),latest.replace(tzinfo=timezone(timedelta(hours=-12)))
    return earliest.replace(tzinfo=zone),latest.replace(tzinfo=zone)


def registration(times, notice_type, today=None):
    result = {'status':'unknown','label':LABELS['unknown'],'evidence':[]}
    if notice_type in ('result','organizer_call'):
        return result
    now = today or datetime.now(timezone.utc)
    day_only = type(now) is date
    if isinstance(now,datetime) and now.tzinfo is None:
        raise ValueError('Registration clock must include a time zone')
    ends, starts = {}, {}
    evidence = []
    for p in times:
        if p['label'] != '报名':
            continue
        text = p['evidence']
        if UNCERTAIN.search(text):
            return result
        # Separate unrelated dates in other stages appearing in the same sentence.
        parts = re.split(r'[；;。]',text)
        clauses = [clause for clause in parts if ENROLL.search(clause)]
        for clause in clauses:
            if re.search(r'早鸟|意向|预约|缴费|报道|报到|名单|初审结果|(?:初赛|复赛|决赛|作品|提交).{0,4}截止前',clause):
                continue
            full = (p.get('date_evidence') or {}).get('quote','')+' '+clause
            # A contiguous Chinese range shares its year (“2026年5月1日至6月1日”).
            # Never supply a year from the title or a different event.
            full = re.sub(r'(20\d\d)年(\d{1,2}月\d{1,2}日?\s*[-—~～至到]\s*)(?=\d{1,2}月)',r'\1年\2\1年',full)
            matches = list(DATE.finditer(full))
            if not matches:
                continue
            if re.search(r'[，,].*(?:提交|决赛|评审|初审|上传)',clause):
                continue
            if len(matches)>2:
                continue
            try:
                if len(matches)==2 and re.fullmatch(r'[\s—~～至到\-]+',full[matches[0].end():matches[1].start()]):
                    starts[matches[0].group()] = _bounds(matches[0],full)
                    ends[matches[1].group()] = _bounds(matches[1],full,closing=True)
                elif len(matches)==1 and REG_END.search(clause):
                    # An unparsed second date (e.g. “10月1日—11月1日”) must not turn
                    # the first parsed day into a deadline.
                    if re.search(r'(?:—|至|~|～|到|-)\s*\d{1,2}[月./]',full[matches[0].end():]):
                        continue
                    ends[matches[0].group()] = _bounds(matches[0],full,closing=True)
                elif len(matches)==1 and REG_START.search(clause):
                    starts[matches[0].group()] = _bounds(matches[0],full)
                else:
                    continue
            except (ValueError,OverflowError):
                continue
            evidence.append(p)
    if len(set(ends.values()))>1 or len(set(starts.values()))>1:
        return result
    end = next(iter(ends.values()),None)
    start = next(iter(starts.values()),None)
    if end and start and start[0]>end[1]:
        return result
    def before(bound):
        return now<bound.date() if day_only else now<bound
    def after(bound):
        return now>bound.date() if day_only else now>bound
    status = 'unknown'
    if end and after(end[1]):
        status='closed'
    elif start and before(start[0]):
        status='upcoming'
    elif start and end and (not before(start[1])) and before(end[0]):
        status='open'
    return {'status':status,'label':LABELS[status],'evidence':evidence}


def analyze_document(doc, title='', *, today=None):
    rows = doc['lines']
    names = list(dict.fromkeys(filter(None,(heading(row['text']) for row in rows))))
    title = title or doc['title']
    notice_type = classify(title,rows)
    tracks = {name:new_track(name) for name in names}
    common = new_track(title or '公告')
    active = ''
    aliases = {name:re.sub(r'组赛道$','组',name) for name in names}
    gaps = list(doc['gaps'])
    if not rows or doc['quality']=='insufficient':
        gaps.append('未取得可核验的赛事规则正文。')
    else:
        for i,row in enumerate(rows):
            text = row['text'].strip()
            if not text:
                continue
            name = heading(text)
            if name:
                active = name
                continue
            if SECTION_END.fullmatch(text):
                active=''
                continue
            mentioned = [name for name,alias in aliases.items() if alias in text]
            if len(mentioned)>1:
                continue
            owner = mentioned[0] if mentioned else active
            target = tracks.get(owner,common)
            # On multi-track pages, unscoped fields are exposed separately unless
            # the announcement explicitly says that all tracks share the rule.
            for label,rule in DETAILS:
                if rule.search(text):
                    add_unique(target['conditions'],point(doc,row,label))
            if UNCERTAIN.search(text) and ENROLL.search(text):
                add_unique(target['times'],point(doc,row,'报名'))
                continue
            label = next((label for label,rule in STAGES if rule.search(text)),None)
            if not label:
                continue
            date_row = None
            if not DATE.search(text) and i and DATE.fullmatch(rows[i-1]['text'].strip()):
                date_row = rows[i-1]
            if DATE.search(text) or date_row or re.search(r'另行通知|待定',text):
                entry = point(doc,row,label)
                if date_row:
                    entry['date_evidence'] = point(doc,date_row,'日期')
                add_unique(target['times'],entry)
    if not tracks:
        tracks[common['name']] = common
    if any(re.search(r'(?:详见|见|参见).{0,8}(?:附件|海报)|(?:日程|规则).{0,8}海报',r['text']) for r in rows):
        gaps.append('公告引用了附件或海报，需核对其中的细则。')
    for track in tracks.values():
        track['registration']=registration(track['times'],notice_type,today)
    return {'source':{k:doc[k] for k in ('url','version','fetched_at')},
            'gaps':list(dict.fromkeys(gaps)),'notice_type':notice_type,'tracks':list(tracks.values()),
            'common':common if names else None}


def analyze(snapshot, title='', *, today=None):
    return analyze_document(document_snapshot(snapshot,title),title,today=today)
