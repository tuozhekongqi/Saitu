"""Read public organizer records while keeping the organizer page as provenance."""
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
import json
import re
from urllib.parse import urldefrag, urljoin, urlsplit

from .store import FlowError


MODELSCOPE_HOSTS = {'modelscope.cn', 'www.modelscope.cn'}
TIANCHI_HOSTS = {'tianchi.aliyun.com'}
DATAFOUNTAIN_HOSTS = {'www.datafountain.cn', 'datafountain.cn'}
AISTUDIO_HOSTS = {'aistudio.baidu.com'}
FOUR_C_HOST = 'jsjds.blcu.edu.cn'
BEIJING = timezone(timedelta(hours=8))


def _strip_html(raw_html):
    if not isinstance(raw_html, str) or not raw_html.strip():
        return ''
    text = re.sub(r'<(?:br|p|div|li|tr|h[1-6])\b[^>]*>', '\n', raw_html, flags=re.I)
    text = re.sub(r'</(?:p|div|li|tr|h[1-6])>', '\n', text, flags=re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = (text.replace('&nbsp;', ' ').replace('&amp;', '&')
            .replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"'))
    cleaned = []
    for raw_ln in text.splitlines():
        ln = re.sub(r'^(?:[>#*•·▪\-—]+\s*)+', '', ' '.join(raw_ln.split())).strip()
        if ln:
            cleaned.append(ln)
    return '\n'.join(cleaned)


PRACTICE_TITLE_RE = re.compile(r'赛后评测|练习赛|新人赛|入门赛|学习赛|长期赛|教学赛|训练营|\bbaseline\b', re.I)


def is_evergreen_practice(title, start_str='', end_str='', now_year=None):
    if PRACTICE_TITLE_RE.search(title or ''):
        return True
    year = now_year or datetime.now(BEIJING).year
    sy = int(start_str[:4]) if isinstance(start_str, str) and len(start_str) >= 4 and start_str[:4].isdigit() else None
    ey = int(end_str[:4]) if isinstance(end_str, str) and len(end_str) >= 4 and end_str[:4].isdigit() else None
    # Multi-year evergreen sandboxes started >=2 years ago or parked at 2099 from past years
    if sy and sy <= year - 2 and (ey is None or ey >= year):
        return True
    if sy and sy <= year - 1 and ey and ey >= year + 10:
        return True
    return False


def _iso_to_bj(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    s = value.strip()
    if s.endswith('Z'):
        try:
            dt = datetime.fromisoformat(s[:-1] + '+00:00').astimezone(BEIJING)
            return f'{dt:%Y-%m-%d %H:%M}'
        except ValueError:
            pass
    m = re.match(r'(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})(?:\s+(\d{1,2}:\d{2}))?', s)
    if m:
        hm = f' {m[4]}' if m[4] else ''
        return f'{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}{hm}'
    return s


def tianchi_id(url):
    parts = urlsplit(url)
    match = re.fullmatch(r'/competition/entrance/(\d{1,12})(?:/[^/]*)?/?', parts.path)
    return match[1] if match and parts.hostname in TIANCHI_HOSTS else ''


def datafountain_id(url):
    parts = urlsplit(url)
    match = re.fullmatch(r'/competitions/(\d{1,12})/?', parts.path)
    return match[1] if match and parts.hostname in DATAFOUNTAIN_HOSTS else ''


def aistudio_id(url):
    parts = urlsplit(url)
    match = re.fullmatch(r'/competition/detail/(\d{1,12})(?:/[^/]*)?/?', parts.path)
    return match[1] if match and parts.hostname in AISTUDIO_HOSTS else ''


def tianchi_listing(raw):
    try:
        reply = json.loads(raw)
        races = reply['data']['list']
    except (ValueError, KeyError, TypeError):
        raise FlowError('SOURCE_TIANCHI', '阿里云天池赛事列表格式已变化。', 502) from None
    entries = []
    for r in races if isinstance(races, list) else []:
        if not isinstance(r, dict):
            continue
        rid = str(r.get('raceId', ''))
        title = str(r.get('raceName') or '').strip()
        if not re.fullmatch(r'\d{1,12}', rid) or not title or re.search(r'赛后评测|练习赛|新人赛', title):
            continue
        start = _iso_to_bj(str(r.get('currentSeasonStart') or ''))
        end = _iso_to_bj(str(r.get('currentSeasonEnd') or ''))
        if is_evergreen_practice(title, start, end):
            continue
        entries.append((f'https://tianchi.aliyun.com/competition/entrance/{rid}', {
            'title': title[:160],
            'listing_start': start or None,
            'listing_deadline': None,
            'record': r,
        }))
    return entries


def tianchi_article(record, race_id):
    if not isinstance(record, dict) or str(record.get('raceId')) != str(race_id):
        raise FlowError('SOURCE_TIANCHI', '未找到对应的天池赛事记录。', 422)
    title = str(record.get('raceName') or '').strip()
    lines = [title]
    start = _iso_to_bj(str(record.get('currentSeasonStart') or ''))
    end = _iso_to_bj(str(record.get('currentSeasonEnd') or ''))
    if start and end:
        lines.append(f'赛季时间：{start} 至 {end}（北京时间）')
    elif end:
        lines.append(f'赛季结束：{end}（北京时间）')
    if record.get('needStudent'):
        lines.append('参赛对象：仅限全日制高等院校在校学生参赛。')
    lines.append('参赛形式：全程线上提交作品与评测。')
    bonus = record.get('bonus')
    if isinstance(bonus, (int, float)) and bonus > 0:
        lines.append(f'赛事奖金：{int(bonus)} {record.get("currency") or "RMB"}')
    brief = _strip_html(str(record.get('brief') or ''))
    if brief:
        lines.append(brief)
    return title, '\n'.join(lines), []


def datafountain_listing(raw):
    try:
        reply = json.loads(raw)
        items = reply['cmpt']['competitions']
    except (ValueError, KeyError, TypeError):
        raise FlowError('SOURCE_DATAFOUNTAIN', 'DataFountain 赛事列表格式已变化。', 502) from None
    entries = []
    for c in items if isinstance(items, list) else []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get('id', ''))
        title = str(c.get('title') or '').strip()
        if not re.fullmatch(r'\d{1,12}', cid) or not title:
            continue
        start = _iso_to_bj(str(c.get('startTime') or ''))
        end = _iso_to_bj(str(c.get('endTime') or ''))
        if is_evergreen_practice(title, start, end):
            continue
        entries.append((f'https://www.datafountain.cn/competitions/{cid}', {
            'title': title[:160],
            'listing_start': start or None,
            'listing_deadline': end or None,
        }))
    return entries


def datafountain_article(raw, cid):
    try:
        data = json.loads(raw)
    except ValueError:
        raise FlowError('SOURCE_DATAFOUNTAIN', 'DataFountain 赛事详情解析失败。', 502) from None
    if not isinstance(data, dict) or str(data.get('id')) != str(cid):
        raise FlowError('SOURCE_DATAFOUNTAIN', 'DataFountain 赛事编号无法核对。', 422)
    title = str(data.get('title') or '').strip()
    lines = [title]
    start = _iso_to_bj(str(data.get('startTime') or ''))
    end = _iso_to_bj(str(data.get('endTime') or ''))
    if data.get('isOpenSignup') and start and end:
        lines.append(f'报名时间：{start} 至 {end}（北京时间）')
    elif end:
        lines.append(f'截止时间：{end}（北京时间）')
    max_team = data.get('maxTeamSize')
    if isinstance(max_team, int) and max_team >= 1:
        if max_team == 1:
            lines.append('组队要求：仅限个人单人参赛（1人）。')
        else:
            lines.append(f'组队要求：支持个人或团队形式参赛（1-{max_team}人）。')
    lines.append('参赛形式：线上提交作品与评测。')
    reward = str(data.get('reward') or data.get('totalBonus') or '').strip()
    if reward and reward != '0':
        lines.append(f'奖金设置：{reward}')
    for sched in data.get('schedules') or []:
        if isinstance(sched, dict) and sched.get('name'):
            st = _iso_to_bj(str(sched.get('startTime') or sched.get('time') or ''))
            ed = _iso_to_bj(str(sched.get('endTime') or ''))
            span = f'{st} 至 {ed}' if (st and ed) else (st or ed)
            if span:
                lines.append(f'{sched["name"]}：{span}')
    desc = _strip_html(str(data.get('cmptDescription') or ''))
    if desc:
        lines.append(desc[:8000])
    return title, '\n'.join(lines), []


def aistudio_listing(raw, min_year=2025):
    try:
        reply = json.loads(raw)
        items = reply['result']['data']
    except (ValueError, KeyError, TypeError):
        raise FlowError('SOURCE_AISTUDIO', '飞桨赛事列表格式已变化。', 502) from None
    entries = []
    for m in items if isinstance(items, list) else []:
        if not isinstance(m, dict) or m.get('routine') == 1:
            continue
        mid = str(m.get('id') or '')
        title = str(m.get('matchName') or '').strip()
        if not re.fullmatch(r'\d{1,12}', mid) or not title:
            continue
        start = _iso_to_bj(str(m.get('startTime') or ''))
        end = _iso_to_bj(str(m.get('endTime') or ''))
        if start and start[:4].isdigit() and int(start[:4]) < min_year:
            continue
        entries.append((f'https://aistudio.baidu.com/competition/detail/{mid}', {
            'title': title[:160],
            'listing_start': start or None,
            'listing_deadline': end or None,
        }))
    return entries


def aistudio_article(raw, mid):
    try:
        reply = json.loads(raw)
        data = reply['result']
    except (ValueError, KeyError, TypeError):
        raise FlowError('SOURCE_AISTUDIO', '飞桨赛事详情解析失败。', 502) from None
    if not isinstance(data, dict) or str(data.get('id')) != str(mid):
        raise FlowError('SOURCE_AISTUDIO', '飞桨赛事编号无法核对。', 422)
    title = str(data.get('matchName') or '').strip()
    lines = [title]
    start = _iso_to_bj(str(data.get('startTime') or ''))
    end = _iso_to_bj(str(data.get('endTime') or ''))
    if start and end:
        lines.append(f'报名时间：{start} 至 {end}（北京时间）')
    limit = data.get('teamUserLimit')
    if isinstance(limit, int) and limit >= 1:
        lines.append('组队要求：仅限单人参赛。' if limit == 1 else f'组队要求：个人或团队形式参赛均可（1-{limit}人）。')
    lines.append('参赛形式：全程线上提交作品。')
    if data.get('reward'):
        lines.append(f'奖励设置：{data["reward"]}')
    if data.get('matchAbs'):
        lines.append(_strip_html(str(data['matchAbs'])))
    for proc in data.get('processList') or []:
        if isinstance(proc, dict) and proc.get('processName'):
            ps = _iso_to_bj(str(proc.get('startTime') or ''))
            pe = _iso_to_bj(str(proc.get('endTime') or ''))
            if ps or pe:
                lines.append(f'{proc["processName"]}：{ps} 至 {pe}'.strip(' 至'))
    body = _strip_html(str(data.get('matchContent') or ''))
    if body:
        lines.append(body[:8000])
    return title, '\n'.join(lines), []


def modelscope_id(url):
    parts = urlsplit(url)
    match = re.fullmatch(r'/events/(\d{1,12})(?:/[^/]*)?/?', parts.path)
    return match[1] if match and parts.hostname in MODELSCOPE_HOSTS else ''


def _api_data(raw):
    try:
        reply = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        reply = None
    if not isinstance(reply, dict) or reply.get('Success') is not True or not isinstance(reply.get('Data'), dict):
        raise FlowError('SOURCE_MODEL_SCOPE', '魔搭公开接口未返回活动资料，请稍后重试。', 502)
    return reply['Data']


def _time_value(value):
    try:
        seconds = int(value)
        if seconds <= 0:
            return None
        return datetime.fromtimestamp(seconds, BEIJING)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def modelscope_listing(raw):
    data = _api_data(raw)
    races = data.get('Races')
    if not isinstance(races, list):
        raise FlowError('SOURCE_MODEL_SCOPE', '魔搭赛事目录格式已变化。', 502)
    entries = []
    for race in races:
        if not isinstance(race, dict) or race.get('EventType') != 'competition':
            continue
        title = race.get('Title')
        event_id = str(race.get('Id', ''))
        if not re.fullmatch(r'\d{1,12}', event_id) or not isinstance(title, str) or not title.strip():
            continue
        deadline = _time_value(race.get('RegistrationDeadline'))
        start = _time_value(race.get('SignUpStart'))
        entries.append((f'https://modelscope.cn/events/{event_id}', {
            'title': title.strip()[:160], 'listing_deadline': deadline.isoformat() if deadline else None,
            'listing_start': start.isoformat() if start else None}))
    count = data.get('TotalCount')
    return entries, count if type(count) is int else len(entries)


def _rich_text(node, fragments, media, depth=0):
    if isinstance(node, str):
        fragments.append(node)
        return
    if depth > 64 or not isinstance(node, list) or len(node) < 2:
        return
    tag, attrs = node[:2]
    if not isinstance(tag, str) or not isinstance(attrs, dict):
        return
    if tag in ('img', 'image', 'video', 'attachment'):
        media.add(tag)
        return
    for child in node[2:]:
        _rich_text(child, fragments, media, depth + 1)
    if tag in ('p', 'li', 'br', 'tr', 'h1', 'h2', 'h3', 'h4', 'div'):
        fragments.append('\n')
    elif tag in ('td', 'th'):
        fragments.append(' ')


def modelscope_article(raw, event_id):
    data = _api_data(raw)
    title = data.get('Title')
    if str(data.get('Id')) != event_id or not isinstance(title, str) or not title.strip():
        raise FlowError('SOURCE_MODEL_SCOPE', '魔搭活动编号或标题无法核对。', 422)
    lines = [title.strip()]
    for key, label in [('SignUpStart', '报名开始'), ('RegistrationDeadline', '报名截止')]:
        stamp = _time_value(data.get(key))
        if stamp:
            lines.append(f'{label}：{stamp:%Y-%m-%d %H:%M}（北京时间）')
    if isinstance(data.get('Brief'), str) and data['Brief'].strip():
        lines.append(data['Brief'].strip())
    for bonus_key in ('Bonus', 'Reward', 'Prize', 'AwardSummary'):
        bval = data.get(bonus_key)
        if bval and str(bval).strip() not in ('0', 'None', ''):
            lines.append(f'赛事奖金：{str(bval).strip()}')
            break
    raw_content = data.get('Content')
    try:
        pages = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
    except (ValueError, RecursionError):
        pages = None
    body, media = [], set()
    if isinstance(pages, list):
        for page in pages:
            if not isinstance(page, dict):
                continue
            fragments = []
            _rich_text(page.get('content'), fragments, media)
            section = ''.join(fragments).replace('\ufeff', '').strip()
            if section:
                body.extend([str(page.get('name') or ''), section])
    elif isinstance(raw_content, str) and raw_content.strip():
        stripped = _strip_html(raw_content)
        if stripped:
            body.append(stripped[:12000])
    for extra_key, extra_lbl in [('Description', '赛事详情'), ('Rule', '竞赛规则'), ('Schedule', '赛程安排'), ('Award', '奖项设置')]:
        val = data.get(extra_key)
        if isinstance(val, str) and val.strip():
            cleaned = _strip_html(val)
            if cleaned and cleaned[:40] not in '\n'.join(body):
                body.extend([extra_lbl, cleaned[:6000]])
    lines.extend(body)
    gaps = []
    if not body:
        gaps.append('未取得活动规则正文，详情待核实。')
    if media:
        gaps.append('活动详情含图片、海报或多媒体，未核对此部分内容。')
    if not media and re.search(r'(?:详见|见下方|见下图).{0,6}(?:海报|附件)', '\n'.join(body)):
        gaps.append('公告另有附件或海报，附带材料的内容待核实。')
    return title.strip(), '\n'.join(lines), gaps


class ProvinceTable(HTMLParser):
    """Accept only links in the official table's provincial-notice column."""
    def __init__(self, base, normalize):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.normalize = normalize
        self.links = {}
        self.columns = {}
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.columns = {}
        elif tag == 'tr':
            self.row = []
        elif tag in ('td', 'th'):
            self.cell = {'parts': [], 'urls': []}
        elif tag == 'a' and self.cell is not None:
            self.cell['urls'].append(dict(attrs).get('href') or '')

    def handle_data(self, text):
        if self.cell is not None:
            self.cell['parts'].append(text)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == 'tr':
            labels = [''.join(c['parts']).strip() for c in self.row]
            if '名称' in labels and '省级赛通知' in labels:
                self.columns = {'region': labels.index('名称'), 'notice': labels.index('省级赛通知')}
            elif self.columns and len(labels) > max(self.columns.values()):
                region = labels[self.columns['region']]
                cell = self.row[self.columns['notice']]
                raw_urls = cell['urls'] or re.findall(r'https://[^\s<>，。]+', ''.join(cell['parts']))
                for href in raw_urls:
                    if not href or not region:
                        continue
                    try:
                        url = self.normalize(urldefrag(urljoin(self.base, href)).url)
                    except (FlowError, ValueError):
                        continue
                    self.links.setdefault(url, f'中国大学生计算机设计大赛 · {region[:40]}省级赛通知')
            self.row = []
        elif tag == 'table':
            self.columns = {}
