import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";

// «Поправить рамкой» (Z44 К10): транспорт воркера для строк очереди `kind='oblast'` на НАСТОЯЩЕЙ Postgres — claim (только `oblast`, прежние виды целы,
// параллельные правки разных заданий — каждая своя), аренда и `heartbeat`, данные правки (`…/oblast`), приём журнала К3 на том сайта, публикация версии
// (план версии пишет сервер), сбои (`pozzhe`/`otkaz_vne`/`zhurnal`/`model`) и «правку не тратят», `stale`, повторы, «Принять/Вернуть» после публикации.
// Гоняется только при TEST_DATABASE_URL; свою БД создаёт сам (claim берёт ЛЮБУЮ строку `oblast` — общая БД с другими файлами ему не годится).

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-dorabotka-worker-${process.pid}`);
const KEY = "K".repeat(22);
const TOKEN = "w".repeat(40);
const sha = (s: string | Buffer) => createHash("sha256").update(s).digest("hex");
const rid = (n: number) => `req-${String(n).padStart(8, "0")}`;
const FRAME = { n: 1, uroven: null, oblast_m: { x1: 1, y1: 1, x2: 3, y2: 3 } };
const auth = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = Record<string, any>;
const PLAN1 = { rooms: [{ id: "r1" }], tag: "plan-1" };

let pg: ReturnType<typeof postgresT>;
let admin: ReturnType<typeof postgresT>;
let dbName = "";
let tok: typeof import("@/lib/token");
let bundles: typeof import("@/lib/trial/bundle");
let planLib: typeof import("@/lib/trial/repo-plan");
let ask: typeof import("@/app/api/trial/[id]/dorabotka/route");
let repo: typeof import("@/lib/trial/repo-dorabotka");
let W: typeof import("@/lib/trial/repo-dorabotka-worker");
let routes: {
  claim: typeof import("@/app/api/trial/worker/claim/route");
  oblast: typeof import("@/app/api/trial/worker/rebuild/[id]/oblast/route");
  zhurnal: typeof import("@/app/api/trial/worker/rebuild/[id]/zhurnal/route");
  publish: typeof import("@/app/api/trial/worker/rebuild/publish/route");
  fail: typeof import("@/app/api/trial/worker/rebuild/fail/route");
  beat: typeof import("@/app/api/trial/worker/rebuild/heartbeat/route");
  input: typeof import("@/app/api/trial/worker/rebuild/[id]/input/route");
  base: typeof import("@/app/api/trial/worker/rebuild/[id]/base/route");
};

const bundleText = (id: string, rev: number) => JSON.stringify(bundleOf(id, { rev }));
async function job(): Promise<string> {
  const id = tok.randomToken();
  const { editKeyHash } = await import("@/lib/trial/edit-key");
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash, result)
    values (${id}, 'done', 'done', 'image/png', 100, ${editKeyHash(KEY)}, 1, 1, ${sha(bundleText(id, 1))}, '{}'::jsonb)`;
  await bundles.writeBundle(DIR, id, 1, bundleText(id, 1));
  await planLib.savePlan(id, JSON.stringify(PLAN1), DIR);
  return id;
}
const send = async (id: string, b: Record<string, unknown>) => {
  const r = await ask.POST(new Request(`http://app/api/trial/${id}/dorabotka`, { method: "POST", body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Json };
};
const askEdit = (id: string, n = 1, over: Record<string, unknown> = {}) => send(id, { k: KEY, baza: 1, oblasti: [FRAME], request_id: rid(n), ...over });
const delo = (id: string, d: string, n = 1) => send(id, { k: KEY, delo: d, request_id: rid(n) });
const post = async (handler: (r: Request, c: { params: Promise<{ id: string }> }) => Promise<Response>, url: string, body: unknown, headers: Record<string, string> = auth) => {
  const r = await handler(new Request(`http://app/${url}`, { method: "POST", headers, body: JSON.stringify(body) }), { params: Promise.resolve({ id: url.split("/")[1] ?? "" }) });
  return { status: r.status, body: (await r.json()) as Json };
};
type Lease = { id: string; attempt: number; leaseToken: string };
type Taken = { lease: Lease; jobId: string; oblast: { nomer: number; oblasti: unknown; bazaVersion: number } };
async function claim(oblast = true, workerId = "w-k10"): Promise<Taken | null> {
  const { status, body } = await post(routes.claim.POST, "claim", { workerId, rebuilds: true, ...(oblast ? { oblast: true } : {}) });
  expect(status).toBe(200);
  const r = body.rebuild;
  return r ? { lease: { id: r.id, attempt: r.attempt, leaseToken: r.leaseToken }, jobId: r.jobId, oblast: r.oblast } : null;
}
const leaseHeaders = (l: Lease): Record<string, string> => ({ authorization: `Bearer ${TOKEN}`, "x-trial-attempt": String(l.attempt), "x-trial-lease": l.leaseToken });
const getOblast = async (l: Lease, h = leaseHeaders(l)) => {
  const r = await routes.oblast.GET(new Request("http://app/x", { headers: h }), { params: Promise.resolve({ id: l.id }) });
  return { status: r.status, body: (await r.json()) as Json };
};

/** Журнал К3 как его собирает `dorabotka_zhurnal.py`: 9 файлов + опись. */
function zhurnal(nomer: number, tag = "a", over: Record<string, string | Buffer> = {}): Record<string, string> {
  const f: Record<string, Buffer> = {
    "01-foto-lista.png": Buffer.from(`png-${tag}`), "02-vektor-do.json": Buffer.from(JSON.stringify({ tag: "do", nomer })),
    "03-ramki.json": Buffer.from(JSON.stringify([FRAME])), "04-kommentarij.txt": Buffer.from("пусто"), "05-prompt.txt": Buffer.from(`prompt-${tag}`),
    "06-otvet-modeli.txt": Buffer.from(`otvet-${tag}`), "07-vektor-posle.json": Buffer.from(JSON.stringify({ tag: "posle", nomer })),
    "07-otchet-sliyaniya.json": Buffer.from("{}"), "08-meta.json": Buffer.from(JSON.stringify({ tag })),
  };
  for (const [k, v] of Object.entries(over)) f[k] = Buffer.from(v);
  const sostav = Buffer.from(JSON.stringify({ nomer, kommentarij_pust: true, fajly: Object.fromEntries(Object.entries(f).map(([n, b]) => [n, { bajt: b.length, sha256: sha(b) }])) }));
  return Object.fromEntries([...Object.entries(f), ["SOSTAV.json", sostav]].map(([n, b]) => [n, (b as Buffer).toString("base64")]));
}
const putZhurnal = (t: Taken, files = zhurnal(t.oblast.nomer)) => post(routes.zhurnal.POST, `rebuild/${t.lease.id}/zhurnal`, { ...t.lease, files });
const publishBody = (t: Taken, rev: number, extra: Record<string, unknown> = {}) => {
  const bundle = bundleText(t.jobId, rev);
  return { ...t.lease, jobId: t.jobId, bundle, sha256: sha(bundle), plan: { ...PLAN1, tag: `plan-${rev}` }, zametki: "ok", ...extra };
};
const publish = (t: Taken, rev: number, extra: Record<string, unknown> = {}) => post(routes.publish.POST, "rebuild/publish", publishBody(t, rev, extra));
const fail = (t: Taken, code: string, retryable = false) => post(routes.fail.POST, "rebuild/fail", { ...t.lease, code, retryable, detail: "x" });
const rb = async (id: string) => (await pg`select r.id, r.status, r.error_code, r.attempt, r.result_version, r.kind from trial_dorabotki d
  join trial_rebuilds r on r.id = d.rebuild_id where d.job_id = ${id} order by d.nomer desc limit 1`)[0]!;
const jobRow = async (id: string) => (await pg`select bundle_version, result_version, bundle_hash, result from trial_jobs where id = ${id}`)[0]!;
const status = async (id: string) => (await repo.dorabotkaStatusFor(id, (await jobRow(id)).bundle_version as number))!;
const exists = (p: string) => fs.stat(p).then(() => true, () => false);
const clean = () => pg`delete from trial_rebuilds`;

describe.skipIf(!URL)("поправить рамкой: транспорт воркера К10 (real postgres)", () => {
  beforeAll(async () => {
    const postgres = (await import("postgres")).default;
    admin = postgres(URL!, { max: 1, onnotice: () => undefined });
    dbName = `k10_${process.pid}_${Date.now()}`;
    await admin.unsafe(`create database ${dbName}`);
    const own = new globalThis.URL(URL!);
    own.pathname = `/${dbName}`;
    process.env.DATABASE_URL = own.toString();
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_DORABOTKA = "1";
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    pg = postgres(own.toString(), { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
      await pg.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    }
    await fs.mkdir(DIR, { recursive: true });
    tok = await import("@/lib/token");
    bundles = await import("@/lib/trial/bundle");
    planLib = await import("@/lib/trial/repo-plan");
    ask = await import("@/app/api/trial/[id]/dorabotka/route");
    repo = await import("@/lib/trial/repo-dorabotka");
    W = await import("@/lib/trial/repo-dorabotka-worker");
    routes = {
      claim: await import("@/app/api/trial/worker/claim/route"), oblast: await import("@/app/api/trial/worker/rebuild/[id]/oblast/route"),
      zhurnal: await import("@/app/api/trial/worker/rebuild/[id]/zhurnal/route"), publish: await import("@/app/api/trial/worker/rebuild/publish/route"),
      fail: await import("@/app/api/trial/worker/rebuild/fail/route"), beat: await import("@/app/api/trial/worker/rebuild/heartbeat/route"),
      input: await import("@/app/api/trial/worker/rebuild/[id]/input/route"), base: await import("@/app/api/trial/worker/rebuild/[id]/base/route"),
    };
  }, 120_000);

  afterAll(async () => {
    await pg?.end();
    if (dbName) await admin?.unsafe(`drop database if exists ${dbName} with (force)`).catch(() => undefined);
    await admin?.end();
    await fs.rm(DIR, { recursive: true, force: true });
    for (const k of ["DATABASE_URL", "TRIAL_DORABOTKA", "TRIAL_WORKER_TOKEN"]) delete process.env[k];
  });

  it("claim: без флага `oblast` строку не отдают; с флагом — рамки, номер, база; пустая очередь — null", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    expect(await claim(false)).toBeNull();
    const t = (await claim())!;
    expect(t).toMatchObject({ jobId: id, oblast: { nomer: 1, oblasti: [FRAME], bazaVersion: 1 } });
    expect(await rb(id)).toMatchObject({ status: "running", attempt: 1, kind: "oblast" });
    expect(await claim()).toBeNull();
    expect(await status(id)).toMatchObject({ sostoyanie: "idet" });
  });

  it("прежние виды целы: воркер с `oblast` берёт и обычную пересборку; воркер без флага `oblast` берёт обычную, но не рамку", async () => {
    await clean();
    const a = await job();
    const b = await job();
    await askEdit(a);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version) values ('rb-furnish-1', ${b}, 'req-furnish1', '["living"]', 1)`;
    const x = (await post(routes.claim.POST, "claim", { workerId: "w-old", rebuilds: true })).body.rebuild;
    expect(x).toMatchObject({ id: "rb-furnish-1", kind: "furnish" });
    expect(x.oblast).toBeUndefined();
    await clean();
    await askEdit(await job(), 1);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version) values ('rb-furnish-2', ${b}, 'req-furnish2', '["living"]', 1)`;
    expect((await post(routes.claim.POST, "claim", { workerId: "w-new", rebuilds: true, oblast: true })).body.rebuild).toBeTruthy();
  });

  it("параллельно: 3 задания — 3 claim одновременно, каждый берёт свою строку, ни одна дважды", async () => {
    await clean();
    const ids = [await job(), await job(), await job()];
    for (const id of ids) await askEdit(id);
    const got = await Promise.all([1, 2, 3].map((n) => claim(true, `w-par-${n}`)));
    expect(got.every((g) => g !== null)).toBe(true);
    expect(new Set(got.map((g) => g!.jobId))).toEqual(new Set(ids));
    expect(new Set(got.map((g) => g!.lease.leaseToken)).size).toBe(3);
    expect(await claim()).toBeNull();
  });

  it("аренда: heartbeat продлевает; чужой токен и номер попытки — 409; отмена человеком («Отменить») — heartbeat 409 и публикация 409", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    expect((await post(routes.beat.POST, "rebuild/heartbeat", t.lease)).status).toBe(200);
    expect((await post(routes.beat.POST, "rebuild/heartbeat", { ...t.lease, leaseToken: "z".repeat(32) })).status).toBe(409);
    expect((await post(routes.beat.POST, "rebuild/heartbeat", { ...t.lease, attempt: 2 })).status).toBe(409);
    expect((await delo(id, "otmenit")).status).toBe(200);
    expect((await post(routes.beat.POST, "rebuild/heartbeat", t.lease)).status).toBe(409);
    await putZhurnal(t).catch(() => undefined);
    expect((await publish(t, 2)).status).toBe(409);
    expect((await jobRow(id)).bundle_version).toBe(1);
    expect((await getOblast(t.lease)).status).toBe(409);
  });

  it("аренда истекла — строку берёт другой воркер (попытка 2); старый heartbeat/publish/fail — 409", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t1 = (await claim())!;
    await pg`update trial_rebuilds set lease_until = now() - interval '1 second' where id = ${t1.lease.id}`;
    const t2 = (await claim(true, "w-two"))!;
    expect(t2.lease.id).toBe(t1.lease.id);
    expect(t2.lease.attempt).toBe(2);
    expect((await post(routes.beat.POST, "rebuild/heartbeat", t1.lease)).status).toBe(409);
    expect((await fail(t1, "model")).status).toBe(409);
    expect((await putZhurnal(t1)).status).toBe(409);
    expect((await publish(t2, 2)).status).toBe(409);               // журнала нет — версии нет
  });

  it("данные правки `…/oblast`: план страницы, рамки, база; без аренды 409; кривые заголовки 400; `input` и `base` отдают лист и тур", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    expect(await getOblast(t.lease)).toMatchObject({ status: 200, body: { ok: true, nomer: 1, bazaVersion: 1, oblasti: [FRAME], plan: PLAN1, istoriya: [] } });
    expect((await getOblast(t.lease, { authorization: `Bearer ${TOKEN}` })).status).toBe(400);
    expect((await getOblast(t.lease, { authorization: "Bearer bad" })).status).toBe(401);
    expect((await getOblast({ ...t.lease, leaseToken: "q".repeat(32) })).status).toBe(409);
    const base = await routes.base.GET(new Request("http://app/x", { headers: leaseHeaders(t.lease) }), { params: Promise.resolve({ id: t.lease.id }) });
    expect(base.status).toBe(200);
    const inp = await routes.input.GET(new Request("http://app/x", { headers: leaseHeaders(t.lease) }), { params: Promise.resolve({ id: t.lease.id }) });
    expect([200, 410]).toContain(inp.status);                        // файла листа в тесте нет: ответ 410 `input_missing` допустим, 409 — нет
  });

  it("данные правки `…/oblast` отдают правки человека к заданию (комнаты и проёмы, только подтверждённые) — воркер накладывает их на новую сборку; без правок — пустые списки", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    expect(await getOblast(t.lease)).toMatchObject({ status: 200, body: { ok: true, edits: [], openingEdits: [] } });   // правок нет — пусто, не отсутствует
    const anchor = JSON.stringify({ x: 0.5, y: 0.5 });
    await pg`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, w_cm, d_cm, built, request_id, confirmed_at)
      values (${id}, 'p0|r1', 'p0', 'r1', ${anchor}::jsonb, 'Кабинет', 'other', 360, 320, false, 'rq-edit-0001', now())`;
    await pg`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, built, request_id)
      values (${id}, 'p0|r2', 'p0', 'r2', ${anchor}::jsonb, 'Черновик', 'other', false, 'rq-edit-0002')`;                   // черновик (не подтверждён) — в сборку не едет
    await pg`insert into trial_opening_edits (job_id, op_key, panel, src_idx, src_c, kind, c, width_cm, removed, built, request_id, confirmed_at)
      values (${id}, 'p0|s0', 'p0', 0, ${JSON.stringify([250, 0])}::jsonb, 'window', ${JSON.stringify([120, 0])}::jsonb, 200, false, false, 'rq-open-0001', now())`;
    const got = await getOblast(t.lease);
    expect(got.status).toBe(200);
    expect(got.body.edits).toHaveLength(1);
    expect(got.body.edits[0]).toMatchObject({ panel: "p0", srcId: "r1", name: "Кабинет", kind: "other", wCm: 360, dCm: 320, anchor: { x: 0.5, y: 0.5 } });
    expect(got.body.edits[0].removed).toBeUndefined();
    expect(got.body.openingEdits).toEqual([{ panel: "p0", key: "s0", srcIdx: 0, srcC: [250, 0], kind: "window", c: [120, 0], widthCm: 200, removed: false, built: false }]);
    expect((await getOblast({ ...t.lease, leaseToken: "q".repeat(32) })).status).toBe(409);                              // чужой токен — правок не отдаём
    await pg`delete from trial_room_edits where job_id = ${id}`;
    await pg`delete from trial_opening_edits where job_id = ${id}`;
  });

  it("журнал К3: целиком на том `dorabotka/<NN>`; повтор — 200 repeated; другая запись на тот же номер — 409; опись не сходится — 422, на томе ничего", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    const dir = W.zhurnalDir(DIR, id, 1)!;
    const bad = zhurnal(1, "x");
    bad["03-ramki.json"] = Buffer.from("[]").toString("base64");
    expect(await putZhurnal(t, bad)).toMatchObject({ status: 422, body: { error: "bad_journal" } });
    expect(await exists(dir)).toBe(false);
    const wrongNomer = zhurnal(2);
    expect((await putZhurnal(t, wrongNomer)).status).toBe(422);
    const noPart = zhurnal(1);
    delete noPart["06-otvet-modeli.txt"];
    expect((await putZhurnal(t, noPart)).status).toBe(422);
    expect(await exists(dir)).toBe(false);
    expect(await putZhurnal(t)).toMatchObject({ status: 200, body: { ok: true, repeated: false } });
    expect((await fs.readdir(dir)).sort()).toHaveLength(10);
    expect(await fs.readFile(path.join(dir, "05-prompt.txt"), "utf8")).toBe("prompt-a");
    expect((await fs.readdir(path.dirname(dir))).filter((n) => n.endsWith(".tmp"))).toEqual([]);
    expect(await W.zhurnalEst(DIR, id, 1)).toBe(true);
    expect(await putZhurnal(t)).toMatchObject({ status: 200, body: { repeated: true } });
    expect((await putZhurnal(t, zhurnal(1, "other"))).status).toBe(409);
    expect(await fs.readFile(path.join(dir, "05-prompt.txt"), "utf8")).toBe("prompt-a");
  });

  it("журнал: файл вне белого списка и более 16 файлов — 400 по контракту; без SOSTAV — 422; пустой ответ модели допустим", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    const f = zhurnal(1);
    expect((await putZhurnal(t, { ...f, "../evil.json": "e30=" })).status).toBe(400);
    expect((await putZhurnal(t, { ...f, "09-lishnee.json": "e30=" })).status).toBe(400);
    const many = Object.fromEntries(Array.from({ length: 17 }, (_, i) => [`08-p${i}.json`, "e30="]));
    expect((await putZhurnal(t, many)).status).toBe(400);
    const noSostav = { ...f };
    delete noSostav["SOSTAV.json"];
    expect((await putZhurnal(t, noSostav)).status).toBe(422);
    expect((await putZhurnal(t, zhurnal(1, "e", { "06-otvet-modeli.txt": "" }))).status).toBe(200);
  });

  it("публикация: версия 2 (сервер сам кладёт план версии), `result_version` правки, «готово», «осталось» 1, прежняя версия цела; повтор — repeated", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    expect((await publish(t, 2)).body).toMatchObject({ ok: false, error: "zhurnal_missing" });   // журнала ещё нет
    expect((await jobRow(id)).bundle_version).toBe(1);
    expect((await putZhurnal(t)).status).toBe(200);
    expect(await publish(t, 2)).toMatchObject({ status: 200, body: { ok: true, version: 2, repeated: false } });
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, result_version: 2 });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(bundleText(id, 2));
    expect(await bundles.readBundle(DIR, id, 1)).toBe(bundleText(id, 1));
    expect(JSON.parse((await planLib.readPlanVersionText(id, 2, DIR))!)).toMatchObject({ tag: "plan-2" });
    expect(JSON.parse((await planLib.readPlanText(id, DIR))!)).toMatchObject({ tag: "plan-1" });          // текущий план до «Принять» прежний
    expect(await rb(id)).toMatchObject({ status: "done", result_version: 2 });
    expect((await pg`select result_version from trial_dorabotki where job_id = ${id}`)[0]!.result_version).toBe(2);
    expect(await status(id)).toMatchObject({ sostoyanie: "gotovo", ostalos: 1, versiya: 2 });
    expect(await publish(t, 2)).toMatchObject({ status: 200, body: { version: 2, repeated: true } });
    expect((await jobRow(id)).bundle_version).toBe(2);
    expect(await bundles.readBundle(DIR, id, 3)).toBeNull();
  });

  it("публикация с `result`: новый канон задания пишется той же транзакцией; чужой вид строки (`plan` у обычной пересборки) — 422", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    await putZhurnal(t);
    const sampleOk = (await import("./_trial-helpers")).sampleResult as () => Record<string, unknown>;
    const res = sampleOk();
    expect((await publish(t, 2, { result: res })).status).toBe(200);
    expect((await jobRow(id)).result).toMatchObject(JSON.parse(JSON.stringify(res)));
    const other = await job();
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version) values ('rb-plain', ${other}, 'req-plainxx1', '["living"]', 1)`;
    const f = (await post(routes.claim.POST, "claim", { workerId: "w-plain", rebuilds: true })).body.rebuild;
    const lease = { id: f.id, attempt: f.attempt, leaseToken: f.leaseToken };
    const b = bundleText(other, 2);
    expect((await post(routes.publish.POST, "rebuild/publish", { ...lease, jobId: other, bundle: b, sha256: sha(b), plan: PLAN1 })).status).toBe(422);
  });

  it("обычная публикация (без `plan`) строки `oblast` — 422: версию без плана и журнала не кладём", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    await putZhurnal(t);
    const plain = { ...publishBody(t, 2), plan: undefined, zametki: undefined };
    expect((await post(routes.publish.POST, "rebuild/publish", plain)).status).toBe(422);
    expect((await jobRow(id)).bundle_version).toBe(1);
  });

  it("stale: страница сменилась, пока шла правка — 409, версии нет, строка failed/stale, причина человеческая, правка не тратится", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    await putZhurnal(t);
    await pg`update trial_jobs set bundle_version = 2, result_version = 2 where id = ${id}`;
    expect((await publish(t, 3)).status).toBe(409);
    expect(await rb(id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect(await bundles.readBundle(DIR, id, 3)).toBeNull();
    expect(await status(id)).toMatchObject({ sostoyanie: "sboj", ostalos: 2 });
    expect((await import("@/contracts/trial-dorabotka-worker")).prichinaOblast("stale")).toMatch(/планировка изменилась/);
  });

  it("сбои: `pozzhe` (не в очередь) и `otkaz_vne`/`zhurnal`/`model`/`sbor` → «сбой», правка не тратится, версии нет; русская причина без «нейросеть»", async () => {
    const { prichinaOblast, OBLAST_FAIL_CODES } = await import("@/contracts/trial-dorabotka-worker");
    for (const code of OBLAST_FAIL_CODES) {
      await clean();
      const id = await job();
      await askEdit(id);
      const t = (await claim())!;
      expect(await fail(t, code)).toMatchObject({ status: 200, body: { ok: true, status: "failed" } });
      expect(await rb(id)).toMatchObject({ status: "failed", error_code: code });
      expect(await status(id)).toMatchObject({ sostoyanie: "sboj", ostalos: 2 });
      expect((await jobRow(id)).bundle_version).toBe(1);
      expect(prichinaOblast(code)).toMatch(/правка не потрачена/);
      expect(prichinaOblast(code)).not.toMatch(/нейросет/i);
      expect(await claim()).toBeNull();
    }
    expect(prichinaOblast("cancelled")).toBeNull();
    expect(prichinaOblast("lease_lost")).toBeNull();
    expect(prichinaOblast("что-то новое")).toMatch(/не получилось/);
  });

  it("`pozzhe` с `retryable`: строка возвращается в очередь, попытка не тратится (attempt 1 снова); без `retryable` — сбой и можно запросить заново", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    expect(await fail(t, "pozzhe", true)).toMatchObject({ body: { status: "queued" } });
    const again = (await claim(true, "w-later"))!;
    expect(again.lease.id).toBe(t.lease.id);
    expect(again.lease.attempt).toBe(1);
    expect(await fail(again, "pozzhe")).toMatchObject({ body: { status: "failed" } });
    expect(await status(id)).toMatchObject({ sostoyanie: "sboj", ostalos: 2 });
    expect(await askEdit(id, 2)).toMatchObject({ status: 202, body: { nomer: 2 } });
  });

  it("после публикации: «Принять» оставляет версию; следующая правка берёт план ПРИНЯТОЙ версии и историю прежней (журнал К3)", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    await putZhurnal(t);
    expect((await publish(t, 2)).status).toBe(200);
    expect(await delo(id, "prinyat")).toMatchObject({ status: 200, body: { dorabotka: { sostoyanie: "net", versiya: 2, ostalos: 1 } } });
    expect(await askEdit(id, 2, { baza: 2 })).toMatchObject({ status: 202, body: { nomer: 2 } });
    const t2 = (await claim())!;
    expect(t2.oblast).toMatchObject({ nomer: 2, bazaVersion: 2 });
    const got = await getOblast(t2.lease);
    expect(got.body.plan).toMatchObject({ tag: "plan-2" });
    expect(got.body.istoriya).toEqual([{ nomer: 1, ramki: [FRAME], vektor_do: { tag: "do", nomer: 1 }, vektor_posle: { tag: "posle", nomer: 1 } }]);
    expect((await putZhurnal(t2)).status).toBe(200);
    expect(await publish(t2, 3)).toMatchObject({ status: 200, body: { version: 3 } });
    expect((await pg`select count(*)::int as n from trial_rebuilds where job_id = ${id} and status = 'done'`)[0]!.n).toBe(2);
  });

  it("после «Вернуть»: новая версия с байтами прежней, а план для следующей правки — прежний (текущий не менялся); вернувшаяся правка в историю не идёт", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    const t = (await claim())!;
    await putZhurnal(t);
    expect((await publish(t, 2)).status).toBe(200);
    expect(await delo(id, "vernut")).toMatchObject({ status: 200, body: { dorabotka: { versiya: 3 } } });
    expect(await askEdit(id, 2, { baza: 3 })).toMatchObject({ status: 202 });
    const t2 = (await claim())!;
    const got = await getOblast(t2.lease);
    expect(got.body.plan).toMatchObject({ tag: "plan-1" });
    expect(got.body.istoriya).toEqual([]);
  });

  it("устаревший claim: строка, чья база уже не текущая версия страницы, в работу не берётся — сразу failed/stale", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    await pg`update trial_jobs set bundle_version = 2, result_version = 2 where id = ${id}`;
    expect(await claim()).toBeNull();
    expect(await rb(id)).toMatchObject({ status: "failed", error_code: "stale" });
  });

  it("публичный вид задания не показывает строку `oblast` как общую пересборку (`rebuild` пуст) — состояние правки отдаёт К4", async () => {
    await clean();
    const id = await job();
    await askEdit(id);
    await claim();
    const view = (await import("@/lib/trial/repo-public")).jobView;
    const v = await view(id);
    expect(v).toMatchObject({ rebuild: null, rebuildError: null, listing: null, roomEdit: null, tourUpdate: null });
  });
});
