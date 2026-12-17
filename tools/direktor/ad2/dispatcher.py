"""Stage 10 offline reference. Supply stage 03 db/ on the import path."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json
import store as s

UTC = timezone.utc
LONDON = ZoneInfo("Europe/London")
PROFILE = "remlab-p070"
TARGET = "demo-bot/demo-owner"
SOURCES = {"inbox", "plan", "workers", "operations"}
TRIGGERS = {"timer", "watchdog", "night", "resume"}

def stamp(dt):
    s.check(dt.tzinfo is not None and dt.utcoffset() is not None, "timezone required")
    return dt.astimezone(UTC).isoformat(timespec="seconds")

def slots(start, end):
    """Scheduled UTC instants in (start, end], including DST folds."""
    stamp(start)
    stamp(end)
    p = start.astimezone(UTC).replace(second=0, microsecond=0)
    stop = end.astimezone(UTC)
    while p + timedelta(minutes=1) <= stop:
        p += timedelta(minutes=1)
        local = p.astimezone(LONDON)
        day = 7 <= local.hour < 21
        if local.minute % 15 == (2 if day else 4):
            yield p

def latest(now):
    stamp(now)
    now = now.astimezone(UTC)
    return list(slots(now-timedelta(minutes=20), now))[-1]

def publication(now):
    local = now.astimezone(LONDON)
    if (local.hour,local.minute) < (7,4) or local.hour >= 21:
        return None
    slot = latest(now)
    return stamp(slot)

def observe(c,t,now,trigger,facts):
    """Atomic result for an already collected input. No I/O while collecting here."""
    s.auth(c,t)
    s.check(trigger in TRIGGERS and set(facts)==SOURCES, "incomplete input")
    s.check(all(isinstance(v,str) and v.strip() for v in facts.values()), "missing reason")
    slot = stamp(latest(now))
    key = PROFILE + "/" + slot
    state = "degraded" if any(v.startswith("missing:") for v in facts.values()) else "done"
    payload = s.encode(dict(observed=stamp(now), authority=t, sources=facts))
    count = c.execute("""INSERT INTO cycles VALUES(?,?,?,?,?)
        ON CONFLICT(profile,slot_utc) DO NOTHING""",(key,PROFILE,slot,state,payload)).rowcount
    s.audit(c,"cycle.result" if count else "cycle.duplicate",key,trigger=trigger)
    return bool(count)

def release(c,t,now,*,freeze=s.freeze):
    """Invoked independently of observe, including 07:04 and after restarts."""
    s.auth(c,t)
    stamp(now)
    slot = publication(now)
    if not slot:
        return None
    cycle = c.execute("SELECT id,state,snapshot FROM cycles WHERE profile=? AND slot_utc=?",
                      (PROFILE,slot)).fetchone()
    if not cycle or cycle[1]=='open' or tuple(json.loads(cycle[2])['authority'])!=t:
        return None
    base = cycle[0] + "/"
    rows = c.execute("""SELECT r.id,d.state FROM reports r JOIN deliveries d ON d.report=r.id
        WHERE r.recipient=? AND substr(r.id,1,?)=?""",(TARGET,len(base),base)).fetchall()
    if any(state!='withdrawn' for _,state in rows):
        return None
    if c.execute("""SELECT 1 FROM reports r JOIN deliveries d ON d.report=r.id
        WHERE r.recipient=? AND d.state IN ('queued','inflight','unknown')""",(TARGET,)).fetchone():
        return None
    rid = base + s.sha(s.encode(t))
    freeze(c,t,rid,TARGET)
    s.audit(c,'cycle.release',rid,cycle=cycle[0],at=stamp(now))
    return rid

def claim_report(c,t,rid,now):
    s.auth(c,t)
    stamp(now)
    slot = publication(now)
    if not slot or rid != PROFILE+'/'+slot+'/'+s.sha(s.encode(t)):
        s.check(c.execute("""UPDATE deliveries SET state='withdrawn' WHERE report=?
            AND state='queued' AND report IN (SELECT id FROM reports WHERE recipient=?)""",
            (rid,TARGET)).rowcount==1)
        s.audit(c,'cycle.expired',rid)
        return False
    s.send_claim(c,t,rid)
    return True

def lost(c,rid):
    s.check(c.execute("UPDATE deliveries SET state='unknown' WHERE report=? AND state='inflight'",
                      (rid,)).rowcount==1)
    s.audit(c,'delivery.unknown',rid)

def receipt(c,rid,recipient,external_id):
    s.check(recipient==TARGET and external_id.strip() and
            c.execute("SELECT recipient FROM reports WHERE id=?",(rid,)).fetchone()==(recipient,))
    s.ack(c,rid,s.encode([recipient,external_id]))

def plan(c):
    return c.execute("""SELECT r.id,r.text FROM reports r JOIN deliveries d ON r.id=d.report
        JOIN history h ON h.subject=r.id AND h.kind='delivered'
        WHERE d.state='confirmed' AND r.recipient=? ORDER BY h.seq DESC LIMIT 1""",(TARGET,)).fetchone()

def watch(*,service,session,signal_file,cycle_state,minutes_silent,limit=False):
    if not service:
        return "external-alert"
    if minutes_silent>=30 or limit:
        return "check-candidate"
    if not session or not signal_file or cycle_state not in {"done","degraded"}:
        return "diagnose"
    return "check-sources" if cycle_state=="degraded" else "ok"

def transfer(c,t,new,*,eligible,isolated,reason):
    s.check(eligible and isolated and reason in {"owner","limit","silence30"},'no verified handover')
    s.handover(c,t,new)
    s.audit(c,'transfer.basis',new,reason=reason)
    return s.token(c)
