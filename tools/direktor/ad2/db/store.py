"""Reference transaction boundaries for Director. Offline only. No network adapters.
RemLab (T-20261217-ai-director-2 B): копия kit/stage03/db/store.py; изменён только выбор библиотеки SQLite ниже."""
import sqlite3, uuid, hashlib, json, argparse
if not (sqlite3.sqlite_version_info >= (3, 51, 3) or sqlite3.sqlite_version_info in [(3, 44, 6), (3, 50, 7)]):
    try:  # CI ubuntu-24.04 + setup-python связан с системной SQLite 3.45.1; sqlean.py несёт 3.55 (requirements-ci-ops.txt)
        import sqlean as sqlite3
    except ImportError:
        pass  # connect() откажет с понятной причиной
from contextlib import contextmanager
from pathlib import Path

SQL=Path(__file__).with_name('001.sql')
def uid(): return uuid.uuid4().hex
def encode(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(x): return hashlib.sha256(x.encode() if isinstance(x,str) else x).hexdigest()
class Conflict(Exception): pass
def check(ok,why='stale or conflicting request'):
    if not ok: raise Conflict(why)

def connect(path):
    v=sqlite3.sqlite_version_info
    check(v>=(3,51,3) or v in [(3,44,6),(3,50,7)],'Use a patched SQLite build (recommended >=3.51.3)')
    c=sqlite3.connect(path,timeout=5,isolation_level=None)
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA recursive_triggers=ON')
    c.execute('PRAGMA synchronous=FULL')
    check(c.execute('PRAGMA foreign_keys').fetchone()==(1,))
    return c

def init(path,project='remlab'):
    sql=SQL.read_text(encoding='utf8')
    c=connect(path)
    try:
        v=c.execute('PRAGMA user_version').fetchone()[0]
        if v:
            check(v==1 and c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()==(sha(sql),),'unknown revision or schema file changed')
            check(c.execute('SELECT project_id FROM project').fetchone()==(project,),'wrong project')
            check(c.execute('PRAGMA journal_mode').fetchone()==('wal',),'unexpected journal')
            return
        check(not c.execute('SELECT 1 FROM sqlite_master').fetchone(),'refusing non-empty unmanaged DB')
        check(c.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',))
        c.executescript('BEGIN IMMEDIATE;\n'+sql)
        c.execute("INSERT INTO schema_versions(version,digest) VALUES(1,?)",(sha(sql),))
        c.execute("INSERT INTO project VALUES(1,?,?,1,'unassigned',1,'shadow')",(project,uid()))
        c.execute('PRAGMA user_version=1')
        c.commit()
    finally: c.close()

@contextmanager
def tx(path,read=False):
    check(Path(path).is_file(),'run init first')
    c=connect(path)
    try:
        check(c.execute('PRAGMA user_version').fetchone()==(1,),'unsupported database')
        check(c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()==(sha(SQL.read_text(encoding='utf8')),),'migration mismatch')
        check(c.execute('PRAGMA journal_mode').fetchone()==('wal',),'unexpected journal')
        if read: c.execute('PRAGMA query_only=ON')
        c.execute('BEGIN' if read else 'BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally: c.close()

def audit(c,kind,subject,actor='service',corr=None,**details):
    c.execute('INSERT INTO history(event_id,correlation,kind,actor,subject,details) VALUES(?,?,?,?,?,?)',
              (uid(),corr or subject,kind,actor,subject,encode(details)))

def token(c):
    return c.execute('SELECT instance,epoch,session,policy FROM project').fetchone()
def auth(c,t):
    check(token(c)==t and c.execute("SELECT mode FROM project").fetchone()==('active',),'authority rejected')

def receive(c,source,delivery,bot,chat,mid,rev,kind,ref,received):
    key=sha(encode([source,bot,chat,mid,rev]))
    digest=sha(encode([key,kind,ref]))
    old=c.execute("SELECT id,digest FROM inbox WHERE id IN (SELECT msg FROM inbound_keys WHERE source=? AND bot=? AND delivery=?) OR id=?",(source,bot,delivery,key)).fetchall()
    if old:
        check(old==[(key,digest)],'delivery or revision collision')
        c.execute("INSERT INTO inbound_keys VALUES(?,?,?,?) ON CONFLICT DO NOTHING",(source,bot,delivery,key))
        return key
    c.execute('INSERT INTO inbox VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,source,delivery,bot,chat,mid,rev,kind,ref,digest,received))
    audit(c,'received',key)
    return key

def create(c,job,title,criteria,origin,state='inbox'):
    c.execute('INSERT INTO tasks(id,title,rev,state) VALUES(?,?,1,?)',(job,title,state))
    c.execute('INSERT INTO revisions(task,rev,spec,criteria,origin) VALUES(?,1,?,?,?)',(job,title,criteria,origin))
    audit(c,'task_created',job,state=state)

def move(c,job,version,state):
    check(c.execute('UPDATE tasks SET state=?,version=version+1 WHERE id=? AND version=? AND state<>?',(state,job,version,state)).rowcount==1)
    audit(c,'transition',job,state=state,version=version+1)
def revise(c,job,version,title,criteria,origin):
    rev=c.execute('SELECT rev FROM tasks WHERE id=?',(job,)).fetchone()[0]+1
    check(c.execute("UPDATE tasks SET state='ready',title=?,version=version+1,rev=? WHERE id=? AND version=?",(title,rev,job,version)).rowcount==1)
    c.execute('INSERT INTO revisions(task,rev,spec,criteria,origin) VALUES(?,?,?,?,?)',(job,rev,title,criteria,origin))
    audit(c,'revision',job,rev=rev,version=version+1)

def issue(c,t,k,job,v,permit,action,target,payload,units=1,*,basis,forecast,due):
    auth(c,t)
    h=sha(encode([job,v,permit,action,target,payload,units]))
    prev=c.execute('SELECT id,payload_hash FROM operations WHERE intent=?',(k,)).fetchone()
    if prev:
        check(prev[1]==h,'different intent under same key')
        return prev[0]
    rev=c.execute('SELECT rev FROM tasks WHERE id=? AND version=?',(job,v)).fetchone()
    check(rev)
    d,op=uid(),uid()
    c.execute('INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?)',(d,job,rev[0],v,*t,basis,forecast,due))
    c.execute('INSERT INTO operations(id,intent,payload_hash,payload_ref,decision,permit,action,target,units) VALUES(?,?,?,?,?,?,?,?,?)',
              (op,k,h,payload,d,permit,action,target,units))
    audit(c,'queued',op,t[2],k,decision=d)
    return op

def claim(c,t,op):
    auth(c,t)
    check(c.execute("UPDATE operations SET status='inflight' WHERE id=? AND status='queued'",(op,)).rowcount==1)
    audit(c,'claimed',op,t[2])
def uncertain(c,op):
    check(c.execute("UPDATE operations SET status='unknown' WHERE id=? AND status='inflight'",(op,)).rowcount==1)
    audit(c,'unknown',op)
def reconcile(c,op,provider,ext,outcome,proof):
    row=(op,provider,ext,outcome,proof)
    prev=c.execute('SELECT op,provider,external_id,outcome,evidence FROM receipts WHERE op=?',(op,)).fetchone()
    if prev: check(prev==row); return
    c.execute('INSERT INTO receipts(op,provider,external_id,outcome,evidence) VALUES(?,?,?,?,?)',row)
    audit(c,outcome,op)

def drain(c,t):
    auth(c,t)
    c.execute("UPDATE project SET mode='draining'")
    audit(c,'draining',t[2])
def handover(c,t,new):
    check(token(c)==t and new and new!=t[2])
    check(c.execute("UPDATE project SET epoch=epoch+1,session=?,mode='active' WHERE mode='draining'",(new,)).rowcount==1)
    audit(c,'handover',new,previous=t[2],epoch=t[1]+1)

def complete(c,t,job,v,artifact,criteria,proof):
    auth(c,t)
    rev=c.execute('SELECT rev FROM tasks WHERE id=? AND version=?',(job,v)).fetchone()
    check(rev)
    verdict=uid()
    c.execute("INSERT INTO verdicts(id,task,rev,artifact,reviewer,criteria,evidence,result) VALUES(?,?,?,?,?,?,?,'pass')",
              (verdict,job,rev[0],artifact,t[2],criteria,proof))
    move(c,job,v,'accepted')
    audit(c,'accepted',job,t[2],completion=verdict)
    return verdict

def freeze(c,t,r,recipient):
    auth(c,t)
    check(not c.execute("""SELECT 1 FROM deliveries d JOIN reports r ON d.report=r.id
          WHERE r.recipient=? AND d.state IN ('queued','unknown','inflight')""",(recipient,)).fetchone(),'previous release unresolved')
    seq=c.execute('SELECT coalesce(max(seq),0) FROM history').fetchone()[0]
    rows=c.execute("""SELECT v.id,v.task,v.rev FROM verdicts v JOIN tasks t ON t.id=v.task AND t.rev=v.rev
          WHERE v.result='pass' AND t.state='accepted' AND NOT EXISTS
          (SELECT 1 FROM report_items i JOIN deliveries d ON d.report=i.report JOIN reports s ON s.id=i.report
           WHERE i.completion=v.id AND d.state='confirmed' AND s.recipient=?)
          ORDER BY v.task""",(recipient,)).fetchall()
    text=encode({'completed':rows,'tasks':c.execute('SELECT id,rev,version,state FROM tasks ORDER BY id').fetchall()})
    c.execute('INSERT INTO reports(id,snapshot,recipient,text,digest) VALUES(?,?,?,?,?)',(r,encode([t,seq]),recipient,text,sha(text)))
    c.executemany('INSERT INTO report_items VALUES(?,?)',[(r,x[0]) for x in rows])
    c.execute("INSERT INTO deliveries(id,report,state) VALUES(?,?,'queued')",(uid(),r))
    audit(c,'frozen',r)
def send_claim(c,t,r):
    auth(c,t)
    s=c.execute('SELECT snapshot FROM reports WHERE id=?',(r,)).fetchone()
    check(s and tuple(json.loads(s[0])[0])==t,'rebuild obsolete release')
    check(c.execute("UPDATE deliveries SET state='inflight' WHERE report=? AND state='queued'",(r,)).rowcount==1)
    audit(c,'sending',r)
def ack(c,r,receipt):
    row=c.execute('SELECT state,receipt FROM deliveries WHERE report=?',(r,)).fetchone()
    if row==('confirmed',receipt): return
    check(row and row[0] in ('inflight','unknown') and receipt)
    c.execute("UPDATE deliveries SET state='confirmed',receipt=? WHERE report=?",(receipt,r))
    audit(c,'delivered',r)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('db')
    a=p.parse_args()
    init(a.db)
    with tx(a.db,True) as c: print(c.execute('SELECT project_id,mode FROM project').fetchone())
