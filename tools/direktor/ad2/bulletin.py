"""Offline report formatter. Caller supplies trusted snapshot in a store.tx."""
import json, re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import store as s

P=json.loads(Path(__file__).with_name('profile.json').read_text(encoding='utf8'))
s.check(P['mode']=='shadow' and P['version']==1 and P['format']=='markdownv2')
ZONE=ZoneInfo(P['zone'])
def allowed(now):
    s.check(now.utcoffset() is not None)
    return P['resume']<=now.astimezone(ZONE).strftime('%H:%M')<P['quiet_from']

def clean(v):
    s.check(isinstance(v,str) and v.strip() and v.splitlines()==[v] and
            not any(ord(ch)<32 for ch in v),'invalid line')
    return re.sub(r'([_\*\[\]()~`>#+\-=|{}.!\\])',r'\\\1',v.strip())

def metric(m,now):
    if not m: return 'нет замера'
    value,ts=m
    dt=datetime.fromisoformat(ts)
    s.check(dt.utcoffset() is not None and type(value) is int and 0<=value<=100)
    age=now.timestamp()-dt.timestamp()
    s.check(age>=0,'future measurement')
    if age>P['max_age_hours']*3600: return 'нужен замер'
    return str(value)+' % · '+dt.astimezone(ZONE).strftime('%d/%m %H:%M')

def render(x,now):
    s.check(now.utcoffset() is not None and x['version']==P['version'])
    local=now.astimezone(ZONE)
    day='пн вт ср чт пт сб вс'.split()[local.weekday()]
    lines=[f"*Обход {day} {local:%H:%M} · план {metric(x['plan'],now)}*",
           '📈 '+clean(x['change'])]
    s.check([r['id'] for r in x['tasks']]==x['priority'] and
            len(set(x['priority']))==len(x['priority']),'priority mismatch')
    for r in x['tasks']:
        lines.append('⭐ '+clean(r['goal'])+' · '+metric(r['progress'],now)+' · '+clean(r['state']))
    lines+=['⚡ '+clean(x['blocker'])]
    lines+=['✔ Сделал — '+clean(x['done'])] if x['done'] else ['✔ Новых завершений нет']
    lines+=['➡ '+clean(x['next'])]
    if x.get('night'): lines.append('🌙 '+clean(x['night']))
    nums=set()
    for n,q in x['questions']:
        s.check(type(n) is int and n>0 and n not in nums)
        nums.add(n)
        lines.append('❓ '+str(n)+'\\. '+clean(q))
    text='\n'.join(lines)
    s.check(len(text.encode('utf-16-le'))//2<=P['wire_limit_utf16'],'shorten before release')
    return text

def freezer(x,now):
    def freeze(c,t,rid,target):
        s.auth(c,t)
        s.check(allowed(now) and target=='demo-bot/demo-owner')
        seq=c.execute('SELECT coalesce(max(seq),0) FROM history').fetchone()[0]
        s.check(seq==x['seq'],'stale facts')
        for r in x['tasks']:
            row=c.execute('SELECT rev,version FROM tasks WHERE id=?',(r['id'],)).fetchone()
            s.check(row==(r['rev'],r['task_version']),'stale task')
        ids=x['completed']
        s.check(len(set(ids))==len(ids) and (not ids or x['done']))
        for key in ids:
            s.check(not c.execute("""SELECT 1 FROM report_items i JOIN reports r ON r.id=i.report
              JOIN deliveries d ON d.report=r.id WHERE i.completion=? AND r.recipient=?
              AND d.state='confirmed'""",(key,target)).fetchone(),'already published')
        text=render(x,now)
        meta=dict(profile=s.sha(s.encode(P)),input=s.sha(s.encode(x)),at=now.isoformat(),
                  format=P['format'],long=len(text.splitlines())>P['target_lines'])
        c.execute('INSERT INTO reports(id,snapshot,recipient,text,digest) VALUES(?,?,?,?,?)',
                  (rid,s.encode([t,seq,meta]),target,text,s.sha(text)))
        c.executemany('INSERT INTO report_items VALUES(?,?)',[(rid,i) for i in ids])
        c.execute("INSERT INTO deliveries(id,report,state) VALUES(?,?,'queued')",(s.uid(),rid))
        s.audit(c,'frozen',rid)
    return freeze

def claim(c,t,rid,now,dispatcher):
    s.auth(c,t)
    row=c.execute('SELECT text,digest,snapshot,recipient FROM reports WHERE id=?',(rid,)).fetchone()
    s.check(row and row[3]=='demo-bot/demo-owner' and s.sha(row[0])==row[1])
    meta=json.loads(row[2])[2]
    s.check(meta['profile']==s.sha(s.encode(P)),'profile changed')
    if not allowed(now):
        s.check(c.execute("UPDATE deliveries SET state='withdrawn' WHERE report=? AND state='queued'",(rid,)).rowcount==1)
        s.audit(c,'quiet.withdraw',rid)
        return None
    if dispatcher.claim_report(c,t,rid,now):
        return dict(format=meta['format'],text=row[0])
