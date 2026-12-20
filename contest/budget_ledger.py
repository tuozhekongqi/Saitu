"""Standalone transactional model-call ledger; amounts are integer USD microdollars."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4


class BudgetError(RuntimeError):
    pass


class BudgetLedger:
    def __init__(self, path):
        self.path = str(path)
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS call_prices (version TEXT PRIMARY KEY, model TEXT NOT NULL, input_rate INTEGER NOT NULL, output_rate INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS external_call_meta (id TEXT PRIMARY KEY, engine TEXT NOT NULL, evidence TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS model_calls (id TEXT PRIMARY KEY, project TEXT NOT NULL, month TEXT NOT NULL, version TEXT NOT NULL, reserved INTEGER NOT NULL, actual INTEGER, state TEXT NOT NULL)')
            db.execute('''CREATE TABLE IF NOT EXISTS call_usage (
                id TEXT PRIMARY KEY, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                capacity_overrun INTEGER NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS call_limits (
                id TEXT PRIMARY KEY, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL)''')
            db.execute('CREATE TABLE IF NOT EXISTS call_overrun_ack (id TEXT PRIMARY KEY, evidence TEXT NOT NULL)')

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def check(*values):
        if any(type(v) is not int or not 0 <= v <= 10**12 for v in values):
            raise ValueError('Expected nonnegative bounded integers')

    def price(self, version, model, input_rate, output_rate):
        self.check(input_rate, output_rate)
        with self.transaction() as db:
            db.execute('INSERT INTO call_prices VALUES (?,?,?,?)', (version, model, input_rate, output_rate))

    def ensure_price(self, version, model, input_rate, output_rate):
        self.check(input_rate, output_rate)
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO call_prices VALUES (?,?,?,?)", (version,model,input_rate,output_rate))
            if db.execute("SELECT model,input_rate,output_rate FROM call_prices WHERE version=?", (version,)).fetchone() != (model,input_rate,output_rate):
                raise BudgetError("Price version collision")

    def records(self):
        with self.transaction() as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute('''SELECT c.*, e.engine AS external_engine, e.evidence AS external_evidence,
                u.input_tokens, u.output_tokens, p.model, p.input_rate, p.output_rate,
                l.input_tokens AS max_input_tokens, l.output_tokens AS max_output_tokens,
                (COALESCE(c.actual > c.reserved, 0) OR COALESCE(u.capacity_overrun, 0)) AS overrun,
                a.evidence AS overrun_acknowledgment
                FROM model_calls c LEFT JOIN external_call_meta e ON c.id=e.id
                LEFT JOIN call_usage u ON c.id=u.id LEFT JOIN call_prices p ON c.version=p.version
                LEFT JOIN call_limits l ON c.id=l.id
                LEFT JOIN call_overrun_ack a ON c.id=a.id ORDER BY c.rowid''')]

    @staticmethod
    def _require_no_overrun(db):
        if db.execute('''SELECT 1 FROM model_calls c LEFT JOIN call_usage u ON u.id=c.id
            WHERE c.state='settled' AND (c.actual>c.reserved OR u.capacity_overrun=1)
            AND NOT EXISTS (SELECT 1 FROM call_overrun_ack a WHERE a.id=c.id) LIMIT 1''').fetchone():
            raise BudgetError('Unacknowledged provider budget overrun')

    def acknowledge_overrun(self, key, evidence):
        if not isinstance(evidence, str) or not 1 <= len(evidence.strip()) <= 500:
            raise BudgetError('Provider evidence reference required')
        with self.transaction() as db:
            row = db.execute('''SELECT 1 FROM model_calls c LEFT JOIN call_usage u ON c.id=u.id
                WHERE c.id=? AND c.state='settled' AND (c.actual>c.reserved OR u.capacity_overrun=1)''',
                (key,)).fetchone()
            if not row:
                raise BudgetError('No settled overrun for this call')
            db.execute('INSERT OR IGNORE INTO call_overrun_ack VALUES (?,?)', (key, evidence.strip()))

    @staticmethod
    def cost(a, b, x, y):
        return (a*x+b*y+999999)//1000000

    def reserve(self, project, version, input_limit, output_limit, project_budget, monthly_budget, *, exclusive=False):
        self.check(input_limit, output_limit, project_budget, monthly_budget)
        month = datetime.now(timezone.utc).strftime('%Y-%m')
        with self.transaction() as db:
            self._require_no_overrun(db)
            rates = db.execute('SELECT input_rate,output_rate FROM call_prices WHERE version=?', (version,)).fetchone()
            if rates is None:
                raise BudgetError('Unknown price version')
            if db.execute("SELECT 1 FROM model_calls c JOIN external_call_meta e ON e.id=c.id WHERE c.state!='settled' LIMIT 1").fetchone() or db.execute("SELECT 1 FROM model_calls WHERE state='unknown' LIMIT 1").fetchone() or (exclusive and db.execute("SELECT 1 FROM model_calls WHERE state='reserved' LIMIT 1").fetchone()):
                raise BudgetError('Unreconciled call')
            amount = self.cost(*rates, input_limit, output_limit)
            for field, value, limit in [('project', project, project_budget), ('month', month, monthly_budget)]:
                used = db.execute(f'SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) FROM model_calls WHERE {field}=?', (value,)).fetchone()[0]
                if used + amount > limit:
                    raise BudgetError('Budget exhausted: '+field)
            key = uuid4().hex
            db.execute('INSERT INTO model_calls VALUES (?,?,?,?,?,NULL,?)', (key, project, month, version, amount, 'reserved'))
            db.execute('INSERT INTO call_limits VALUES (?,?,?)', (key, input_limit, output_limit))
            return key

    def unknown(self, key):
        with self.transaction() as db:
            if db.execute("UPDATE model_calls SET state='unknown' WHERE id=? AND state='reserved'", (key,)).rowcount != 1:
                raise BudgetError('Invalid transition')

    def settle(self, key, input_tokens, output_tokens):
        self.check(input_tokens, output_tokens)
        with self.transaction() as db:
            if db.execute('SELECT 1 FROM external_call_meta WHERE id=?',(key,)).fetchone(): raise BudgetError('External calls require direct-money reconciliation')
            row = db.execute('SELECT c.state,p.input_rate,p.output_rate FROM model_calls c JOIN call_prices p ON p.version=c.version WHERE c.id=?', (key,)).fetchone()
            if not row or row[0] not in ('reserved','unknown'):
                raise BudgetError('Invalid settlement')
            amount = self.cost(*row[1:], input_tokens, output_tokens)
            limits = db.execute('SELECT input_tokens,output_tokens FROM call_limits WHERE id=?', (key,)).fetchone()
            capacity_overrun = bool(limits and (input_tokens > limits[0] or output_tokens > limits[1]))
            db.execute('INSERT INTO call_usage VALUES (?,?,?,?)',
                       (key, input_tokens, output_tokens, int(capacity_overrun)))
            db.execute("UPDATE model_calls SET actual=?,state='settled' WHERE id=?", (amount,key))
            return amount

    def reserve_external(self, project, engine, cap, project_budget, monthly_budget):
        """Reserve an externally enforced monetary cap (not synthetic token usage)."""
        self.check(cap,project_budget,monthly_budget)
        if engine not in ('codex','claude') or cap<=0: raise BudgetError('Invalid external cap')
        month=datetime.now(timezone.utc).strftime('%Y-%m'); key=uuid4().hex
        with self.transaction() as db:
            self._require_no_overrun(db)
            if db.execute("SELECT 1 FROM model_calls WHERE state!='settled' LIMIT 1").fetchone(): raise BudgetError('Unreconciled call')
            for field,value,limit in [('project',project,project_budget),('month',month,monthly_budget)]:
                used=db.execute(f'SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) FROM model_calls WHERE {field}=?',(value,)).fetchone()[0]
                if used+cap>limit: raise BudgetError('Budget exhausted: '+field)
            db.execute('INSERT INTO model_calls VALUES (?,?,?,?,?,NULL,?)',(key,project,month,'external-money-v1',cap,'reserved'))
            db.execute('INSERT INTO external_call_meta VALUES (?,?,NULL)',(key,engine))
        return key

    def settle_external(self,key,actual,evidence):
        self.check(actual)
        if not isinstance(evidence,str) or not 1<=len(evidence.strip())<=500: raise BudgetError('Provider billing evidence reference required')
        with self.transaction() as db:
            row=db.execute('SELECT c.state,c.reserved FROM model_calls c JOIN external_call_meta e ON c.id=e.id WHERE c.id=?',(key,)).fetchone()
            if not row or row[0] not in ('reserved','unknown'): raise BudgetError('Invalid external settlement')
            db.execute("UPDATE model_calls SET actual=?,state='settled' WHERE id=?",(actual,key))
            db.execute('UPDATE external_call_meta SET evidence=? WHERE id=?',(evidence,key))
            return {'actual_micro_usd':actual,'overrun':actual>row[1]}
