"""Poll public organizer pages and multi-platform feeds while retaining provenance & SaiTu opportunity links."""
from html.parser import HTMLParser
import json
import re
import threading
import time
import uuid
from urllib.parse import urldefrag, urljoin, urlsplit

from . import sources
from .organizers import AISTUDIO_HOSTS, DATAFOUNTAIN_HOSTS, FOUR_C_HOST, MODELSCOPE_HOSTS, TIANCHI_HOSTS, ProvinceTable
from .research import bounded_text
from .store import FlowError, encoded, now


KEYWORDS = ('比赛', '竞赛', '大赛', '挑战赛', '报名', '申报', '征集', '赛事通知', 'competition', 'challenge', 'hackathon', 'contest')
RESULT_WORDS = ('获奖', '入围', '落幕', '圆满', '申诉', '结果公告', '总结', '颁奖', 'winners', 'results')
CALL_WORDS = ('报名', '征集', '申报', '参赛通知', '竞赛方案', 'call for', 'registration', 'apply')


def candidate_kind(title):
    title = title.casefold()
    if any(word in title for word in RESULT_WORDS):
        return 'result_notice'
    if any(word in title for word in CALL_WORDS):
        return 'participation_notice'
    return 'unverified_notice'


class ListingLinks(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links = {}
        self.href = None
        self.parts = []
        self.title = ''

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            attributes = dict(attrs)
            self.href = attributes.get('href')
            self.title = attributes.get('title') or ''
            self.parts = []
        elif self.href and tag == 'img':
            self.parts.append(dict(attrs).get('alt') or '')

    def handle_data(self, data):
        if self.href:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != 'a' or not self.href:
            return
        href, self.href = self.href.strip(), None
        label = ' '.join(self.parts).strip()
        title = ' '.join((self.title if len(self.title) > len(label) else label).split())
        if not href or href.startswith('#') or not title:
            return
        try:
            target = sources.normalize_url(urldefrag(urljoin(self.base, href)).url)
        except (FlowError, ValueError):
            return
        if target == self.base or urlsplit(target).hostname != urlsplit(self.base).hostname:
            return
        parts = urlsplit(self.base)
        if parts.hostname == FOUR_C_HOST and parts.path == '/dsdt.htm':
            if not re.fullmatch(r'/info/\d+/\d+\.htm', urlsplit(target).path):
                return
        elif not any(k in title.casefold() for k in KEYWORDS):
            return
        if len(self.links) < 200:
            self.links.setdefault(target, title[:100])


class Discovery:
    def __init__(self, store, reader=None):
        self.store = store
        self.reader = reader or sources
        self.stop = threading.Event()
        with store.read() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS discovery_sources(
                    id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
                    hours INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                    due REAL NOT NULL DEFAULT 0, lease TEXT, lease_until REAL NOT NULL DEFAULT 0,
                    checked_at TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS discovered_links(
                    source_id TEXT NOT NULL REFERENCES discovery_sources(id), url TEXT NOT NULL,
                    title TEXT NOT NULL, found_at TEXT NOT NULL, seen_at TEXT NOT NULL,
                    listing_url TEXT NOT NULL, PRIMARY KEY(source_id,url));
                CREATE TABLE IF NOT EXISTS located_links(
                    url TEXT PRIMARY KEY, title TEXT NOT NULL, found_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS discovery_listing_hints(
                    source_id TEXT NOT NULL, url TEXT NOT NULL, listing_rank INTEGER NOT NULL,
                    listing_start TEXT, listing_deadline TEXT, PRIMARY KEY(source_id,url),
                    FOREIGN KEY(source_id,url) REFERENCES discovered_links(source_id,url));
                CREATE TABLE IF NOT EXISTS bookmarks(
                    url TEXT PRIMARY KEY, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS bookmark_changes(
                    url TEXT NOT NULL, previous_version TEXT NOT NULL, version TEXT NOT NULL,
                    checked_at TEXT NOT NULL, changes TEXT NOT NULL,
                    PRIMARY KEY(url, previous_version, version));
            ''')

    def overview(self):
        with self.store.read() as db:
            db.execute('BEGIN')
            feeds = [dict(r) for r in db.execute(
                'SELECT id,url,title,hours,enabled,due,checked_at,error FROM discovery_sources ORDER BY title,id')]
            has_opps = bool(db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='opportunities'").fetchone())
            if has_opps:
                candidates = [dict(r) for r in db.execute('''
                    SELECT l.*, o.id AS opportunity_id, (b.url IS NOT NULL OR o.id IS NOT NULL) AS saved,
                           h.listing_rank, h.listing_start, h.listing_deadline
                    FROM discovered_links l
                    LEFT JOIN opportunities o ON o.source_url=l.url
                    LEFT JOIN discovery_listing_hints h ON h.source_id=l.source_id AND h.url=l.url
                    LEFT JOIN bookmarks b ON b.url=l.url
                    WHERE b.url IS NOT NULL OR o.id IS NOT NULL OR l.rowid IN
                        (SELECT rowid FROM discovered_links ORDER BY seen_at DESC, title, url LIMIT 500)
                    ORDER BY l.seen_at DESC, l.title, l.url''')]
            else:
                candidates = [dict(r, opportunity_id=None) for r in db.execute('''
                    SELECT l.*, (b.url IS NOT NULL) AS saved,
                           h.listing_rank, h.listing_start, h.listing_deadline
                    FROM discovered_links l
                    LEFT JOIN discovery_listing_hints h ON h.source_id=l.source_id AND h.url=l.url
                    LEFT JOIN bookmarks b ON b.url=l.url
                    ORDER BY l.seen_at DESC, l.title, l.url LIMIT 500''')]

            for candidate in candidates:
                candidate['saved'] = bool(candidate['saved'])
                candidate['kind'] = candidate_kind(candidate['title'])

            known = {c['url'] for c in candidates}
            if has_opps:
                loc_rows = db.execute('''
                    SELECT l.*, o.id AS opportunity_id, (b.url IS NOT NULL OR o.id IS NOT NULL) AS saved
                    FROM located_links l
                    LEFT JOIN opportunities o ON o.source_url=l.url
                    LEFT JOIN bookmarks b ON b.url=l.url
                    ORDER BY l.found_at DESC''')
            else:
                loc_rows = db.execute('''
                    SELECT l.*, NULL AS opportunity_id, (b.url IS NOT NULL) AS saved
                    FROM located_links l
                    LEFT JOIN bookmarks b ON b.url=l.url
                    ORDER BY l.found_at DESC''')
            for row in loc_rows:
                if row['url'] not in known:
                    candidates.append(dict(
                        row,
                        saved=bool(row['saved']),
                        source_id=None,
                        listing_url=row['url'],
                        listing_rank=None,
                        listing_start=None,
                        listing_deadline=None,
                        kind=candidate_kind(row['title']),
                    ))
        return {'sources': feeds, 'candidates': candidates}

    def remember(self, title, url):
        url = self.reader.normalize_url(url)
        with self.store.tx() as db:
            db.execute('INSERT INTO located_links VALUES(?,?,?) ON CONFLICT(url) DO UPDATE SET title=excluded.title',
                       (url, title[:160], now()))

    def bookmark(self, url, saved):
        if not isinstance(url, str) or type(saved) is not bool:
            raise FlowError('INPUT', '收藏参数无效。', 400)
        with self.store.tx() as db:
            exists = db.execute(
                'SELECT 1 FROM discovered_links WHERE url=? UNION ALL SELECT 1 FROM located_links WHERE url=?',
                (url, url)).fetchone()
            if not exists:
                raise FlowError('NOT_FOUND', '目录中没有这场比赛。', 404)
            if saved:
                db.execute('INSERT OR IGNORE INTO bookmarks VALUES(?,?)', (url, now()))
            else:
                db.execute('DELETE FROM bookmarks WHERE url=?', (url,))

    def record_changes(self, url, previous, version, changes):
        with self.store.tx() as db:
            db.execute('INSERT OR IGNORE INTO bookmark_changes VALUES(?,?,?,?,?)',
                       (url, previous, version, now(), encoded(changes)))

    def bookmark_changes(self):
        with self.store.read() as db:
            rows = db.execute('SELECT * FROM bookmark_changes ORDER BY checked_at DESC LIMIT 100')
            return [dict(row, changes=json.loads(row['changes'])) for row in rows]

    def configure(self, title, url, hours, enabled):
        title = bounded_text(title, '监测入口名称', 100)
        url = self.reader.normalize_url(url)
        if type(hours) is not int or not 1 <= hours <= 168 or type(enabled) is not bool:
            raise FlowError('DISCOVERY_INPUT', '轮询间隔为 1 至 168 小时，启用状态需明确。', 400)
        with self.store.tx() as db:
            db.execute('''INSERT INTO discovery_sources(id,url,title,hours,enabled) VALUES(?,?,?,?,?)
                ON CONFLICT(url) DO UPDATE SET title=excluded.title,hours=excluded.hours,enabled=excluded.enabled,
                due=CASE WHEN discovery_sources.enabled=0 AND excluded.enabled=1 THEN 0
                    ELSE MIN(discovery_sources.due,?) END''',
                (str(uuid.uuid4()), url, title, hours, int(enabled), time.time() + hours * 3600))
        return self.overview()

    def remove_source(self, source_id):
        with self.store.tx() as db:
            row = db.execute('SELECT id FROM discovery_sources WHERE id=?', (source_id,)).fetchone()
            if not row:
                raise FlowError('NOT_FOUND', '监测源不存在。', 404)
            db.execute('DELETE FROM discovery_listing_hints WHERE source_id=?', (source_id,))
            db.execute('DELETE FROM discovered_links WHERE source_id=?', (source_id,))
            db.execute('DELETE FROM discovery_sources WHERE id=?', (source_id,))
        return self.overview()

    def poll(self, source_id=None):
        clock = time.time()
        owner = str(uuid.uuid4())
        with self.store.tx() as db:
            if source_id is None:
                row = db.execute('''SELECT * FROM discovery_sources WHERE enabled=1 AND due<=?
                    AND lease_until<=? ORDER BY due,id LIMIT 1''', (clock, clock)).fetchone()
                if not row:
                    return False
            else:
                row = db.execute('SELECT * FROM discovery_sources WHERE id=?', (source_id,)).fetchone()
                if not row:
                    raise FlowError('NOT_FOUND', '监测入口不存在。', 404)
                if row['lease_until'] > clock:
                    raise FlowError('DISCOVERY_BUSY', '该入口正在读取。')
            db.execute('UPDATE discovery_sources SET lease=?,lease_until=? WHERE id=?', (owner, clock + 120, row['id']))
        links, hints, final, error = {}, {}, row['url'], None
        try:
            configured = urlsplit(row['url'])
            if configured.hostname in MODELSCOPE_HOSTS and configured.path.rstrip('/') == '/events' and not configured.query:
                hints = self.reader.fetch_modelscope_listing()
                links = {url: item['title'] for url, item in hints.items()}
            elif configured.hostname in TIANCHI_HOSTS:
                hints = self.reader.fetch_tianchi_listing()
                links = {url: item['title'] for url, item in hints.items()}
            elif configured.hostname in DATAFOUNTAIN_HOSTS:
                hints = self.reader.fetch_datafountain_listing()
                links = {url: item['title'] for url, item in hints.items()}
            elif configured.hostname in AISTUDIO_HOSTS:
                hints = self.reader.fetch_aistudio_listing()
                links = {url: item['title'] for url, item in hints.items()}
            else:
                doc = self.reader.fetch_source(row['url'])
                if doc['content_type'] not in ('text/html', 'application/xhtml+xml'):
                    raise FlowError('DISCOVERY_FORMAT', '请选择公开 HTML 赛事列表页。', 422)
                final = doc['final_url']
                host = urlsplit(final).hostname
                if host == FOUR_C_HOST and '省级赛通知汇集' in doc.get('title', ''):
                    parser = ProvinceTable(final, self.reader.normalize_url)
                else:
                    parser = ListingLinks(final)
                parser.feed(doc['raw_text'])
                parser.close()
                links = parser.links
        except FlowError as exc:
            error = exc
        stamp = now()
        with self.store.tx() as db:
            changed = db.execute('''UPDATE discovery_sources SET lease=NULL,lease_until=0,checked_at=?,error=?,due=?+hours*3600
                WHERE id=? AND lease=?''', (stamp, str(error) if error else None, time.time(), row['id'], owner))
            if changed.rowcount != 1:
                raise FlowError('STALE_LEASE', '入口已由另一次读取接管。')
            if not error:
                db.execute('DELETE FROM discovery_listing_hints WHERE source_id=?', (row['id'],))
            for url, title in links.items():
                db.execute('''INSERT INTO discovered_links VALUES(?,?,?,?,?,?) ON CONFLICT(source_id,url)
                    DO UPDATE SET title=excluded.title,seen_at=excluded.seen_at,listing_url=excluded.listing_url''',
                    (row['id'], url, title, stamp, stamp, final))
            if hints:
                db.executemany('''INSERT INTO discovery_listing_hints
                    (source_id,url,listing_rank,listing_start,listing_deadline) VALUES(?,?,?,?,?)''',
                    [(row['id'], url, item['listing_rank'], item['listing_start'], item['listing_deadline'])
                     for url, item in hints.items()])
        if error:
            raise error
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                found = self.poll()
            except (FlowError, OSError):
                found = False
            if not found:
                self.stop.wait(30)
