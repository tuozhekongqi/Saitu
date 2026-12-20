"""Radar discovery workflows (batch filter, targeted find, web lead synthesis, bookmark recheck)."""
from concurrent.futures import ThreadPoolExecutor, wait
import re
import unicodedata
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

from . import sources
from .preferences import NOISE_DOMAINS, SYNONYM_GROUPS, build_search_queries, expand_topic
from .store import FlowError

BATCH = 6
PAST_NOTICE = re.compile(r'获奖(?:名单|公告)|申诉投诉处理结果|入围作品信息公告|终审决赛.{0,3}开赛')
NON_CONTEST = re.compile(r'高峰论坛|研讨会|启动会|联合发起高校名单|宣传内容征集|教学竞赛名师奖|测试专用|^我与大赛$|赛后评测|日常练习赛')
EVENT_SIGNAL = re.compile(r'大赛|竞赛|挑战赛|黑客松|专项赛|选拔赛|省赛|国赛|作品征集|创新赛|编程赛|hackathon|challenge|competition|contest', re.I)

BUILTIN_FEED_META = {
    'https://jsjds.blcu.edu.cn/dsdt.htm': ('whitelist', {'软件开发', '人工智能', '数据挖掘', '电子设计', '数字创意'}),
    'https://jsjds.blcu.edu.cn/info/1041/2334.htm': ('whitelist', {'软件开发', '人工智能', '数据挖掘', '电子设计', '数字创意'}),
    'https://www.tiaozhanbei.net/tzb/notice': ('whitelist', {'创新创业', '学术科技', '人工智能'}),
    'https://dasai.lanqiao.cn/notices/': ('whitelist', {'算法竞赛', '软件开发', '人工智能', '电子设计', '网络安全'}),
    'https://www.mcm.edu.cn/': ('whitelist', {'数学建模', '数据挖掘', '人工智能', '学术科技'}),
    'https://modelscope.cn/events': ('top_industry', {'人工智能', '软件开发', '算法竞赛', '数字创意', '机器人'}),
    'https://tianchi.aliyun.com/competition/gameList/activeList': ('top_industry', {'人工智能', '数据挖掘', '算法竞赛', '软件开发', '金融科技'}),
    'https://www.datafountain.cn/competitions': ('top_industry', {'数据挖掘', '人工智能', '算法竞赛', '网络安全', '数学建模', '金融科技'}),
    'https://aistudio.baidu.com/competition': ('top_industry', {'人工智能', '算法竞赛', '数据挖掘', '软件开发', '学术科技'}),
    'https://challenge.xfyun.cn/': ('top_industry', {'人工智能', '算法竞赛', '软件开发', '数据挖掘', '机器人'}),
}


def _noisy_host(url):
    host = (urlsplit(url).hostname or '').lower()
    return any(host == d or host.endswith('.' + d) for d in NOISE_DOMAINS)


def compact(text):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', unicodedata.normalize('NFKC', text).casefold())


def name_matches(query, title):
    q = compact(re.sub(r'^(?:我想参加|我听说过|帮我找(?:一下)?|我想找)', '', query.strip()))
    t = compact(title)
    if not q:
        return False
    if q in t:
        return True
    pairs = {q[i:i + 2] for i in range(len(q) - 1)}
    return len(q) >= 6 and q[:2] in t and q[-2:] in t and sum(s in t for s in pairs) >= len(pairs) * .78


def _rss_items(search_text):
    endpoint = 'https://www.bing.com/search?' + urlencode({'format': 'rss', 'q': search_text})
    _, _, raw = sources._public_bytes(endpoint)
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        raise FlowError('WEB_SEARCH', '公开检索暂不可用。', 502) from None
    return root.findall('./channel/item')


def web_matches(query):
    results = []
    for item in _rss_items(query + ' 比赛 报名 主办方 公告 -获奖名单 -结果公示'):
        title = (item.findtext('title') or '').strip()
        if not name_matches(query, title):
            continue
        try:
            url = sources.normalize_url(item.findtext('link') or '')
        except FlowError:
            continue
        if _noisy_host(url):
            continue
        results.append((title, url))
        if len(results) == BATCH:
            break
    return results


def preference_web_leads(profile):
    queries = build_search_queries(profile)
    if not queries:
        return []
    blocked = [w.casefold() for w in profile.get('blocked_keywords') or []]

    def fetch_query(q):
        found = []
        try:
            items = _rss_items(q)
        except (FlowError, OSError):
            return found
        for item in items:
            title = (item.findtext('title') or '').strip()
            if not title or not EVENT_SIGNAL.search(title):
                continue
            if NON_CONTEST.search(title) or (PAST_NOTICE.search(title) and '报名' not in title):
                continue
            if any(b in title.casefold() for b in blocked):
                continue
            try:
                url = sources.normalize_url(item.findtext('link') or '')
            except FlowError:
                continue
            if _noisy_host(url):
                continue
            found.append((title, url))
            if len(found) >= 5:
                break
        return found

    leads = []
    seen_urls = set()
    with ThreadPoolExecutor(max_workers=min(3, len(queries))) as pool:
        for group in pool.map(fetch_query, queries):
            for title, url in group:
                if url not in seen_urls:
                    seen_urls.add(url)
                    leads.append((title, url))
    return leads[:12]


def _canonical_topics(user_topics):
    canonical = set()
    for t in user_topics or ():
        expanded = set(expand_topic(t))
        for group in SYNONYM_GROUPS:
            if group[0].casefold() in expanded:
                canonical.add(group[0])
    return canonical


def _feed_relevant(feed, profile):
    meta = BUILTIN_FEED_META.get(feed['url'])
    if not meta:
        return True
    tier, feed_topics = meta
    if profile.get('quality_tier') == 'whitelist' and tier != 'whitelist':
        return False
    canon = _canonical_topics(profile.get('topics'))
    if canon and not (canon & feed_topics):
        return False
    return True


def track_facts(report):
    facts = {}
    common = report.get('common') or {}
    for track in [*(report.get('tracks') or []), dict(common, name='公告未标明赛道')]:
        scope = track.get('name') or '整场赛事'
        for point in [*track.get('times', []), *track.get('conditions', [])]:
            if point.get('quote'):
                key = (scope, point['label'])
                text = point['quote']
                date_quote = (point.get('date_evidence') or {}).get('quote')
                if date_quote and date_quote not in text:
                    text += ' · ' + date_quote
                facts.setdefault(key, []).append(text)
    return {key: list(dict.fromkeys(values)) for key, values in facts.items()}


def record_changes(discovery, before, after):
    previous = before.get('report') or {}
    current = after.get('report') or {}
    old_version = (previous.get('source') or {}).get('version')
    version = (current.get('source') or {}).get('version')
    if not old_version or not version or version == old_version:
        return []
    old, new = track_facts(previous), track_facts(current)
    changes = [
        {'track': scope, 'label': label, 'before': old.get((scope, label), []),
         'after': new.get((scope, label), [])}
        for scope, label in sorted(old.keys() | new.keys())
        if old.get((scope, label)) != new.get((scope, label))
    ]
    if changes:
        discovery.record_changes(after['url'], old_version, version, changes)
    return changes


def recheck(radar, url):
    entries = radar.overview()['candidates']
    before = next((entry for entry in entries if entry['url'] == url and (entry['saved'] or entry.get('opportunity_id'))), None)
    if not before:
        raise FlowError('NOT_FOUND', '请先收藏或加入赛事资料后再复查。', 404)
    radar.screen([url], include_excluded=True, force=True)
    after = next(entry for entry in radar.overview()['candidates'] if entry['url'] == url)
    changes = record_changes(radar.discovery, before, after)
    return {'changes': changes, 'report': after['report']}


def run(radar, mode, query, seen=None):
    if mode not in ('filter', 'find') or not isinstance(query, str) or len(query) > 4096:
        raise FlowError('INPUT', '找赛请求无效。', 400)
    q = query.strip()
    if seen is None:
        seen = []
    if not isinstance(seen, list) or len(seen) > 5000 or not all(isinstance(u, str) for u in seen):
        raise FlowError('INPUT', '本次清单的翻页参数无效。', 400)
    if mode == 'find' and not compact(q):
        raise FlowError('INPUT', '填写比赛名称或公告网址。', 400)
    discovery = radar.discovery
    issues = []
    direct = mode == 'find' and q.startswith('https://')
    documents = {}
    if direct:
        url = discovery.reader.normalize_url(q)
        try:
            doc = discovery.reader.fetch_source(url)
        except (FlowError, OSError) as exc:
            doc = {'text': '', 'gaps': [str(exc)]}
            issues.append('公告正文暂时无法读取，请从原文入口核实。')
        documents[url] = doc
        title = doc.get('title') or next((s for s in doc.get('text', '').splitlines() if s.strip()), urlsplit(url).hostname)
        known = next((c for c in discovery.overview()['candidates'] if c['url'] == url), None)
        discovery.remember((known or {}).get('title') or title, url)
    else:
        current_profile = radar.current_preferences()
        feeds = [s for s in discovery.overview()['sources'] if s['enabled'] and _feed_relevant(s, current_profile)]

        def refresh(feed):
            try:
                discovery.poll(feed['id'])
            except FlowError as error:
                return feed['title'] + '：' + str(error)
            return ''

        if not seen and mode == 'filter':
            with ThreadPoolExecutor(max_workers=4) as pool:
                issues.extend(filter(None, pool.map(refresh, feeds)))
            if current_profile.get('active_search') and discovery.reader is sources:
                for lead_title, lead_url in preference_web_leads(current_profile):
                    discovery.remember(lead_title, lead_url)

    overview = radar.overview()
    profile = overview['preferences']
    titles = {s['id']: s['title'] for s in overview['sources']}
    enabled = {s['id'] for s in overview['sources'] if s['enabled'] and (mode != 'filter' or _feed_relevant(s, profile))}

    def matching(c):
        if direct:
            return c['url'] == url
        if mode == 'filter':
            in_scope = (c['source_id'] in enabled) or (c['source_id'] is None and profile.get('active_search', True))
            return in_scope and not c['excluded']
        track_names = (t['name'] for t in (c.get('report') or {}).get('tracks', []) if t.get('name'))
        return (name_matches(q, c['title']) or any(name_matches(q, name) for name in track_names)
                or (c['source_id'] in enabled and compact(q) in compact(titles[c['source_id']])))

    matches = [c for c in overview['candidates'] if matching(c)]
    if mode == 'find' and not matches and not direct:
        feeds = [s for s in discovery.overview()['sources'] if s['enabled']]
        pool = ThreadPoolExecutor(max_workers=4)
        try:
            futs = {pool.submit(refresh, f): f for f in feeds}
            done, not_done = wait(futs, timeout=4.5)
            for fut in done:
                msg = fut.result()
                if msg:
                    issues.append(msg)
            for fut in not_done:
                fut.cancel()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        matches = [c for c in radar.overview()['candidates'] if matching(c)]
    if mode == 'find' and not matches and not direct:
        try:
            for title, found in web_matches(q):
                discovery.remember(title, found)
        except FlowError as error:
            issues.append(str(error))
        matches = [c for c in radar.overview()['candidates'] if matching(c)]

    batch = [c['url'] for c in matches if c['url'] not in seen][:BATCH]
    use_model = True
    if batch:
        try:
            radar.screen(batch, include_excluded=(mode == 'find'), documents=documents)
        except FlowError as error:
            if not error.code.startswith('RADAR_') and not error.code.startswith('MODEL_'):
                raise
            use_model = False
            issues.append(str(error) + ' 已改按原文规则整理本批公告。')
            radar.screen(batch, include_excluded=(mode == 'find'), use_model=False, documents=documents)
    rows = {c['url']: c for c in radar.overview()['candidates']}
    remaining = any(c['url'] not in {*seen, *batch} for c in matches)
    return {'mode': mode, 'urls': batch, 'results': [rows[u] for u in batch if u in rows],
            'more': remaining, 'total': len(matches), 'used_model': use_model, 'issues': issues}
