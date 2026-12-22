"""Offline C07 pilot. Use inside stage 03 store.tx, propagate errors to rollback."""
from collections import deque
import json
import store as s

def read(c, kind, key):
    row=c.execute('SELECT details FROM history WHERE kind=? AND subject=?',
                  ('r11.'+kind,key)).fetchone()
    return json.loads(row[0]) if row else None

def once(c,kind,key,**data):
    prev=read(c,kind,key)
    if prev is None:
        s.audit(c,'r11.'+kind,key,**data)
    else:
        s.check(prev==data,'conflicting record')

def define(c,t,pool,currency,cap,proof):
    s.auth(c,t)
    s.check(pool and proof and len(currency)==3 and currency.isalpha() and currency.isupper())
    s.check(cap is None or (type(cap) is int and cap>=0))
    once(c,'pool',pool,currency=currency,cap=cap,proof=proof)

def bind(c,t,permit,pool,items,job,version,*,new_trial,approved,preflight,not_worse,owner_ok,evidence):
    # Each item key identifies one approved work unit, including variant and attempt.
    s.auth(c,t)
    gate=quality(new_trial=new_trial,items=items,approved=approved,preflight=preflight,
                 not_worse=not_worse,owner_ok=owner_ok)
    s.check(gate in {'trial','series'} and evidence and evidence.strip(),'no release evidence')
    row=c.execute("SELECT max_units FROM grants WHERE id=? AND action='order'",(permit,)).fetchone()
    s.check(row and read(c,'pool',pool) and items and len(set(items))==len(items)<=row[0])
    s.check(not c.execute("SELECT 1 FROM operations WHERE permit=? AND id NOT IN "
                          "(SELECT subject FROM history WHERE kind='r11.reserve')",(permit,)).fetchone())
    once(c,'scope',permit,pool=pool,items=sorted(items),job=job,version=version,gate=gate,evidence=evidence)

def active(c):
    return c.execute("""SELECT o.id,o.target,o.status,h.details FROM operations o
        JOIN history h ON h.subject=o.id AND h.kind='r11.reserve'
        WHERE o.status NOT IN ('cancelled','failed')""").fetchall()

def balance(c,pool):
    p=read(c,'pool',pool)
    s.check(p)
    booked=held=unknown=0
    for op,provider,status,raw in active(c):
        record=json.loads(raw)
        if record['pool']!=pool:
            continue
        bills=c.execute('SELECT currency,micros FROM costs WHERE op=?',(op,)).fetchall()
        s.check(all(cur==p['currency'] for cur,_ in bills),'currency mismatch')
        paid=sum(n for _,n in bills)
        booked+=paid
        if status=='review':          # Z109 аудит-4: операция на ручной проверке (стоп по словам владельца/журналам) резерв пула НЕ держит — освобождается сразу при переводе в review
            continue
        if not read(c,'final',op):
            if record['upper'] is None:
                unknown+=1
            else:
                held+=max(0,record['upper']-paid)
    return booked,held,unknown

def capacity(c,external):
    # external excludes machines already matched to this queue.
    s.check(type(external) is int and external>=0,'need reconciled inventory')
    return external+sum(1 for op,target,status,_ in active(c)
                        if target=='salad' and status!='review' and not read(c,'stopped',op))     # review машину не держит (не взята в работу)

def order(c,t,job,version,permit,item,provider,upper,*,external=None,cel=None,mashin=1):
    s.auth(c,t)
    scope=read(c,'scope',permit)
    s.check(scope and (scope["job"],scope["version"])==(job,version) and item in scope['items'] and provider in {'salad','clore'},'scope')
    pool=scope['pool']
    p=read(c,'pool',pool)
    s.check(upper is None or (type(upper) is int and upper>=0))
    import proverka                          # Z109: проверка «можно ли» (слова владельца, потолки, журналы) — до создания операции; стенд — метка ad2.stend
    guard=proverka.vhod_order(c,item,permit,provider,cel,upper,mashin,external)
    intent=s.sha(s.encode(['r11',item,permit]))
    payload=s.encode([item,provider,pool,upper])
    previous=c.execute('SELECT id,status FROM operations WHERE intent=?',(intent,)).fetchone()
    if previous:
        s.check(previous[1] not in ('failed','cancelled'),'new approved attempt required')
    else:
        s.check(not any(json.loads(r)['item']==item for *_,r in active(c)),'already allocated')
        if provider=='salad':
            s.check(capacity(c,external)<50,'fleet full')
        if p['cap'] is not None:
            paid,held,unbounded=balance(c,pool)
            s.check(not unbounded and upper is not None and paid+held+upper<=p['cap'],'budget')
    op=s.issue(c,t,intent,job,version,permit,'order',provider,payload,
               basis=p['proof'],forecast='demo',due='2030-01-01T00:00Z')
    once(c,'reserve',op,pool=pool,item=item,upper=upper)
    proverka.posle_order(c,t,op,guard)
    return op

def claim(c,t,op,*,external=None):
    import proverka                          # Z109: проверка повторяется в момент взятия в работу
    proverka.vhod_claim(c,op,external)
    r=read(c,'reserve',op)
    s.check(r)
    p=read(c,'pool',r['pool'])
    if p['cap'] is not None:
        paid,held,unknown=balance(c,r['pool'])
        s.check(not unknown and paid+held<=p['cap'],'exposure changed')
    if c.execute('SELECT target FROM operations WHERE id=?',(op,)).fetchone()==('salad',):
        s.check(capacity(c,external)<=50,'fleet changed')
    s.auth(c, t)                                 # доработка-11: всё, что может упасть (токен, состояние, «можно взять»), — ДО записи взятия
    s.check(c.execute("SELECT 1 FROM operations WHERE id=? AND status='queued'", (op,)).fetchone())
    s.check(c.execute('SELECT 1 FROM actionable WHERE id=?', (op,)).fetchone(), 'not actionable')
    proverka.pered_vzyatiem(c, op, external)     # запись ad2.plat.vzyatie (одноразовая, ≤5 с) — сразу перед UPDATE; между ними ничего, что бросает
    s.claim(c,t,op)

def bill(c,op,provider,entry,micros,currency,source):
    r=read(c,'reserve',op)
    s.check(r and read(c,'pool',r['pool'])['currency']==currency and entry and source)
    s.check(type(micros) is int)
    net=sum(n for n, in c.execute("SELECT micros FROM costs WHERE op=?",(op,)))
    row=(provider,entry,op,micros,currency,source)
    prior=c.execute('SELECT provider,entry,op,micros,currency,source FROM costs WHERE provider=? AND entry=?',
                    (provider,entry)).fetchone()
    if prior:
        s.check(prior==row,'billing collision')
        return
    s.check(net+micros>=0,'unmatched refund')
    s.check(c.execute('SELECT target FROM operations WHERE id=?',(op,)).fetchone()==(provider,))
    c.execute('INSERT INTO costs(provider,entry,op,micros,currency,source) VALUES(?,?,?,?,?,?)',row)
    s.audit(c,'r11.cost',op,entry=entry,provider=provider)

def closed(c,op,provider,external_id,proof,*,final_bill=None):
    # Observations from a trusted adapter only. Does not issue a stop command.
    s.check(proof and c.execute("SELECT provider,external_id FROM receipts WHERE op=? AND outcome='confirmed'",
                                 (op,)).fetchone()==(provider,external_id))
    once(c,'stopped',op,proof=proof)
    if final_bill:
        once(c,'final',op,proof=final_bill)

def quality(*,new_trial,items,approved,preflight,not_worse,owner_ok):
    if type(new_trial) is not bool or preflight is not True or not items or not set(items)<=set(approved) or len(set(items))!=len(items):
        return 'hold'
    if new_trial:
        return 'trial' if len(items)==1 else 'hold'
    return 'series' if not_worse is True and owner_ok is True else 'review'

def route(*,state,minutes,clore_ready):
    if state=='unknown': return 'reconcile'
    if state=='image_free': return 'monitor-download'
    if state=='assigned': return 'use-assigned'
    if state=='searching': return 'verify-and-cancel' if minutes>=30 else 'wait'
    if state=='absent': return 'clore' if clore_ready else 'prepare'
    return 'review'

def resource(*,owned,protected,running,silence,idle,series=False,next_ready=False,salad=False):
    if owned is not True or protected is not False: return 'do-not-touch'
    if type(running) is not bool or (running and (silence is None or silence<0)): return 'reconcile'
    if running: return 'diagnose' if silence>10 else 'monitor'
    if idle is None or idle<0: return 'reconcile'
    if salad is True and series is True and next_ready is True and idle<20: return 'keep-series'
    return 'stop-candidate'

def fair(branches,slots,*,last=None):
    """Round robin on approved, ready, non-overlapping units only."""
    keys=list(branches)
    if last in keys:
        i=keys.index(last)+1
        keys=keys[i:]+keys[:i]
    queues=deque(deque(branches[k]) for k in keys if branches[k])
    flat=[x for q in queues for x in q]
    s.check(len(flat)==len(set(flat)) and type(slots) is int and slots>=0)
    out=[]
    while queues and len(out)<slots:
        q=queues.popleft()
        out.append(q.popleft())
        if q: queues.append(q)
    return out
