"""Versioned source evidence and conservative, explainable contest screening."""
from datetime import datetime, timezone
import difflib
import json
import re
import uuid

from .store import FlowError, encoded, now
from . import sources


FIELDS = ('deadline', 'student_only', 'online', 'region', 'deliverables')
LABELS = dict(zip(FIELDS, ('截止时间', '学生资格要求', '线上或线下要求', '地区要求', '交付物')))
DEFAULT_PROFILE = dict(display_name='', student_status='unknown', location='', weekly_hours=None,
                       monthly_budget_cny=None, topics=['软件', '智能体'], online_only=None)


def bounded_text(value, label, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise FlowError('RESEARCH_INPUT', f'{label}需为{limit}字以内的文本。', 400)
    return value.strip()


def revision(value):
    if type(value) is not int:
        raise FlowError('REVISION_REQUIRED', '请提供当前资料版本。', 400)
    return value


def deadline(value):
    try:
        if not isinstance(value, str) or len(value) > 60 or 'T' not in value:
            raise ValueError()
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError()
        return stamp
    except (ValueError, TypeError, OverflowError):
        raise FlowError('RESEARCH_INPUT', '截止时间必须含完整日期、时间和明确时区；不自动补全年份或一天结束时间。', 400) from None


class ResearchStore:
    def __init__(self, store, source_reader=None):
        self.store = store
        self.reader = source_reader or sources
        with store.read() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS research_profile(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),revision INTEGER NOT NULL,
                updated_at TEXT NOT NULL,profile TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS opportunities(
                id TEXT PRIMARY KEY,title TEXT NOT NULL,source_url TEXT NOT NULL UNIQUE,
                revision INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
                current_snapshot_id TEXT,last_error TEXT,changes TEXT);
            CREATE TABLE IF NOT EXISTS source_snapshots(
                id TEXT PRIMARY KEY,opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
                created_at TEXT NOT NULL,origin TEXT NOT NULL,text_sha256 TEXT NOT NULL,
                raw_sha256 TEXT NOT NULL,document TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS rule_reviews(
                id INTEGER PRIMARY KEY AUTOINCREMENT,opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
                created_at TEXT NOT NULL,text_sha256 TEXT NOT NULL,official_confirmed INTEGER NOT NULL,fields TEXT NOT NULL,
                source_url TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS work_briefs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
                review_id INTEGER NOT NULL REFERENCES rule_reviews(id),
                snapshot_id TEXT NOT NULL REFERENCES source_snapshots(id),
                payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS work_briefs_by_opportunity ON work_briefs(opportunity_id,id);
            ''')
            db.execute('INSERT OR IGNORE INTO research_profile VALUES(1,1,?,?)', (now(), encoded(DEFAULT_PROFILE)))

    def profile(self, db=None):
        if db is None:
            with self.store.read() as conn:
                return self.profile(conn)
        row = dict(db.execute('SELECT revision,updated_at,profile FROM research_profile WHERE singleton=1').fetchone())
        row['profile'] = json.loads(row['profile'])
        return row

    def save_profile(self, rev, profile):
        revision(rev)
        if not isinstance(profile, dict):
            raise FlowError('RESEARCH_INPUT', '画像需为对象。', 400)
        # Complete replacement avoids hidden merge semantics for unknown facts.
        data = {k:profile.get(k, v) for k,v in DEFAULT_PROFILE.items()}
        for k in ('display_name', 'location'):
            data[k] = bounded_text(data[k], '姓名或地区', 80, empty=True)
        if data['student_status'] not in ('unknown', 'student', 'not_student'):
            raise FlowError('RESEARCH_INPUT', '学生身份需选择未知、在校或非在校。', 400)
        for k,lo,hi in (('weekly_hours',0,168), ('monthly_budget_cny',1,10000)):
            val=data[k]
            if val is not None and (type(val) not in (int,float) or not lo <= val <= hi):
                raise FlowError('RESEARCH_INPUT', '时间或预算目标超出允许范围。', 400)
        if data['online_only'] is not None and type(data['online_only']) is not bool:
            raise FlowError('RESEARCH_INPUT', '线上偏好需保留为未知或明确的是/否。', 400)
        if 'participation_format' in profile:
            mode = profile['participation_format']
            if mode not in (None, 'any', 'online', 'offline'):
                raise FlowError('RESEARCH_INPUT', '请选择有效的参赛形式。', 400)
            data['participation_format'] = mode
            data['online_only'] = None if mode is None else mode == 'online'
        if not isinstance(data['topics'],list) or len(data['topics'])>10:
            raise FlowError('RESEARCH_INPUT', '兴趣标签最多10项。', 400)
        data['topics']=list(dict.fromkeys(bounded_text(x,'兴趣标签',40) for x in data['topics']))
        with self.store.tx() as db:
            current=self.profile(db)
            if current['revision']!=rev:
                raise FlowError('STALE_REVISION', '画像已变化，请重新读取后保存。')
            old = current['profile']
            if ('participation_format' not in profile and 'participation_format' in old
                    and data['online_only'] == old['online_only']):
                data['participation_format'] = old['participation_format']
            db.execute('UPDATE research_profile SET revision=revision+1,updated_at=?,profile=? WHERE singleton=1', (now(), encoded(data)))
        return self.profile()

    @staticmethod
    def _row(db, oid, rev=None):
        row=db.execute('SELECT * FROM opportunities WHERE id=?',(oid,)).fetchone()
        if row is None:
            raise FlowError('NOT_FOUND', '赛事资料不存在。',404)
        if rev is not None and row['revision']!=revision(rev):
            raise FlowError('STALE_REVISION', '资料已变化，请重新读取后决定。')
        return dict(row)

    def create(self, title, source_url):
        title=bounded_text(title,'赛事名称',100)
        url=self.reader.normalize_url(source_url)
        oid=str(uuid.uuid4());stamp=now()
        with self.store.tx() as db:
            existing=db.execute('SELECT id FROM opportunities WHERE source_url=?',(url,)).fetchone()
            if existing:oid=existing['id']
            else:db.execute('INSERT INTO opportunities(id,title,source_url,revision,created_at,updated_at) VALUES(?,?,?,1,?,?)',(oid,title,url,stamp,stamp))
        return self.get(oid)

    def snapshot(self, oid, sid, db=None, *, raw=True):
        if db is None:
            with self.store.read() as conn:return self.snapshot(oid,sid,conn,raw=raw)
        row=db.execute('SELECT document FROM source_snapshots WHERE id=? AND opportunity_id=?',(sid,oid)).fetchone()
        if not row:raise FlowError('NOT_FOUND','来源快照不存在。',404)
        doc=json.loads(row['document'])
        if not raw:
            doc.pop('raw_text',None)
            doc.pop('raw_base64',None)
            doc.pop('script_assets',None)
        return {'id':sid,**doc}

    def get(self, oid, *, full=True):
        with self.store.read() as db:
            # A read transaction keeps profile, rules and source on one snapshot.
            db.execute('BEGIN')
            return self._detail(db, oid, full=full)

    def _detail(self, db, oid, *, full=True):
        row=self._row(db,oid)
        current=self.snapshot(oid,row['current_snapshot_id'],db,raw=False) if row['current_snapshot_id'] else None
        r=db.execute('SELECT * FROM rule_reviews WHERE opportunity_id=? ORDER BY id DESC LIMIT 1',(oid,)).fetchone()
        review=None
        if r:
            review={k:r[k] for k in ('id','created_at','text_sha256','source_url')}
            review.update(official_confirmed=bool(r['official_confirmed']),fields=json.loads(r['fields']))
        review_current=bool(review and current and review['text_sha256']==current['text_sha256'] and review['source_url']==current['final_url'])
        result={k:row[k] for k in ('id','title','source_url','revision','created_at','updated_at','last_error','current_snapshot_id')}
        result.update(review_current=review_current,assessment=self.assess(current,review,review_current,self.profile(db)))
        if full:
            snapshots=[dict(r) for r in db.execute('SELECT id,created_at,origin,text_sha256,raw_sha256 FROM source_snapshots WHERE opportunity_id=? ORDER BY rowid DESC',(oid,))]
            result.update(current=current,snapshots=snapshots,review=review,changes=json.loads(row['changes']) if row['changes'] else None)
            from .project_plan import preferences, rule_guide
            result['rule_guide'] = rule_guide(result, preferences(db))
        return result

    @staticmethod
    def _latest_brief(db, detail):
        rows = db.execute('SELECT * FROM work_briefs WHERE opportunity_id=? ORDER BY id DESC LIMIT 2',
                          (detail['id'],)).fetchall()
        if not rows:
            return None
        row = rows[0]
        result = json.loads(row['payload'])
        assessment = detail['assessment']
        current = bool(detail['review_current'] and detail['review']['id'] == row['review_id']
                       and assessment['profile_revision'] == result['profile_revision']
                       and assessment['status'] != 'blocked')
        previous = None
        if len(rows) == 2:
            older = json.loads(rows[1]['payload'])
            previous = dict(id=rows[1]['id'], created_at=older['created_at'], changes=[])
            for field in ('objective','source_url','text_sha256','profile_revision','unknowns'):
                if older[field] != result[field]:
                    previous['changes'].append(dict(field=field, before=older[field], after=result[field]))
            def by_field(criteria):
                return {item['field']:item for item in criteria}
            before, after = by_field(older['criteria']), by_field(result['criteria'])
            for field in FIELDS:
                if before.get(field) != after.get(field):
                    previous['changes'].append(dict(field=field, before=before.get(field), after=after.get(field)))
        return dict(result, id=row['id'], review_id=row['review_id'],
                    snapshot_id=row['snapshot_id'], current=current, previous=previous)

    def brief(self, oid):
        with self.store.read() as db:
            db.execute('BEGIN')
            detail = self._detail(db, oid)
            return {'brief': self._latest_brief(db, detail), 'revision': detail['revision']}

    def create_brief(self, oid, rev, objective):
        revision(rev)
        objective = bounded_text(objective, '作品目标', 2000)
        with self.store.tx() as db:
            detail = self._detail(db, oid)
            review = detail['review']
            if not detail['review_current'] or not review['official_confirmed']:
                raise FlowError('REVIEW_REQUIRED', '请先核验当前来源并保存官方规则。')
            assessment = detail['assessment']
            if assessment['status'] == 'blocked':
                raise FlowError('RULE_CONFLICT', '当前画像或截止时间与规则冲突，请先核对。')
            previous = self._latest_brief(db, detail)
            if previous and previous['current'] and previous['objective'] == objective and rev in (
                detail['revision'], previous['input_revision']
            ):
                return {'brief': previous, 'revision': detail['revision']}
            if rev != detail['revision']:
                raise FlowError('STALE_REVISION', '资料已变化，请刷新后重新生成草案。')
            if review['fields']['deliverables']['value'] is None:
                raise FlowError('DELIVERABLES_REQUIRED', '请先确认交付材料及对应的原文行。')
            checks = {'deadline':'按原文核对该时限对应的环节、日期、时间与时区。',
                      'student_only':'核对参赛者身份与学生资格限制。',
                      'online':'核对参赛安排能否满足线上或现场要求。',
                      'region':'核对参与地区与赛事范围。',
                      'deliverables':'按已确认材料逐项检查交付包并验证每项可以打开。'}
            criteria = [dict(field=k, label=LABELS[k], acceptance=checks[k], **v)
                        for k,v in review['fields'].items() if v['value'] is not None]
            payload = dict(title=detail['title']+' · 立项草案', objective=objective,
                           source_url=review['source_url'], text_sha256=review['text_sha256'],
                           input_revision=rev, profile_revision=assessment['profile_revision'],
                           criteria=criteria, unknowns=assessment['unknowns'], created_at=now())
            db.execute('INSERT INTO work_briefs(opportunity_id,review_id,snapshot_id,payload) VALUES(?,?,?,?)',
                       (oid,review['id'],detail['current_snapshot_id'],encoded(payload)))
            db.execute('UPDATE opportunities SET revision=revision+1,updated_at=? WHERE id=?',(now(),oid))
            return {'brief': self._latest_brief(db, detail), 'revision': rev+1}

    def list(self):
        with self.store.read() as db:ids=[r[0] for r in db.execute('SELECT id FROM opportunities ORDER BY created_at DESC,id')]
        return [self.get(oid,full=False) for oid in ids]

    def import_source(self, oid, rev, mode, text=None):
        revision(rev)
        with self.store.read() as db:row=self._row(db,oid,rev)
        try:
            if mode=='auto':
                try:
                    doc=self.reader.fetch_source(row['source_url'])
                    if len(doc.get('lines') or []) < 3 or len((doc.get('text') or '').strip()) < 60:
                        try:
                            rendered=self.reader.fetch_source(row['source_url'],render=True)
                            if len((rendered.get('text') or '').strip()) > len((doc.get('text') or '').strip()):
                                doc=rendered
                        except FlowError:
                            pass
                except FlowError:
                    doc=self.reader.fetch_source(row['source_url'],render=True)
            elif mode=='fetch':doc=self.reader.fetch_source(row['source_url'])
            elif mode=='render':doc=self.reader.fetch_source(row['source_url'],render=True)
            elif mode=='paste':doc=self.reader.from_text(text,row['source_url'])
            else:raise FlowError('RESEARCH_INPUT','请选择网页读取或人工摘录。',400)
        except FlowError as exc:
            with self.store.tx() as db:
                # A failed old request must not replace a newer successful result.
                db.execute('UPDATE opportunities SET last_error=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?', (str(exc),now(),oid,rev))
            raise
        with self.store.tx() as db:
            row=self._row(db,oid,rev)
            previous=self.snapshot(oid,row['current_snapshot_id'],db) if row['current_snapshot_id'] else None
            same=bool(previous and all(previous.get(k)==doc.get(k) for k in ('text_sha256','raw_sha256','assets_sha256','origin','final_url')))
            sid=row['current_snapshot_id'] if same else str(uuid.uuid4())
            old_lines=previous['text'].splitlines() if previous else []
            new_lines=doc['text'].splitlines()
            added=removed=0
            for tag,i,j,k,l in difflib.SequenceMatcher(a=old_lines,b=new_lines,autojunk=False).get_opcodes():
                if tag in ('replace','delete'):removed+=j-i
                if tag in ('replace','insert'):added+=l-k
            changes={'text_changed':bool(previous and previous['text_sha256']!=doc['text_sha256']), 'added_lines':added,'removed_lines':removed}
            if not same:
                db.execute('INSERT INTO source_snapshots VALUES(?,?,?,?,?,?,?)',(sid,oid,now(),doc['origin'],doc['text_sha256'],doc['raw_sha256'],encoded(doc)))
            db.execute('UPDATE opportunities SET revision=revision+1,updated_at=?,current_snapshot_id=?,last_error=NULL,changes=? WHERE id=?',(now(),sid,encoded(changes),oid))
        return self.get(oid)

    def confirm(self, oid, rev, text_hash, official, fields):
        revision(rev)
        if type(official) is not bool or not isinstance(fields,dict) or set(fields)-set(FIELDS):
            raise FlowError('RESEARCH_INPUT','确认内容格式不正确。',400)
        with self.store.tx() as db:
            row=self._row(db,oid,rev)
            if not row['current_snapshot_id']:raise FlowError('SOURCE_REQUIRED','请先读取或导入来源。')
            snap=self.snapshot(oid,row['current_snapshot_id'],db)
            if text_hash!=snap['text_sha256']:raise FlowError('SOURCE_CHANGED','正文已变化，不能沿用旧确认。')
            line_map={r['number']:r['text'] for r in snap['lines']}
            normalized={}
            for key in FIELDS:
                item=fields.get(key,{'value':None,'line':None})
                if not isinstance(item,dict):raise FlowError('RESEARCH_INPUT','每项规则需包含结论和原文行号。',400)
                value=item.get('value');line=item.get('line')
                if value is None:
                    normalized[key]={'value':None,'line':None,'evidence':None};continue
                if key=='deadline':value=deadline(value).isoformat()
                elif key in ('student_only','online'):
                    if type(value) is not bool:raise FlowError('RESEARCH_INPUT','布尔规则需明确选择是、否或未知。',400)
                else:value=bounded_text(value,LABELS[key],80 if key=='region' else 2000)
                if type(line) is not int or line not in line_map:
                    raise FlowError('EVIDENCE_REQUIRED',f'{LABELS[key]}需要当前正文中存在的依据行号。',400)
                normalized[key]={'value':value,'line':line,'evidence':line_map[line]}
            db.execute('INSERT INTO rule_reviews(opportunity_id,created_at,text_sha256,official_confirmed,fields,source_url) VALUES(?,?,?,?,?,?)',(oid,now(),text_hash,int(official),encoded(normalized),snap['final_url']))
            db.execute('UPDATE opportunities SET revision=revision+1,updated_at=? WHERE id=?',(now(),oid))
        return self.get(oid)

    def quick_save_rules(self, oid, fields):
        """Streamlined inline rule save without mandatory manual line numbers or confirmation popups."""
        if not isinstance(fields, dict) or set(fields) - set(FIELDS):
            raise FlowError('RESEARCH_INPUT', '规则字段格式不正确。', 400)
        with self.store.tx() as db:
            row = self._row(db, oid)
            if not row['current_snapshot_id']:
                snap = sources._snapshot(
                    row['source_url'], row['source_url'], row['title'].encode('utf-8'),
                    row['title'], row['title'], row['title'], 'text/plain', 'pasted',
                )
                sid = str(uuid.uuid4())
                db.execute('INSERT INTO source_snapshots VALUES(?,?,?,?,?,?,?)',
                           (sid, oid, now(), 'pasted', snap['text_sha256'], snap['raw_sha256'], encoded(snap)))
                db.execute('UPDATE opportunities SET current_snapshot_id=? WHERE id=?', (sid, oid))
            else:
                snap = self.snapshot(oid, row['current_snapshot_id'], db)
            line_map = {r['number']: r['text'] for r in snap['lines']} or {1: row['title']}
            first_line = next(iter(line_map))
            sug = suggest_fields_from_snapshot(snap, row['source_url'])
            normalized = {}
            for key in FIELDS:
                raw_item = fields.get(key)
                value = raw_item.get('value') if isinstance(raw_item, dict) else raw_item
                line = raw_item.get('line') if isinstance(raw_item, dict) else None
                if value is None or value == '':
                    normalized[key] = {'value': None, 'line': None, 'evidence': None}
                    continue
                if key == 'deadline':
                    value = deadline(value).isoformat()
                elif key in ('student_only', 'online'):
                    if type(value) is not bool:
                        raise FlowError('RESEARCH_INPUT', '布尔规则需选择明确项或未知。', 400)
                else:
                    value = bounded_text(str(value), LABELS[key], 80 if key == 'region' else 2000)
                chosen_line = line if (type(line) is int and line in line_map) else None
                if chosen_line is None and key in sug and sug[key].get('line') in line_map:
                    chosen_line = sug[key]['line']
                if chosen_line is None:
                    needle = str(value)[:16]
                    chosen_line = next((n for n, txt in line_map.items() if needle and needle in txt), first_line)
                normalized[key] = {'value': value, 'line': chosen_line, 'evidence': line_map[chosen_line]}
            db.execute(
                'INSERT INTO rule_reviews(opportunity_id,created_at,text_sha256,official_confirmed,fields,source_url) VALUES(?,?,?,?,?,?)',
                (oid, now(), snap['text_sha256'], 1, encoded(normalized), snap['final_url']),
            )
            db.execute('UPDATE opportunities SET revision=revision+1,updated_at=? WHERE id=?', (now(), oid))
        return self.get(oid)

    @staticmethod
    def assess(current, review, valid, profile):
        result={'status':'needs_review','reasons':[],'unknowns':[], 'as_of':now(),'profile_revision':profile['revision'],
                'note':'仅检查已录入的五类条件，不保证完整参赛资格；团队、权利、既有作品及其他特别限制仍需核验。'}
        if not current:result['reasons'].append('尚未取得来源快照。');return result
        if not valid:
            result['reasons'].append('当前正文尚未确认。' if not review else '来源正文或最终地址已变化，旧确认保留供对照，不能套用到新版本。')
            return result
        if not review['official_confirmed']:
            result['reasons'].append('来源尚未由用户确认属于主办方官方。');return result
        values={k:review['fields'].get(k,{}).get('value') for k in FIELDS}
        p=profile['profile'];blocked=[];unknown=[LABELS[k]+'尚未明确。' for k,v in values.items() if v is None]
        if values['deadline'] and deadline(values['deadline'])<=datetime.now(timezone.utc):blocked.append('已确认的截止时间已经过去。')
        if values['student_only'] is True:
            if p['student_status']=='not_student':blocked.append('赛事仅限在校学生，而画像明确为非在校。')
            elif p['student_status']=='unknown':unknown.append('需要确认本人是否在校。')
        if values['online'] is False:
            if p['online_only'] is True:blocked.append('赛事有线下要求，与只接受线上参与的偏好冲突。')
            elif p['online_only'] is None:unknown.append('需要确认是否能参加线下环节。')
        elif values['online'] is True and p.get('participation_format') == 'offline':
            unknown.append('规则允许线上完成，仍需核对是否提供线下参赛。')
        region=values['region']
        unrestricted_region = bool(region and re.match(r'^(?:不限|不限地区|面向全国|全国不限|全球不限)(?:$|[\s（(，,。；])', region.strip()))
        if region and not unrestricted_region:
            if not p['location']:unknown.append('需要填写本人所在地区并核对适用范围。')
            elif p['location'].casefold()!=region.casefold():unknown.append('赛事地区要求与画像文字不同，程序不能判断地区包含关系。')
        result.update(status='blocked' if blocked else 'needs_info' if unknown else 'potential_match',
                      reasons=blocked or ['在已确认的五类条件中暂未发现明确冲突。'],unknowns=unknown)
        return result

    def hydrate_from_radar(self, oid):
        """Reuse cached radar_documents snapshot when adding an opportunity from Radar so user never re-fetches."""
        with self.store.read() as db:
            row = self._row(db, oid)
            if row['current_snapshot_id']:
                return self.get(oid)
            rad = db.execute(
                'SELECT document, fetched_at FROM radar_documents WHERE url=? ORDER BY fetched_at DESC LIMIT 1',
                (row['source_url'],)
            ).fetchone()
        if not rad:
            try:
                return self.import_source(oid, row['revision'], 'fetch')
            except FlowError:
                return self.get(oid)
        try:
            rdoc = json.loads(rad['document'])
            text = rdoc.get('text') or '\n'.join(r.get('text', '') for r in (rdoc.get('lines') or []) if isinstance(r, dict))
            if not text.strip() or len(text.splitlines()) <= 5:
                try:
                    return self.import_source(oid, row['revision'], 'auto')
                except FlowError:
                    if not text.strip():
                        return self.get(oid)
            snap = sources._snapshot(
                row['source_url'],
                rdoc.get('final_url') or row['source_url'],
                text.encode('utf-8'),
                text,
                text,
                rdoc.get('title') or row['title'],
                rdoc.get('content_type') or 'text/plain',
                'fetched',
            )
            if rad['fetched_at']:
                snap['fetched_at'] = rad['fetched_at']
        except FlowError:
            return self.get(oid)
        sid = str(uuid.uuid4())
        changes = {'text_changed': False, 'added_lines': len(snap['lines']), 'removed_lines': 0}
        with self.store.tx() as db:
            cur_row = self._row(db, oid)
            if not cur_row['current_snapshot_id']:
                db.execute(
                    'INSERT INTO source_snapshots VALUES(?,?,?,?,?,?,?)',
                    (sid, oid, now(), 'fetched', snap['text_sha256'], snap['raw_sha256'], encoded(snap)),
                )
                db.execute(
                    'UPDATE opportunities SET revision=revision+1, updated_at=?, current_snapshot_id=?, last_error=NULL, changes=? WHERE id=?',
                    (now(), sid, encoded(changes), oid),
                )
        return self.get(oid)

    def delete(self, oid):
        with self.store.tx() as db:
            row = self._row(db, oid)
            src_url = row['source_url']
            db.execute('DELETE FROM work_briefs WHERE opportunity_id=?', (oid,))
            db.execute('DELETE FROM rule_reviews WHERE opportunity_id=?', (oid,))
            db.execute('DELETE FROM source_snapshots WHERE opportunity_id=?', (oid,))
            db.execute('DELETE FROM opportunities WHERE id=?', (oid,))
            has_bm = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bookmarks'").fetchone()
            if has_bm:
                db.execute('DELETE FROM bookmarks WHERE url=?', (src_url,))
        return {'ok': True, 'deleted': oid, 'source_url': src_url}


def suggest_fields_from_snapshot(current, source_url=''):
    """Deterministically propose {value, line} drafts with exact line citations for human 1-click confirmation."""
    if not current or not current.get('lines'):
        return {}
    lines = current['lines']
    out = {}
    is_cn_host = bool(re.search(r'\.(?:cn|edu\.cn|org\.cn|gov\.cn)(?:/|$)|modelscope|aliyun|baidu|datafountain|tiaozhanbei', source_url))

    # 1. Deadline (with explicit time & timezone or Beijing time)
    for ln in lines:
        txt = ln['text']
        if not re.search(r'截止|报名时间|申报时间', txt) or re.search(r'原报名截止', txt):
            continue
        # Match range end or single datetime: YYYY[-/年]MM[-/月]DD HH:MM
        matches = list(re.finditer(r'(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?\s*(?:[T\s]\s*)?(\d{1,2}):(\d{2})', txt))
        if matches:
            m = matches[-1]
            hh, mm = int(m[4]), int(m[5])
            if hh == 24 and mm == 0:
                hh, mm = 23, 59
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                has_bj = ('北京时间' in txt or 'UTC+8' in txt or '+08:00' in txt or is_cn_host)
                if has_bj:
                    iso = f'{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}T{hh:02d}:{mm:02d}:00+08:00'
                    out['deadline'] = {'value': iso, 'line': ln['number']}
                    break
        elif is_cn_host:
            dm = list(re.finditer(r'(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?', txt))
            if dm:
                dlast = dm[-1]
                iso = f'{int(dlast[1]):04d}-{int(dlast[2]):02d}-{int(dlast[3]):02d}T23:59:00+08:00'
                out['deadline'] = {'value': iso, 'line': ln['number']}
                break

    # 2. Student eligibility
    for ln in lines:
        txt = ln['text']
        if re.search(
            r'(?:仅限|限|须为).{0,14}(?:全日制|普通高校|高等院校|高校)?(?:在校|在读)(?:大学生|学生|本科|专科|硕|博|研究生)'
            r'|全日制非成人教育的各类高等院校在校'
            r'|面向.{0,8}(?:全国|各)?(?:普通)?(?:高等院校|高校)(?:全日制)?(?:在校|在读)(?:生|学生|大学生)(?!.{0,10}(?:及|和|与|或).{0,6}(?:社会|企业|开发者))',
            txt,
        ):
            out['student_only'] = {'value': True, 'line': ln['number']}
            break
        if re.search(r'面向全社会|社会(?:各界|人士|开发者)|企业开发者|不限(?:身份|学历|职业)|高校学生.{0,12}(?:开发者|企业|社会)', txt):
            out['student_only'] = {'value': False, 'line': ln['number']}
            break

    # 3. Online vs Offline requirement
    offline_hit = None
    online_hit = None
    for ln in lines:
        txt = ln['text']
        if re.search(r'线下(?:答辩|决赛|盛典|路演|评审)|现场(?:决赛|答辩|比赛)|必须到场', txt) and not re.search(r'可选择线下|线上或线下', txt):
            offline_hit = {'value': False, 'line': ln['number']}
            break
        if not online_hit and re.search(r'全程线上|所有环节线上|线上提交作品与评测|全程支持云参赛', txt):
            online_hit = {'value': True, 'line': ln['number']}
    if offline_hit:
        out['online'] = offline_hit
    elif online_hit:
        out['online'] = online_hit

    # 4. Region
    for ln in lines:
        txt = ln['text']
        if re.search(r'不限地区|参赛地区不限|面向全国|面向全球|全国高校', txt):
            out['region'] = {'value': '不限', 'line': ln['number']}
            break

    from .notice_facts import extract_facts
    materials = [f for f in extract_facts(lines) if f['kind'] == 'material']
    if materials:
        first = materials[0]
        out['deliverables'] = {'value': first['value'], 'line': first['line']}
        return out
    fallback_deliv = None
    for ln in lines:
        txt = ln['text']
        if re.search(r'真实性|不得侵犯|版权声明|必须为团队原创', txt):
            continue
        if re.match(r'^\d{2}[｜|]', txt):
            continue
        if re.search(r'(?:提交材料|交付材料|交付物|作品要求|申报材料|提交内容)[：:\s]|(?:提交|上传|交付).{0,24}(?:源码|代码|报告|方案|论文|视频|PPT|压缩包|ZIP|PDF|模型)', txt, re.I):
            out['deliverables'] = {'value': txt[:240], 'line': ln['number']}
            break
        if not fallback_deliv and re.search(r'(?:提交|上传|交付).{0,16}(?:作品|应用|演示)', txt):
            fallback_deliv = {'value': txt[:240], 'line': ln['number']}
    if 'deliverables' not in out and fallback_deliv:
        out['deliverables'] = fallback_deliv

    return out
