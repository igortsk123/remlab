"""RemLab v0.4. Pure triage and proposal validation. No I/O or model calls.
Run python3 director.py for offline examples. All inputs must come from a trusted adapter.
"""
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Item:
    task: str
    rev: int
    version: int
    state: str
    signal: str = 'quiet'
    allowed: tuple = ()       # actions permitted by service for this item
    evidence: tuple = ()      # IDs actually supplied to Claude

@dataclass(frozen=True)
class Snapshot:
    id: str
    authority: tuple          # instance, epoch, session, policy
    order: tuple              # flattened, confirmed priorities
    items: tuple
    now: int                  # UTC epoch seconds
    order_version: int = 1
    mode: str = 'shadow'
    night: bool = False
    urgent: bool = False      # unresolved urgent input, handled separately

# Only events requiring judgment reach the model. Rules are applied per task.
CHOICES = {
    'ready': ('delegate','verify','wait'),
    'blocked': ('verify','replan','ask_owner','wait'),
    'late': ('verify','replan','wait'),
    'conflict': ('verify','wait'),
    'review': ('verify','recommend_pass','return','wait'),
    'failed': ('verify','return','replan','wait'),
    'new_request': ('verify','replan','ask_owner','wait'),
    'priority_changed': ('verify','replan','wait'),
    'quality_unknown': ('verify','wait'),
    'overlap': ('replan','verify','wait'),
}

def route(s, i):
    """Return next handling step and permitted proposals. Never perform a side effect."""
    if i.signal == 'stop': return 'hold_and_reconcile', ()
    if i.signal == 'unknown_effect': return 'reconcile', ()
    if s.urgent: return 'handle_owner_first', ()
    if s.mode not in ('active','shadow'): return 'hold', ()
    if i.state in ('legacy','accepted','cancelled'): return 'archive_or_revise', ()
    if i.state not in ('inbox','ready','running','blocked','review','released'):
        return 'invalid', ()
    if i.signal == 'owner_only': return ('morning' if s.night else 'owner'), ()
    if i.signal == 'quiet': return 'observe', ()
    if i.signal == 'healthy': return 'observe', ()
    if i.signal == 'missing': return 'refresh_source', ()
    if i.signal not in CHOICES: return 'invalid', ()
    if not s.order and i.signal in ('ready','priority_changed'):
        return ('morning' if s.night else 'owner'), ()
    actions = tuple(a for a in CHOICES[i.signal] if a in i.allowed
                    and (a!='delegate' or i.state=='ready')
                    and (a!='recommend_pass' or i.state in ('review','released')))
    if not actions or actions==('wait',): return 'hold', ()
    return 'consult', actions

def plan(s):
    if len({i.task for i in s.items})!=len(s.items): raise ValueError('duplicate item')
    if len(set(s.order))!=len(s.order): raise ValueError('duplicate priority')
    rank={k:n for n,k in enumerate(s.order)}
    return [(i.task,*route(s,i)) for i in sorted(s.items,key=lambda x:rank.get(x.task,len(rank)))]

def validate(s, current, p):
    """Check one model proposal against its original and newly read trusted facts.
    The caller must still apply all authorization and transactional checks.
    """
    keys={'snapshot','task','rev','version','action','reason','evidence','who','expected','due','stop'}
    if not isinstance(p,dict) or set(p)!=keys: return 'invalid'
    if not all(isinstance(p[k],str) and p[k].strip() for k in keys-{'rev','version','due','evidence'}):
        return 'invalid'
    if any(type(p[k]) is not int for k in ('rev','version','due')): return 'invalid'
    if p['snapshot']!=s.id or p['due']<=current.now: return 'stale'
    if (s.authority,s.order,s.order_version,s.mode,s.night)!=(current.authority,current.order,current.order_version,current.mode,current.night):
        return 'stale'
    if s.urgent or current.urgent: return 'interrupted'
    old=[i for i in s.items if i.task==p['task']]
    new=[i for i in current.items if i.task==p['task']]
    if len(old)!=1 or new!=old or (p['rev'],p['version'])!=(old[0].rev,old[0].version): return 'stale'
    i=old[0]
    if p['action'] not in route(current,i)[1]: return 'forbidden'
    refs=p['evidence']
    if not isinstance(refs,list) or not refs or not all(isinstance(x,str) and x in i.evidence for x in refs):
        return 'unsupported'
    if current.mode=='shadow': return 'shadow_only'
    if p['action']=='ask_owner' and current.night: return 'morning'
    return 'needs_service_check'

def compare(expected, actual):
    """Compare a single target of the form at least N by a deadline."""
    if not actual or actual.get('status')!='measured': return 'unknown'
    for k in ('task','rev','metric','unit','sample','method'):
        if not expected.get(k) or actual.get(k)!=expected[k]: return 'incomparable'
    if not (expected['start']<=actual['observed']<=expected['due']): return 'incomparable'
    if actual['value']>=expected['target']: return 'met'
    return 'missed' if actual['observed']==expected['due'] else 'pending'

def examples():
    i=Item('Z48',1,5,'released','conflict',('verify','recommend_pass','delegate'),('D03:51','D04:5'))
    s=Snapshot('S1',('demo',7,'A',1),('Z48','Z44','Z47'),(i,),100)
    p=dict(snapshot='S1',task='Z48',rev=1,version=5,action='verify',reason='5% / 95%',
           evidence=['D03:51','D04:5'],who='p1',expected='SHA + live test',due=700,stop='version changed')
    def test(name,got,want):
        if got!=want: raise AssertionError((name,got,want))
        print('OK',name)
    test('Z48 conflict',route(s,i),('consult',('verify',)))
    test('Z48 no pass on percentages',validate(s,s,dict(p,action='recommend_pass')),'forbidden')
    test('Z48 confirmed evidence offered',route(s,replace(i,signal='review'))[1],('verify','recommend_pass'))
    test('Z48 failed',route(s,replace(i,signal='failed',allowed=('return',)))[1],('return',))
    test('Z44 conflict',route(s,replace(i,task='Z44',signal='overlap',allowed=('delegate','replan')))[1],('replan',))
    test('Z47 quality',route(s,replace(i,task='Z47',signal='quality_unknown'))[1],('verify',))
    k=replace(i,task='Z32',state='running')
    for sig,want in [('healthy','observe'),('quiet','observe'),('late','consult'),('unknown_effect','reconcile'),
                     ('missing','refresh_source'),('stop','hold_and_reconcile'),('unrecognized','invalid')]:
        test('K5 '+sig,route(s,replace(k,signal=sig))[0],want)
    test('empty priorities',route(replace(s,order=()),replace(k,state='ready',signal='ready'))[0],'owner')
    test('night',route(replace(s,night=True),replace(k,signal='owner_only'))[0],'morning')
    test('urgent',validate(s,replace(s,urgent=True),p),'interrupted')
    test('handover',validate(s,replace(s,authority=('demo',8,'B',1)),p),'stale')
    test('reorder',validate(s,replace(s,order=('Z32','Z48')),p),'stale')
    test('same order new instruction',validate(s,replace(s,order_version=2),p),'stale')
    test('stop while thinking',validate(s,replace(s,items=(replace(i,signal='stop'),)),p),'stale')
    test('task changed',validate(s,replace(s,items=(replace(i,version=6),)),p),'stale')
    test('other task changed',validate(s,replace(s,id='S2',items=(k,i)),p),'shadow_only')
    test('no fact',validate(s,s,dict(p,evidence=['fake'])),'unsupported')
    test('unwanted command',validate(s,s,dict(p,cmd='push')),'invalid')
    test('expired',validate(s,replace(s,now=700),p),'stale')
    test('legacy',route(s,replace(i,state='legacy'))[0],'archive_or_revise')
    test('ordering',[a[0] for a in plan(replace(s,items=(k,i)))],['Z48','Z32'])
    live=replace(s,mode='active')
    test('no direct execution',validate(live,live,p),'needs_service_check')
    f=dict(task='Z47',rev=1,metric='accepted',unit='sheet',sample='s100',method='v17',start=100,due=700,target=80)
    a=dict(f,status='measured',observed=700,value=75)
    for patch,want in [({},'missed'),({'value':85},'met'),({'observed':500},'pending'),
                        ({'sample':'other'},'incomparable'),({'status':'reported'},'unknown')]:
        test('forecast '+want,compare(f,dict(a,**patch)),want)
if __name__=='__main__': examples()
