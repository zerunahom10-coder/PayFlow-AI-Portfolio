"""Durable ledger and outbox. All amounts are integer USD cents."""
import sqlite3, os, uuid, json, time, hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from . import risk

DB = Path(os.getenv("PAYFLOW_DB", "data/payflow.sqlite3"))
_DB_CONTEXT = ContextVar("payflow_workspace_db", default=None)
@contextmanager
def use_db(path):
    token=_DB_CONTEXT.set(Path(path))
    try: yield
    finally: _DB_CONTEXT.reset(token)

class Conflict(Exception): pass
class NotFound(Exception): pass
class Invalid(Exception): pass

def connect():
    path=_DB_CONTEXT.get() or DB
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    return c

@contextmanager
def transaction():
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    except:
        c.rollback()
        raise
    finally:
        c.close()

def init():
    c=connect()
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY, name TEXT NOT NULL, opening INTEGER NOT NULL, balance INTEGER NOT NULL CHECK(balance>=0));
        CREATE TABLE IF NOT EXISTS transfers(id TEXT PRIMARY KEY, idem TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL, source TEXT REFERENCES accounts(id), destination TEXT REFERENCES accounts(id), amount INTEGER CHECK(amount>0), created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, transfer_id TEXT REFERENCES transfers(id), account_id TEXT REFERENCES accounts(id), delta INTEGER CHECK(delta!=0), UNIQUE(transfer_id, account_id));
        CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY, transfer_id TEXT UNIQUE REFERENCES transfers(id), payload TEXT, state TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, next_attempt REAL DEFAULT 0, last_error TEXT);
        CREATE TABLE IF NOT EXISTS receipts(event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, delivered REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS outbox_due ON outbox(state,next_attempt);
        CREATE INDEX IF NOT EXISTS transfers_source_created ON transfers(source,created);
        CREATE INDEX IF NOT EXISTS transfers_pair ON transfers(source,destination);
        CREATE TABLE IF NOT EXISTS risk_assessments(
            id TEXT PRIMARY KEY, idem TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
            source TEXT NOT NULL REFERENCES accounts(id), destination TEXT NOT NULL REFERENCES accounts(id),
            amount INTEGER NOT NULL CHECK(amount>0), created REAL NOT NULL,
            decision TEXT NOT NULL CHECK(decision IN ('approved','review','blocked')),
            score REAL NOT NULL CHECK(score>=0 AND score<=100), details TEXT NOT NULL,
            transfer_id TEXT UNIQUE REFERENCES transfers(id)
        );
        CREATE TABLE IF NOT EXISTS review_resolutions(
            assessment_id TEXT PRIMARY KEY REFERENCES risk_assessments(id),
            resolution TEXT NOT NULL CHECK(resolution IN ('approved','rejected','cancelled')),
            actor TEXT NOT NULL, resolved REAL NOT NULL, recheck TEXT
        );
        """)
        for id,name,balance in [('A100','Everyday checking',250000),('A200','Emergency savings',500000),('A300','Travel fund',100000),('A400','Business checking',1250000)]:
            c.execute("INSERT OR IGNORE INTO accounts VALUES(?,?,?,?)",(id,name,balance,balance))
    finally: c.close()

def validate(source, destination, amount):
    if source==destination or type(amount)!=int or not 1<=amount<=100000000:
        raise Invalid("Choose different accounts and a positive integer amount in cents.")

def check_accounts(c, source, destination, amount):
    a=c.execute("SELECT * FROM accounts WHERE id=?",(source,)).fetchone()
    b=c.execute("SELECT * FROM accounts WHERE id=?",(destination,)).fetchone()
    if not a or not b: raise Invalid("Account not found")
    if a['balance']<amount: raise Conflict("Insufficient funds")
    return a

def assess(c, source, destination, amount, balance, now):
    recent=c.execute("SELECT count(*) FROM transfers WHERE source=? AND created>=?",(source,now-600)).fetchone()[0]
    typical=c.execute("SELECT avg(amount) FROM (SELECT amount FROM transfers WHERE source=? ORDER BY created DESC LIMIT 20)",(source,)).fetchone()[0]
    known=c.execute("SELECT 1 FROM transfers WHERE source=? AND destination=? LIMIT 1",(source,destination)).fetchone()
    return risk.predict(amount,balance,typical or 25000,recent,not known)

def preview(source,destination,amount):
    validate(source,destination,amount)
    c=connect()
    try:
        c.execute("BEGIN")
        a=check_accounts(c,source,destination,amount)
        return assess(c,source,destination,amount,a['balance'],time.time())
    finally:
        c.close()

def recorded_result(c, row):
    r=dict(row)
    if row['transfer_id']:
        t=dict(c.execute("SELECT * FROM transfers WHERE id=?",(row['transfer_id'],)).fetchone())
    else:
        t={"id":None, "source":row['source'], "destination":row['destination'], "amount":row['amount']}
    resolution=c.execute("SELECT * FROM review_resolutions WHERE assessment_id=?",(r["id"],)).fetchone()
    t.update(risk=json.loads(r['details']), assessment_id=r['id'], decision=r['decision'],
             resolution=dict(resolution) if resolution else None)
    return t

def transfer(source, destination, amount, key):
    validate(source,destination,amount)
    if not isinstance(key,str) or not 1<=len(key)<=128: raise Invalid("Invalid idempotency key")
    fp=hashlib.sha256(json.dumps([source,destination,amount]).encode()).hexdigest()
    with transaction() as c:
        # Replay decisions as well as completed transfers. Replays never rescore.
        audit=c.execute("SELECT * FROM risk_assessments WHERE idem=?",(key,)).fetchone()
        if audit:
            if audit['fingerprint']!=fp: raise Conflict("Idempotency key already used for a different request")
            return recorded_result(c,audit), True
        prev=c.execute("SELECT * FROM transfers WHERE idem=?",(key,)).fetchone()
        if prev:  # Pre-AI database compatibility; no retroactive prediction.
            if prev['fingerprint']!=fp: raise Conflict("Idempotency key already used for a different request")
            return {**dict(prev),"decision":"approved","risk":None,"assessment_id":None}, True
        a=check_accounts(c,source,destination,amount)
        now=time.time()
        result=assess(c,source,destination,amount,a['balance'],now)
        tid=None
        if result['decision']=="approved":
            tid=post_payment(c,source,destination,amount,key,fp,now)
        # Review and blocked attempts have an audit entry, never ledger or outbox rows.
        aid=str(uuid.uuid4())
        c.execute("INSERT INTO risk_assessments VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (aid,key,fp,source,destination,amount,now,result['decision'],result['score'],json.dumps(result),tid))
        return recorded_result(c,c.execute("SELECT * FROM risk_assessments WHERE id=?",(aid,)).fetchone()),False

def post_payment(c,source,destination,amount,key,fp,now):
    tid=str(uuid.uuid4())
    c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(tid,key,fp,source,destination,amount,now))
    c.execute("UPDATE accounts SET balance=balance-? WHERE id=?",(amount,source))
    c.execute("UPDATE accounts SET balance=balance+? WHERE id=?",(amount,destination))
    c.executemany("INSERT INTO ledger(transfer_id,account_id,delta) VALUES(?,?,?)",[(tid,source,-amount),(tid,destination,amount)])
    c.execute("INSERT INTO outbox(id,transfer_id,payload) VALUES(?,?,?)",(str(uuid.uuid4()),tid,json.dumps({"type":"payment.completed","transfer_id":tid,"amount_cents":amount})))
    return tid

def resolve_review(aid, action, actor):
    """Caller is an authorized workspace reviewer (approve/reject) or owner (cancel)."""
    if action not in ("approved","rejected","cancelled"): raise Invalid("Invalid resolution")
    with transaction() as c:
        row=c.execute("SELECT * FROM risk_assessments WHERE id=?",(aid,)).fetchone()
        if not row: raise NotFound("Assessment not found")
        if row["decision"]!="review": raise Conflict("Only review-required requests can be resolved")
        prior=c.execute("SELECT * FROM review_resolutions WHERE assessment_id=?",(aid,)).fetchone()
        if prior:
            if prior["resolution"]==action: return recorded_result(c,row),True
            raise Conflict("Review already resolved")
        now=time.time()
        recheck=None
        if action=="approved":
            a=check_accounts(c,row["source"],row["destination"],row["amount"])
            recheck=assess(c,row["source"],row["destination"],row["amount"],a["balance"],now)
            if recheck["decision"]=="blocked": raise Conflict("Current model risk is too high; cannot approve. Reject or cancel instead.")
            tid=post_payment(c,row["source"],row["destination"],row["amount"],row["idem"],row["fingerprint"],now)
            c.execute("UPDATE risk_assessments SET transfer_id=? WHERE id=?",(tid,aid))
        c.execute("INSERT INTO review_resolutions VALUES(?,?,?,?,?)",(aid,action,actor,now,json.dumps(recheck) if recheck else None))
        return recorded_result(c,c.execute("SELECT * FROM risk_assessments WHERE id=?",(aid,)).fetchone()),False

def deliver_one(fail=False):
    """Atomic local delivery; worker processes may run concurrently."""
    with transaction() as c:
        row=c.execute("SELECT * FROM outbox WHERE state='pending' AND next_attempt<=? ORDER BY next_attempt,id LIMIT 1",(time.time(),)).fetchone()
        if not row: return False
        if fail:
            attempts=row['attempts']+1
            c.execute("UPDATE outbox SET attempts=?,state=?,next_attempt=?,last_error=? WHERE id=?",(attempts,'dead' if attempts>=5 else 'pending',time.time()+min(60,2**attempts),'Simulated delivery failure',row['id']))
        else:
            c.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?)",(row['id'],row['payload'],time.time()))
            c.execute("UPDATE outbox SET state='delivered',attempts=attempts+1,last_error=NULL WHERE id=?",(row['id'],))
        return True

def replay(event_id):
    with transaction() as c:
        n=c.execute("UPDATE outbox SET state='pending',attempts=0,next_attempt=0,last_error=NULL WHERE id=? AND state='dead'",(event_id,)).rowcount
        if not n: raise Conflict("Only dead-letter events can be replayed")

def snapshot():
    c=connect()
    try:
        c.execute("BEGIN")
        accounts=[dict(r) for r in c.execute("SELECT * FROM accounts ORDER BY id")]
        transfers=[dict(r) for r in c.execute("SELECT id,source,destination,amount,created FROM transfers ORDER BY created DESC LIMIT 50")]
        events=[dict(r) for r in c.execute("SELECT id,transfer_id,state,attempts,last_error FROM outbox ORDER BY rowid DESC LIMIT 50")]
        ledger=[dict(r) for r in c.execute("SELECT transfer_id,account_id,delta FROM ledger ORDER BY id DESC LIMIT 80")]
        counts={r['state']:r['n'] for r in c.execute("SELECT state,count(*) n FROM outbox GROUP BY state")}
        bad=c.execute("SELECT count(*) FROM (SELECT t.id FROM transfers t LEFT JOIN ledger l ON t.id=l.transfer_id GROUP BY t.id HAVING count(l.id)!=2 OR coalesce(sum(l.delta),0)!=0)").fetchone()[0]
        drift=c.execute("SELECT count(*) FROM accounts a WHERE a.balance!=a.opening+coalesce((SELECT sum(delta) FROM ledger WHERE account_id=a.id),0)").fetchone()[0]
        total=c.execute("SELECT count(*),coalesce(sum(amount),0) FROM transfers").fetchone()
        audits=[{**dict(r),"details":json.loads(r["details"])} for r in c.execute("""SELECT a.id,a.source,a.destination,a.amount,a.created,a.decision,a.score,a.details,a.transfer_id,
                    rr.resolution,rr.actor,rr.resolved FROM risk_assessments a LEFT JOIN review_resolutions rr ON rr.assessment_id=a.id ORDER BY a.created DESC LIMIT 50""")]
        reviews=[{**dict(r),"details":json.loads(r["details"])} for r in c.execute("""SELECT a.id,a.source,a.destination,a.amount,a.created,a.score,a.details
                    FROM risk_assessments a LEFT JOIN review_resolutions rr ON rr.assessment_id=a.id
                    WHERE a.decision='review' AND rr.assessment_id IS NULL ORDER BY a.created LIMIT 100""")]
        open_reviews=c.execute("""SELECT count(*) FROM risk_assessments a LEFT JOIN review_resolutions rr ON rr.assessment_id=a.id
                    WHERE a.decision='review' AND rr.assessment_id IS NULL""").fetchone()[0]
        decisions={r["decision"]:r["n"] for r in c.execute("SELECT decision,count(*) n FROM risk_assessments GROUP BY decision")}
        return {"accounts":accounts,"transfers":transfers,"events":events,"ledger":ledger,"risk_assessments":audits,
                "reviews":reviews,"open_reviews":open_reviews,"risk_counts":{s:decisions.get(s,0) for s in ["approved","review","blocked"]},"model":risk.model_info(),"metrics":{"payments":total[0],"volume":total[1],"balanced":bad==0 and drift==0,"ledger_errors":bad+drift,**{s:counts.get(s,0) for s in ['pending','delivered','dead']}}}
    finally: c.close()
