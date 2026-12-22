-- RemLab Director v1. One project per database. Apply through store.py.
CREATE TABLE schema_versions(version INTEGER PRIMARY KEY,digest TEXT NOT NULL,applied TEXT DEFAULT CURRENT_TIMESTAMP) STRICT;
CREATE TABLE project(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), project_id TEXT NOT NULL UNIQUE,
 instance TEXT NOT NULL, epoch INTEGER NOT NULL CHECK(epoch>0), session TEXT NOT NULL,
 policy INTEGER NOT NULL CHECK(policy>0),
 mode TEXT NOT NULL CHECK(mode IN ('shadow','active','draining','recovery'))
) STRICT;
CREATE TABLE history(
 seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, correlation TEXT NOT NULL,
 kind TEXT NOT NULL, actor TEXT NOT NULL, subject TEXT NOT NULL, details TEXT NOT NULL CHECK(json_valid(details)),
 at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
) STRICT;
CREATE INDEX history_subject ON history(subject,seq);
CREATE TABLE imports(
 digest TEXT PRIMARY KEY, origin TEXT NOT NULL, stats TEXT NOT NULL CHECK(json_valid(stats)),
 at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
CREATE TABLE legacy(
 batch TEXT NOT NULL REFERENCES imports DEFERRABLE INITIALLY DEFERRED, source TEXT NOT NULL,
 line INTEGER NOT NULL, ref TEXT NOT NULL, raw TEXT NOT NULL,
 PRIMARY KEY(batch,source,line)
) STRICT;
CREATE TABLE inbox(
 id TEXT PRIMARY KEY, source TEXT NOT NULL, delivery TEXT NOT NULL, bot TEXT NOT NULL, chat TEXT NOT NULL,
 mid TEXT NOT NULL CHECK(mid NOT IN ('','0')), rev INTEGER NOT NULL CHECK(rev>0),
 kind TEXT NOT NULL, body_ref TEXT NOT NULL, digest TEXT NOT NULL, received TEXT NOT NULL,
 UNIQUE(source,bot,delivery), UNIQUE(source,bot,chat,mid,rev)
) STRICT;
CREATE TABLE attachments(
 id TEXT PRIMARY KEY, msg TEXT NOT NULL REFERENCES inbox, kind TEXT NOT NULL,
 ref TEXT NOT NULL, digest TEXT, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
CREATE TABLE tasks(
 id TEXT PRIMARY KEY, title TEXT NOT NULL CHECK(length(trim(title))>0),
 rev INTEGER NOT NULL CHECK(rev>0), version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 state TEXT NOT NULL DEFAULT 'inbox' CHECK(state IN
 ('legacy','inbox','ready','running','blocked','review','released','accepted','cancelled')),
 FOREIGN KEY(id,rev) REFERENCES revisions(task,rev) DEFERRABLE INITIALLY DEFERRED
) STRICT;
CREATE TABLE revisions(
 task TEXT NOT NULL REFERENCES tasks DEFERRABLE INITIALLY DEFERRED, rev INTEGER NOT NULL CHECK(rev>0),
 spec TEXT NOT NULL, criteria TEXT NOT NULL, origin TEXT NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(task,rev)
) STRICT;
CREATE TABLE routing(
 msg TEXT NOT NULL REFERENCES inbox, item INTEGER NOT NULL CHECK(item>0), task TEXT REFERENCES tasks,
 disposition TEXT NOT NULL CHECK(disposition IN ('task','rule','reply','clarify')),
 basis TEXT NOT NULL CHECK(length(trim(basis))>0), PRIMARY KEY(msg,item),
 CHECK((disposition='task')=(task IS NOT NULL))
) STRICT;
CREATE TABLE aliases(
 task TEXT NOT NULL REFERENCES tasks, namespace TEXT NOT NULL CHECK(namespace IN ('TG','T','P','Z','report')),
 value TEXT NOT NULL, source TEXT NOT NULL, certainty TEXT NOT NULL CHECK(certainty IN ('candidate','verified')),
 PRIMARY KEY(task,namespace,value,source)
) STRICT;
CREATE INDEX alias_lookup ON aliases(namespace,value);
CREATE TABLE dependencies(
 task TEXT NOT NULL REFERENCES tasks, needs TEXT NOT NULL REFERENCES tasks,
 PRIMARY KEY(task,needs), CHECK(task<>needs)
) STRICT;
CREATE TRIGGER no_cycle BEFORE INSERT ON dependencies BEGIN
 SELECT RAISE(ABORT,'dependency cycle') WHERE EXISTS(
 WITH RECURSIVE chain(id) AS (SELECT NEW.needs UNION SELECT needs FROM dependencies JOIN chain ON task=chain.id)
 SELECT 1 FROM chain WHERE id=NEW.task);
END;
CREATE TRIGGER no_edge_update BEFORE UPDATE ON dependencies BEGIN SELECT RAISE(ABORT,'replace edge in transaction'); END;
CREATE TABLE priorities(
 ordering INTEGER NOT NULL CHECK(ordering>0), rank INTEGER NOT NULL CHECK(rank BETWEEN 1 AND 3),
 task TEXT NOT NULL REFERENCES tasks, owner_ref TEXT NOT NULL,
 PRIMARY KEY(ordering,rank), UNIQUE(ordering,task)
) STRICT;
CREATE TABLE decisions(
 id TEXT PRIMARY KEY, task TEXT NOT NULL, rev INTEGER NOT NULL, expected_version INTEGER NOT NULL,
 instance TEXT NOT NULL, epoch INTEGER NOT NULL, session TEXT NOT NULL, policy INTEGER NOT NULL,
 basis TEXT NOT NULL, forecast TEXT NOT NULL, due TEXT NOT NULL, FOREIGN KEY(task,rev) REFERENCES revisions
) STRICT;
CREATE TABLE observations(
 id TEXT PRIMARY KEY, task TEXT NOT NULL, rev INTEGER NOT NULL, decision TEXT REFERENCES decisions,
 metric TEXT NOT NULL, value TEXT, status TEXT NOT NULL CHECK(status IN ('measured','unknown','stale','reported')),
 source TEXT NOT NULL, observed TEXT NOT NULL, CHECK(status!='measured' OR value IS NOT NULL),
 FOREIGN KEY(task,rev) REFERENCES revisions
) STRICT;
CREATE INDEX obs_task ON observations(task,rev,metric,observed);
CREATE TABLE workers(
 id TEXT PRIMARY KEY, node TEXT NOT NULL, session TEXT NOT NULL, last_seen TEXT,
 status TEXT NOT NULL CHECK(status IN ('available','busy','unknown','offline')), UNIQUE(node,session)
) STRICT;
CREATE TABLE assignments(
 id TEXT PRIMARY KEY, task TEXT NOT NULL, rev INTEGER NOT NULL, worker TEXT NOT NULL REFERENCES workers,
 scope TEXT NOT NULL, base_sha TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN
 ('issued','acked','running','review','done','cancelled')), FOREIGN KEY(task,rev) REFERENCES revisions
) STRICT;
CREATE UNIQUE INDEX one_live_scope ON assignments(task,scope) WHERE state NOT IN ('done','cancelled');
CREATE TABLE attempts(
 id TEXT PRIMARY KEY, assignment TEXT NOT NULL REFERENCES assignments, number INTEGER NOT NULL CHECK(number>0),
 state TEXT NOT NULL CHECK(state IN ('started','uncertain','failed','done','cancelled')),
 evidence TEXT, UNIQUE(assignment,number)
) STRICT;
CREATE UNIQUE INDEX one_live_attempt ON attempts(assignment) WHERE state IN ('started','uncertain');
CREATE TABLE reservations(
 assignment TEXT NOT NULL REFERENCES assignments, repo TEXT NOT NULL, path TEXT NOT NULL,
 acquired TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, released TEXT, PRIMARY KEY(assignment,repo,path)
) STRICT;
CREATE UNIQUE INDEX one_editor ON reservations(repo,path) WHERE released IS NULL;
CREATE TABLE grants(
 id TEXT PRIMARY KEY, action TEXT NOT NULL, target TEXT NOT NULL, owner_ref TEXT NOT NULL,
 policy INTEGER NOT NULL, expires_at INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1)),
 max_units INTEGER NOT NULL CHECK(max_units>0)
) STRICT;
-- Each operation is also the durable outbox entry.
CREATE TABLE operations(
 id TEXT PRIMARY KEY, intent TEXT NOT NULL UNIQUE, payload_hash TEXT NOT NULL, payload_ref TEXT NOT NULL,
 decision TEXT NOT NULL REFERENCES decisions, permit TEXT NOT NULL REFERENCES grants,
 action TEXT NOT NULL, target TEXT NOT NULL, units INTEGER NOT NULL CHECK(units>0),
 status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN
 ('queued','inflight','unknown','confirmed','failed','review','cancelled')),
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
CREATE INDEX outbox ON operations(status,created);
CREATE TABLE receipts(
 op TEXT PRIMARY KEY REFERENCES operations, provider TEXT NOT NULL, external_id TEXT NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('confirmed','failed')), evidence TEXT NOT NULL,
 observed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(provider,external_id)
) STRICT;
CREATE TABLE costs(
 provider TEXT NOT NULL, entry TEXT NOT NULL, op TEXT NOT NULL REFERENCES operations,
 micros INTEGER NOT NULL, currency TEXT NOT NULL CHECK(length(currency)=3), source TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(provider,entry)
) STRICT;
CREATE TABLE artifacts(
 id TEXT PRIMARY KEY, task TEXT NOT NULL, rev INTEGER NOT NULL, attempt TEXT REFERENCES attempts,
 digest TEXT NOT NULL, environment TEXT NOT NULL, ref TEXT NOT NULL, FOREIGN KEY(task,rev) REFERENCES revisions,
 UNIQUE(id,task,rev)
) STRICT;
CREATE TABLE verdicts(
 id TEXT PRIMARY KEY, task TEXT NOT NULL, rev INTEGER NOT NULL, artifact TEXT NOT NULL,
 reviewer TEXT NOT NULL, criteria TEXT NOT NULL, evidence TEXT NOT NULL CHECK(length(trim(evidence))>0),
 result TEXT NOT NULL CHECK(result IN ('pass','return')), at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(artifact,task,rev) REFERENCES artifacts(id,task,rev)
) STRICT;
CREATE UNIQUE INDEX accepted_once ON verdicts(task,rev) WHERE result='pass';
CREATE TABLE reports(
 id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, recipient TEXT NOT NULL, text TEXT NOT NULL, digest TEXT NOT NULL,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
CREATE TABLE report_items(
 report TEXT NOT NULL REFERENCES reports, completion TEXT NOT NULL REFERENCES verdicts,
 PRIMARY KEY(report,completion)
) STRICT;
CREATE TABLE deliveries(
 id TEXT PRIMARY KEY, report TEXT NOT NULL UNIQUE REFERENCES reports, state TEXT NOT NULL
 CHECK(state IN ('queued','inflight','unknown','confirmed','failed','withdrawn')), receipt TEXT UNIQUE,
 CHECK((state='confirmed')=(receipt IS NOT NULL))
) STRICT;
CREATE TABLE knowledge(
 id TEXT PRIMARY KEY, source TEXT NOT NULL, artifact_version TEXT NOT NULL, kind TEXT NOT NULL,
 destination TEXT NOT NULL, git_revision TEXT, resolution TEXT NOT NULL CHECK(resolution IN
 ('proposed','merged','duplicate','rejected')), CHECK(resolution NOT IN ('merged','duplicate') OR git_revision IS NOT NULL)
) STRICT;
CREATE TABLE cycles(
 id TEXT PRIMARY KEY, profile TEXT NOT NULL, slot_utc TEXT NOT NULL, state TEXT NOT NULL
 CHECK(state IN ('open','degraded','done')), snapshot TEXT, UNIQUE(profile,slot_utc)
) STRICT;
CREATE TABLE transitions(old TEXT NOT NULL, new TEXT NOT NULL, PRIMARY KEY(old,new)) STRICT;
INSERT INTO transitions VALUES
 ('legacy','ready'),('legacy','inbox'),('inbox','ready'),('ready','running'),
 ('running','blocked'),('blocked','ready'),('running','review'),('review','running'),
 ('review','released'),('review','accepted'),('released','accepted'),('released','running'),
 ('running','ready'),('review','ready'),('released','ready'),('accepted','ready'),('cancelled','ready'),('legacy','cancelled'),('inbox','cancelled'),
 ('ready','cancelled'),('running','cancelled'),('blocked','cancelled'),('review','cancelled'),('released','cancelled');
CREATE TRIGGER task_start BEFORE INSERT ON tasks WHEN NEW.state NOT IN ('legacy','inbox') OR NEW.rev<>1 OR NEW.version<>1
BEGIN SELECT RAISE(ABORT,'initial state'); END;
CREATE TRIGGER task_guard BEFORE UPDATE ON tasks BEGIN
 SELECT RAISE(ABORT,'version') WHERE NEW.id<>OLD.id OR NEW.version<>OLD.version+1 OR NEW.rev NOT IN (OLD.rev,OLD.rev+1);
 SELECT RAISE(ABORT,'revise first') WHERE OLD.state IN ('running','review','released') AND NEW.state='ready' AND OLD.rev=NEW.rev;
 SELECT RAISE(ABORT,'transition') WHERE NEW.state<>OLD.state AND NOT EXISTS(SELECT 1 FROM transitions WHERE old=OLD.state AND new=NEW.state);
 SELECT RAISE(ABORT,'revision') WHERE (OLD.state IN ('accepted','cancelled') AND NEW.rev=OLD.rev)
 OR (NEW.rev<>OLD.rev AND NEW.state NOT IN ('ready','inbox','blocked'));
 SELECT RAISE(ABORT,'dependency') WHERE NEW.state IN ('running','accepted') AND EXISTS(
 SELECT 1 FROM dependencies d JOIN tasks t ON t.id=d.needs WHERE d.task=NEW.id AND t.state<>'accepted');
 SELECT RAISE(ABORT,'missing pass') WHERE NEW.state='accepted' AND NOT EXISTS(
 SELECT 1 FROM verdicts WHERE task=NEW.id AND rev=NEW.rev AND result='pass');
END;
CREATE TRIGGER check_verdict BEFORE INSERT ON verdicts BEGIN
 SELECT RAISE(ABORT,'wrong version or criteria') WHERE NOT EXISTS(
 SELECT 1 FROM tasks t JOIN revisions r ON t.id=r.task AND t.rev=r.rev
 WHERE t.id=NEW.task AND t.rev=NEW.rev AND t.state IN ('review','released') AND r.criteria=NEW.criteria);
END;
CREATE TRIGGER publish_guard BEFORE INSERT ON report_items BEGIN
 SELECT RAISE(ABORT,'frozen or unaccepted') WHERE EXISTS(SELECT 1 FROM deliveries WHERE report=NEW.report)
 OR NOT EXISTS(SELECT 1 FROM verdicts v JOIN tasks t ON v.task=t.id AND v.rev=t.rev
 WHERE v.id=NEW.completion AND v.result='pass' AND t.state='accepted');
END;
CREATE TRIGGER delivery_guard BEFORE UPDATE ON deliveries WHEN NEW.id<>OLD.id OR NEW.report<>OLD.report OR NOT
 ((OLD.state='queued' AND NEW.state IN ('inflight','withdrawn')) OR (OLD.state='inflight' AND NEW.state IN ('unknown','confirmed','failed'))
 OR (OLD.state='unknown' AND NEW.state IN ('confirmed','failed')))
BEGIN SELECT RAISE(ABORT,'delivery transition'); END;
CREATE TRIGGER op_guard BEFORE UPDATE ON operations BEGIN
 SELECT RAISE(ABORT,'operation immutable') WHERE (NEW.id,NEW.intent,NEW.payload_hash,NEW.payload_ref,NEW.decision,NEW.permit,NEW.action,NEW.target,NEW.units,NEW.created)
 <> (OLD.id,OLD.intent,OLD.payload_hash,OLD.payload_ref,OLD.decision,OLD.permit,OLD.action,OLD.target,OLD.units,OLD.created);
 SELECT RAISE(ABORT,'operation transition') WHERE NOT
 ((OLD.status='queued' AND NEW.status IN ('inflight','review','cancelled')) OR
 (OLD.status='review' AND NEW.status='cancelled') OR
 (OLD.status='inflight' AND NEW.status IN ('unknown','confirmed','failed')) OR
 (OLD.status='unknown' AND NEW.status IN ('confirmed','failed')));
 SELECT RAISE(ABORT,'missing receipt') WHERE NEW.status IN ('confirmed','failed') AND NOT EXISTS(
 SELECT 1 FROM receipts WHERE op=NEW.id AND outcome=NEW.status);
END;
CREATE VIEW actionable AS
 SELECT o.id FROM operations o JOIN decisions d ON d.id=o.decision JOIN grants g ON o.permit=g.id
 JOIN tasks t ON d.task=t.id CROSS JOIN project p
 WHERE o.status='queued' AND p.mode='active' AND (p.instance,p.epoch,p.session,p.policy)=(d.instance,d.epoch,d.session,d.policy)
 AND (t.rev,t.version)=(d.rev,d.expected_version) AND t.state NOT IN ('legacy','blocked','cancelled','accepted','inbox')
 AND NOT EXISTS(SELECT 1 FROM dependencies dep JOIN tasks needed ON needed.id=dep.needs
 WHERE dep.task=t.id AND needed.state<>'accepted')
 AND g.revoked=0 AND g.policy=p.policy AND g.expires_at>unixepoch() AND (g.action,g.target)=(o.action,o.target)
 AND g.max_units >= (SELECT coalesce(sum(x.units),0) FROM operations x WHERE x.permit=g.id AND x.status NOT IN ('cancelled','failed'));
CREATE INDEX op_permit ON operations(permit,status);
CREATE TRIGGER op_claim_guard BEFORE UPDATE OF status ON operations WHEN NEW.status='inflight'
 AND NOT EXISTS(SELECT 1 FROM actionable WHERE id=NEW.id)
BEGIN SELECT RAISE(ABORT,'not actionable'); END;
CREATE TRIGGER op_create BEFORE INSERT ON operations WHEN NEW.status<>'queued'
BEGIN SELECT RAISE(ABORT,'operation must start queued'); END;
CREATE TRIGGER op_validate AFTER INSERT ON operations WHEN NOT EXISTS(SELECT 1 FROM actionable WHERE id=NEW.id)
BEGIN SELECT RAISE(ABORT,'admission failed'); END;
CREATE TRIGGER receipt_guard BEFORE INSERT ON receipts WHEN NOT EXISTS(
 SELECT 1 FROM operations WHERE id=NEW.op AND status IN ('inflight','unknown'))
BEGIN SELECT RAISE(ABORT,'unexpected receipt'); END;
CREATE TRIGGER receipt_confirm AFTER INSERT ON receipts BEGIN UPDATE operations SET status=NEW.outcome WHERE id=NEW.op; END;
CREATE TRIGGER delivery_create BEFORE INSERT ON deliveries WHEN NEW.state<>'queued'
BEGIN SELECT RAISE(ABORT,'delivery must start queued'); END;
CREATE TRIGGER delivery_claim BEFORE UPDATE ON deliveries WHEN NEW.state='inflight'
 AND NOT EXISTS(SELECT 1 FROM project WHERE mode='active')
BEGIN SELECT RAISE(ABORT,'delivery paused'); END;
CREATE TRIGGER authority_guard BEFORE UPDATE ON project BEGIN
 SELECT RAISE(ABORT,'missing session') WHERE NEW.mode='active' AND (NEW.session='unassigned' OR trim(NEW.session)='' OR trim(NEW.instance)='');
 SELECT RAISE(ABORT,'mode') WHERE OLD.mode<>NEW.mode AND NOT
 ((OLD.mode='shadow' AND NEW.mode='active') OR (OLD.mode='active' AND NEW.mode='draining') OR
 (OLD.mode IN ('draining','recovery') AND NEW.mode='active') OR NEW.mode='recovery');
 SELECT RAISE(ABORT,'project mismatch') WHERE NEW.project_id<>OLD.project_id OR NEW.policy<OLD.policy;
 SELECT RAISE(ABORT,'handover') WHERE NOT (OLD.mode='shadow' AND NEW.mode='active' AND NEW.session<>'unassigned' AND NEW.epoch=OLD.epoch+1) AND NEW.instance=OLD.instance AND (NEW.session<>OLD.session OR NEW.epoch<>OLD.epoch)
 AND NOT(OLD.mode='draining' AND NEW.mode='active' AND NEW.epoch=OLD.epoch+1 AND NEW.session<>OLD.session);
 SELECT RAISE(ABORT,'same generation') WHERE OLD.mode='draining' AND NEW.mode='active' AND NEW.epoch<=OLD.epoch;
 SELECT RAISE(ABORT,'unfinished external action') WHERE NEW.mode='active' AND OLD.mode<>'active' AND
 (EXISTS(SELECT 1 FROM operations WHERE status IN ('inflight','unknown')) OR EXISTS(SELECT 1 FROM deliveries WHERE state IN ('inflight','unknown')));
 SELECT RAISE(ABORT,'restore only') WHERE NEW.instance<>OLD.instance AND NOT(OLD.mode='recovery' AND NEW.mode='active' AND NEW.session<>OLD.session);
 SELECT RAISE(ABORT,'new instance required') WHERE OLD.mode='recovery' AND NEW.mode='active' AND NEW.instance=OLD.instance;
END;
CREATE TRIGGER grant_revoke BEFORE UPDATE ON grants WHEN NEW.revoked<>1 OR OLD.revoked<>0 OR
 (NEW.id,NEW.action,NEW.target,NEW.owner_ref,NEW.policy,NEW.expires_at,NEW.max_units)<>
 (OLD.id,OLD.action,OLD.target,OLD.owner_ref,OLD.policy,OLD.expires_at,OLD.max_units)
BEGIN SELECT RAISE(ABORT,'issue new grant'); END;
CREATE TRIGGER path_guard BEFORE INSERT ON reservations WHEN NEW.path='' OR NEW.path LIKE '%/' OR NEW.path LIKE '/%' OR
 instr('/'||NEW.path||'/','/../') OR instr('/'||NEW.path||'/','/./') OR instr(NEW.path,'//') OR instr(NEW.path,char(92))
BEGIN SELECT RAISE(ABORT,'noncanonical path'); END;
CREATE TRIGGER release_guard BEFORE UPDATE ON reservations WHEN OLD.released IS NOT NULL OR NEW.released IS NULL OR
 (NEW.assignment,NEW.repo,NEW.path,NEW.acquired)<>(OLD.assignment,OLD.repo,OLD.path,OLD.acquired)
BEGIN SELECT RAISE(ABORT,'reservation'); END;
CREATE TRIGGER knowledge_guard BEFORE UPDATE ON knowledge WHEN OLD.resolution<>'proposed' OR NEW.resolution='proposed'
 OR (NEW.id,NEW.source,NEW.artifact_version,NEW.kind,NEW.destination)<>(OLD.id,OLD.source,OLD.artifact_version,OLD.kind,OLD.destination)
BEGIN SELECT RAISE(ABORT,'new proposal required'); END;
CREATE TRIGGER pause_queued AFTER UPDATE ON project WHEN NEW.mode IN ('draining','recovery') OR NEW.policy<>OLD.policy BEGIN
 UPDATE operations SET status='review' WHERE status='queued';
 UPDATE deliveries SET state='withdrawn' WHERE state='queued';
END;
CREATE TRIGGER protect_project_DELETE BEFORE DELETE ON project BEGIN SELECT RAISE(ABORT,'protected project'); END;
CREATE TRIGGER protect_history_DELETE BEFORE DELETE ON history BEGIN SELECT RAISE(ABORT,'protected history'); END;
CREATE TRIGGER protect_history_UPDATE BEFORE UPDATE ON history BEGIN SELECT RAISE(ABORT,'protected history'); END;
CREATE TRIGGER protect_imports_DELETE BEFORE DELETE ON imports BEGIN SELECT RAISE(ABORT,'protected imports'); END;
CREATE TRIGGER protect_imports_UPDATE BEFORE UPDATE ON imports BEGIN SELECT RAISE(ABORT,'protected imports'); END;
CREATE TRIGGER protect_legacy_DELETE BEFORE DELETE ON legacy BEGIN SELECT RAISE(ABORT,'protected legacy'); END;
CREATE TRIGGER protect_legacy_UPDATE BEFORE UPDATE ON legacy BEGIN SELECT RAISE(ABORT,'protected legacy'); END;
CREATE TRIGGER protect_inbox_DELETE BEFORE DELETE ON inbox BEGIN SELECT RAISE(ABORT,'protected inbox'); END;
CREATE TRIGGER protect_inbox_UPDATE BEFORE UPDATE ON inbox BEGIN SELECT RAISE(ABORT,'protected inbox'); END;
CREATE TRIGGER protect_attachments_DELETE BEFORE DELETE ON attachments BEGIN SELECT RAISE(ABORT,'protected attachments'); END;
CREATE TRIGGER protect_attachments_UPDATE BEFORE UPDATE ON attachments BEGIN SELECT RAISE(ABORT,'protected attachments'); END;
CREATE TRIGGER protect_tasks_DELETE BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT,'protected tasks'); END;
CREATE TRIGGER protect_revisions_DELETE BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT,'protected revisions'); END;
CREATE TRIGGER protect_revisions_UPDATE BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT,'protected revisions'); END;
CREATE TRIGGER protect_routing_DELETE BEFORE DELETE ON routing BEGIN SELECT RAISE(ABORT,'protected routing'); END;
CREATE TRIGGER protect_routing_UPDATE BEFORE UPDATE ON routing BEGIN SELECT RAISE(ABORT,'protected routing'); END;
CREATE TRIGGER protect_aliases_DELETE BEFORE DELETE ON aliases BEGIN SELECT RAISE(ABORT,'protected aliases'); END;
CREATE TRIGGER protect_aliases_UPDATE BEFORE UPDATE ON aliases BEGIN SELECT RAISE(ABORT,'protected aliases'); END;
CREATE TRIGGER protect_priorities_DELETE BEFORE DELETE ON priorities BEGIN SELECT RAISE(ABORT,'protected priorities'); END;
CREATE TRIGGER protect_priorities_UPDATE BEFORE UPDATE ON priorities BEGIN SELECT RAISE(ABORT,'protected priorities'); END;
CREATE TRIGGER protect_decisions_DELETE BEFORE DELETE ON decisions BEGIN SELECT RAISE(ABORT,'protected decisions'); END;
CREATE TRIGGER protect_decisions_UPDATE BEFORE UPDATE ON decisions BEGIN SELECT RAISE(ABORT,'protected decisions'); END;
CREATE TRIGGER protect_observations_DELETE BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'protected observations'); END;
CREATE TRIGGER protect_observations_UPDATE BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'protected observations'); END;
CREATE TRIGGER protect_workers_DELETE BEFORE DELETE ON workers BEGIN SELECT RAISE(ABORT,'protected workers'); END;
CREATE TRIGGER protect_assignments_DELETE BEFORE DELETE ON assignments BEGIN SELECT RAISE(ABORT,'protected assignments'); END;
CREATE TRIGGER protect_attempts_DELETE BEFORE DELETE ON attempts BEGIN SELECT RAISE(ABORT,'protected attempts'); END;
CREATE TRIGGER protect_reservations_DELETE BEFORE DELETE ON reservations BEGIN SELECT RAISE(ABORT,'protected reservations'); END;
CREATE TRIGGER protect_grants_DELETE BEFORE DELETE ON grants BEGIN SELECT RAISE(ABORT,'protected grants'); END;
CREATE TRIGGER protect_operations_DELETE BEFORE DELETE ON operations BEGIN SELECT RAISE(ABORT,'protected operations'); END;
CREATE TRIGGER protect_receipts_DELETE BEFORE DELETE ON receipts BEGIN SELECT RAISE(ABORT,'protected receipts'); END;
CREATE TRIGGER protect_receipts_UPDATE BEFORE UPDATE ON receipts BEGIN SELECT RAISE(ABORT,'protected receipts'); END;
CREATE TRIGGER protect_costs_DELETE BEFORE DELETE ON costs BEGIN SELECT RAISE(ABORT,'protected costs'); END;
CREATE TRIGGER protect_costs_UPDATE BEFORE UPDATE ON costs BEGIN SELECT RAISE(ABORT,'protected costs'); END;
CREATE TRIGGER protect_artifacts_DELETE BEFORE DELETE ON artifacts BEGIN SELECT RAISE(ABORT,'protected artifacts'); END;
CREATE TRIGGER protect_artifacts_UPDATE BEFORE UPDATE ON artifacts BEGIN SELECT RAISE(ABORT,'protected artifacts'); END;
CREATE TRIGGER protect_verdicts_DELETE BEFORE DELETE ON verdicts BEGIN SELECT RAISE(ABORT,'protected verdicts'); END;
CREATE TRIGGER protect_verdicts_UPDATE BEFORE UPDATE ON verdicts BEGIN SELECT RAISE(ABORT,'protected verdicts'); END;
CREATE TRIGGER protect_reports_DELETE BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT,'protected reports'); END;
CREATE TRIGGER protect_reports_UPDATE BEFORE UPDATE ON reports BEGIN SELECT RAISE(ABORT,'protected reports'); END;
CREATE TRIGGER protect_report_items_DELETE BEFORE DELETE ON report_items BEGIN SELECT RAISE(ABORT,'protected report_items'); END;
CREATE TRIGGER protect_report_items_UPDATE BEFORE UPDATE ON report_items BEGIN SELECT RAISE(ABORT,'protected report_items'); END;
CREATE TRIGGER protect_deliveries_DELETE BEFORE DELETE ON deliveries BEGIN SELECT RAISE(ABORT,'protected deliveries'); END;
CREATE TRIGGER protect_knowledge_DELETE BEFORE DELETE ON knowledge BEGIN SELECT RAISE(ABORT,'protected knowledge'); END;
CREATE TRIGGER protect_cycles_DELETE BEFORE DELETE ON cycles BEGIN SELECT RAISE(ABORT,'protected cycles'); END;
CREATE TRIGGER protect_transitions_DELETE BEFORE DELETE ON transitions BEGIN SELECT RAISE(ABORT,'protected transitions'); END;
CREATE TRIGGER protect_transitions_UPDATE BEFORE UPDATE ON transitions BEGIN SELECT RAISE(ABORT,'protected transitions'); END;
CREATE TABLE inbound_keys(
 source TEXT NOT NULL, bot TEXT NOT NULL, delivery TEXT NOT NULL, msg TEXT NOT NULL REFERENCES inbox,
 PRIMARY KEY(source,bot,delivery)
) STRICT;
CREATE TRIGGER key_insert AFTER INSERT ON inbox BEGIN
 INSERT INTO inbound_keys VALUES(NEW.source,NEW.bot,NEW.delivery,NEW.id);
END;
CREATE TRIGGER key_update BEFORE UPDATE ON inbound_keys BEGIN SELECT RAISE(ABORT,'immutable key'); END;
CREATE TRIGGER key_delete BEFORE DELETE ON inbound_keys BEGIN SELECT RAISE(ABORT,'immutable key'); END;
CREATE TRIGGER checked_attempt BEFORE INSERT ON artifacts WHEN NEW.attempt IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM attempts a JOIN assignments w ON w.id=a.assignment
 WHERE a.id=NEW.attempt AND (w.task,w.rev)=(NEW.task,NEW.rev))
BEGIN SELECT RAISE(ABORT,'artifact attempt mismatch'); END;
CREATE TRIGGER checked_obs BEFORE INSERT ON observations WHEN NEW.decision IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM decisions WHERE id=NEW.decision AND (task,rev)=(NEW.task,NEW.rev))
BEGIN SELECT RAISE(ABORT,'forecast mismatch'); END;
CREATE TRIGGER seal_transitions BEFORE INSERT ON transitions BEGIN SELECT RAISE(ABORT,'use migration'); END;
CREATE TRIGGER assignment_guard BEFORE UPDATE ON assignments WHEN
 (OLD.id,OLD.task,OLD.rev,OLD.worker,OLD.scope,OLD.base_sha)<>(NEW.id,NEW.task,NEW.rev,NEW.worker,NEW.scope,NEW.base_sha)
 OR NOT ((OLD.state='issued' AND NEW.state='acked') OR (OLD.state='acked' AND NEW.state='running')
 OR (OLD.state='running' AND NEW.state='review') OR (OLD.state='review' AND NEW.state IN ('running','done'))
 OR (OLD.state NOT IN ('done','cancelled') AND NEW.state='cancelled'))
BEGIN SELECT RAISE(ABORT,'assignment transition'); END;
CREATE TRIGGER assign_create BEFORE INSERT ON assignments WHEN NEW.state<>'issued' OR NOT EXISTS(
 SELECT 1 FROM tasks WHERE id=NEW.task AND rev=NEW.rev AND state IN ('ready','running'))
BEGIN SELECT RAISE(ABORT,'assignment scope'); END;
CREATE TRIGGER attempt_guard BEFORE UPDATE ON attempts WHEN
 (OLD.id,OLD.assignment,OLD.number)<>(NEW.id,NEW.assignment,NEW.number) OR
 OLD.state NOT IN ('started','uncertain') OR NEW.state='started'
BEGIN SELECT RAISE(ABORT,'attempt transition'); END;
CREATE TRIGGER attempt_start BEFORE INSERT ON attempts WHEN NEW.state<>'started' OR NOT EXISTS(
 SELECT 1 FROM assignments a JOIN tasks t ON t.id=a.task AND t.rev=a.rev WHERE a.id=NEW.assignment AND a.state='running' AND t.state='running')
BEGIN SELECT RAISE(ABORT,'attempt start'); END;
CREATE TRIGGER evidence_lock BEFORE UPDATE ON tasks WHEN NEW.rev=OLD.rev AND NEW.title<>OLD.title
BEGIN SELECT RAISE(ABORT,'new revision required'); END;
CREATE TRIGGER history_cost BEFORE INSERT ON costs WHEN NOT EXISTS(
 SELECT 1 FROM receipts WHERE op=NEW.op AND provider=NEW.provider AND outcome='confirmed')
BEGIN SELECT RAISE(ABORT,'unmatched billing'); END;
CREATE TRIGGER exclusive_next BEFORE UPDATE ON tasks WHEN NEW.state='ready' AND NEW.rev<>OLD.rev AND EXISTS(
 SELECT 1 FROM assignments a WHERE a.task=OLD.id AND a.state NOT IN ('done','cancelled'))
BEGIN SELECT RAISE(ABORT,'close previous assignment first'); END;
-- AD2-ZASHCHITA-NACHALO
-- AD2 (Z109, доработки 10–11): защита платных целей (salad, clore, vercel) — в самой схеме, чтобы действовала в любой базе и для любого кода, не только при загрузке proverka.py.
-- Старые базы получают тот же блок дозаливкой (proverka.dozalit_bazu: DROP TRIGGER IF EXISTS + CREATE каждого триггера и новый дайджест схемы — одной транзакцией BEGIN IMMEDIATE).
-- ad2_gate — «калитка»: пока в ней есть строка, в history можно писать ad2.plat*; открывает её только приватная функция proverka._pisat (внутри явной транзакции) на время одной записи.
-- Взятие в работу: нужна НЕИСПОЛЬЗОВАННАЯ (позже неё нет claimed) последняя запись ad2.plat.vzyatie этой операции с тем же rev, что в решении операции, не старше 5 секунд.
CREATE TABLE IF NOT EXISTS ad2_gate(k INTEGER PRIMARY KEY CHECK(k=1)) STRICT;
CREATE TRIGGER ad2_platnaya_sozdanie BEFORE INSERT ON operations WHEN NEW.target IN ('salad','clore','vercel') AND NEW.action<>'order'
BEGIN SELECT RAISE(ABORT,'ad2: на платную цель операция создаётся только как order (через resources.order)'); END;
CREATE TRIGGER ad2_platnaya_vzyatie BEFORE UPDATE OF status ON operations WHEN NEW.status='inflight' AND NEW.target IN ('salad','clore','vercel')
 AND NOT EXISTS(SELECT 1 FROM history h WHERE h.kind='ad2.plat.vzyatie' AND h.subject=NEW.id
  AND h.seq=(SELECT max(seq) FROM history WHERE kind='ad2.plat.vzyatie' AND subject=NEW.id)
  AND h.seq>coalesce((SELECT max(seq) FROM history WHERE kind='claimed' AND subject=NEW.id),0)
  AND json_extract(h.details,'$.rev')=(SELECT rev FROM decisions WHERE id=NEW.decision)
  AND julianday(h.at)>=julianday('now')-5.0/86400.0)
BEGIN SELECT RAISE(ABORT,'ad2: платная операция без свежей неиспользованной записи ad2.plat.vzyatie в работу не берётся (проверка «можно ли» при взятии не пройдена или записи больше 5 секунд)'); END;
CREATE TRIGGER ad2_history_plat BEFORE INSERT ON history WHEN lower(substr(NEW.kind,1,8))='ad2.plat' AND NOT EXISTS(SELECT 1 FROM ad2_gate)
BEGIN SELECT RAISE(ABORT,'ad2: записи ad2.plat* пишет только проверка «можно ли» (proverka.py)'); END;
-- AD2-ZASHCHITA-KONEC
