import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";

// ПЛАН АСТРЫ №1030 (группа «Единый пакет и правки агента»; поправка владельца TG 2000): после правки агента совпадают ВЕРСИЯ плана, ИСТОРИЯ и ОСТАТОК в кабинете (ЛК),
// в Админе и в API партнёров. Один и тот же факт читают разные места кода — тест снимает их все разом и сверяет между собой и с независимым счётом прямо по базе:
//  • остаток: ЛК (`lkLimit`, `listPlans`, `ledgerOf.balance`) = Админ (`summaryOf`, `listPartners`) = API (`GET /api/partner/v1/limit`) = сумма журнала по базе;
//  • история денег: строки `ledgerOf` (то, что видит партнёр и Админ → «Начисления») после правки те же, что до неё; по заданию один резерв, ни одной строки от правки;
//  • версия: `trial_jobs.bundle_version` = `result_version` = `vectorVersion` в API и в кабинете = `version` страницы правки агента; растёт на 1 за опубликованную пересборку;
//  • история правок: по одной строке `trial_rebuilds` на правку (повтор — та же), версии по порядку, без пропусков.
// На НАСТОЯЩЕЙ Postgres (приём `acceptPartnerUpload`, настоящие ручки правки, воркер `claimRebuild`/`publishRebuild`). Сервис кадров не нужен: платных вызовов нет.
// Как считать итог задания (списать/вернуть) решают задачи №956–962 — тест сверяет читателей между собой и «до/после правки», а не конкретный итог.
// Автозамены товара в main ещё нет — случай добавить, когда она появится (поправка TG 2000: автозамена бесплатна, версия и история меняются, остаток нет).
// Гоняется только при TEST_DATABASE_URL (ПУСТАЯ база: тесты чистят свои таблицы), иначе пропускается. Номера и ключи — только здесь.

const URL = process.env.TEST_DATABASE_URL;
const P = "ebh-";
const DIR = path.join(process.cwd(), ".vitest", `lk-edit-balance-history-${process.pid}`);
const KEY = "H".repeat(22);
const OWN = "o".repeat(40);
let cookie = "";
let ipN = 0;
const WORKER = "papi-ebh";
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const room = (id: string, src: string, x: number, kind: string) => ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const planBundle = (id: string, rev: number) => JSON.stringify(bundleOf(id, {
  rev,
  rooms_geo: { living: geo, "bedroom-1": geo },
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: false }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom")],
    openings: [{ kind: "door", c: [400, 150], widthCm: 80, exterior: false }] }] },
}));

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  rw: typeof import("@/lib/trial/repo-rebuild-worker");
  acc: typeof import("@/lib/partner-api/repo");
  limit: typeof import("@/lib/partner-api/limit");
  bundle: typeof import("@/lib/trial/repo-bundle");
  token: typeof import("@/lib/token");
  editKey: typeof import("@/lib/trial/edit-key");
  status: typeof import("@/lib/trial/repo-plan-status");
  keys: typeof import("@/lib/partner-api/keys");
  lk: typeof import("@/lib/lk/session");
  lkLimit: typeof import("@/lib/lk/limit");
  lkPlans: typeof import("@/lib/lk/plans");
  lkPlansView: typeof import("@/lib/lk/plans-view");
  lkLedger: typeof import("@/lib/lk/ledger");
  lkVector: typeof import("@/lib/lk/vector");
  adminSummary: typeof import("@/lib/admin/nachisleniya");
  adminPartners: typeof import("@/lib/admin/partners");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let rev = 100;
let rq = 0;
const reqId = () => `req-${String(++rq).padStart(8, "0")}`;

type Company = { partner: ApiPartner; staff: number; apiKey: string };
/** Компания с пакетом в 5 планировок, один сотрудник (автор заданий из кабинета, cookie) и ключ компании для API. */
async function company(): Promise<Company> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${"Партнёр " + id}, 'live', ${`${id}@ebh-test.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 5, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@ebh-test.example`}, 'admin') returning id`;
  cookie = `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
  const apiKey = "rl_live_" + createHash("sha256").update(id).digest("base64url").slice(0, 43);
  await pg`insert into partner_keys (partner_id, key_hash, label, scopes) values (${id}, ${L.keys.apiKeyHash(apiKey)}, 'сайт', '{api}')`;
  return { partner: { partnerId: id, mode: "live", speed: "online", keyKind: "live", concurrent: 5, rate10: null, keyHash: null }, staff: Number(s!.id), apiKey };
}
const ip = () => `10.8.${Math.floor(++ipN / 250)}.${(ipN % 250) + 1}`;
async function accept(co: Company, ref: string) {
  const id = L.token.randomJobId();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  const staged = { partPath, mime: "image/png" as const, bytes: 100, inputHash: sha(ref + "a"), listing: null };
  const r = await L.acc.acceptPartnerUpload(staged, id, DIR, co.partner, ref, process.env, new Date(), {
    channel: "lk", staffId: co.staff, keyId: null, edit: { hash: L.editKey.editKeyHash(KEY), enc: null },
  });
  return { id, r };
}
/** Задание готово: принято, взято воркером партнёров, опубликована первая версия данных, итог записан (планировка получилась). */
async function done(co: Company): Promise<string> {
  const a = await accept(co, `lk-${co.staff}-${reqId()}`);
  if (a.r.kind !== "new") throw new Error(`приём не создал задание: ${a.r.kind}`);
  const c = (await L.repo.claim(WORKER, "partner"))!;
  const f = { id: a.id, attempt: c.attempt, leaseToken: c.leaseToken };
  await L.bundle.publishBundle(f, planBundle(a.id, 1), sha(planBundle(a.id, 1)), DIR, PIN);
  expect(await L.repo.acceptResult({ ...f, furniture: true }, JSON.stringify(sampleResult()), "r".repeat(64))).toBe("ok");
  return a.id;
}
const post = async (route: "room-edit" | "confirm", id: string, b: Record<string, unknown>) => {
  const mod = route === "room-edit" ? await import("@/app/api/trial/[id]/room-edit/route") : await import("@/app/api/trial/[id]/confirm/route");
  const r = await mod.POST(new Request(`http://app/api/trial/${id}/${route}`, { method: "POST", headers: { "content-type": "application/json", cookie, "x-forwarded-for": ip() }, body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
};
const dbVersion = async (id: string) => Number((await pg`select bundle_version from trial_jobs where id = ${id}`)[0]!.bundle_version);
const roomEdit = async (id: string, over: Record<string, unknown> = {}) =>
  post("room-edit", id, { k: KEY, request_id: reqId(), base_version: await dbVersion(id), room: "bedroom-1", name: "Спальня 1", w_cm: 470, d_cm: 350, ...over });
/** Воркер забирает ждущую пересборку и публикует новую версию данных; возвращает её номер. */
async function workerPublishes(id: string): Promise<number> {
  const g = (await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner"))!;
  expect(g, "воркер партнёров забрал пересборку").not.toBeNull();
  const out = planBundle(id, ++rev);
  const r = await L.rw.publishRebuild({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, jobId: id }, out, sha(out), DIR, PIN);
  expect(r).toMatchObject({ repeated: false });
  return (r as { version: number }).version;
}

/** ОСТАТОК и ИСТОРИЯ глазами каждого читателя: ЛК, Админ, API и независимый счёт по базе. Один и тот же снимок до и после правки. */
async function money(co: Company) {
  const p = co.partner.partnerId;
  const lk = await L.lkLimit.lkLimit(p);
  const plans = await L.lkPlans.listPlans(p, L.lkPlansView.DEFAULT_QUERY);
  const hist = await L.lkLedger.ledgerOf(p, { filter: "all", month: "", limit: 100 });
  const sum = await L.adminSummary.summaryOf(p);
  const item = (await L.adminPartners.listPartners()).find((x) => x.id === p);
  const lim = await (await import("@/app/api/partner/v1/limit/route")).GET(new Request("http://app/api/partner/v1/limit", { headers: { authorization: `Bearer ${co.apiKey}`, "x-forwarded-for": ip() } }));
  const api = (await lim.json()) as { remaining: number; total: number; reserved: number };
  const [db] = await pg`select coalesce(sum(qty), 0)::int as remaining,
      (select count(*)::int from partner_limit_ledger r where r.partner_id = ${p} and r.kind = 'reserve') as reserves,
      (select count(*)::int from partner_limit_ledger r where r.partner_id = ${p} and r.kind not in ('paid', 'reserve', 'charge')) as other
    from partner_limit_ledger where partner_id = ${p}`;
  // читатели сверяются между собой при КАЖДОМ снимке (до правки и после), а не только в двух тестах
  const seen = [lk?.remaining, plans.remaining, hist.balance, sum?.remaining, item?.remaining, api.remaining, Number(db!.remaining)];
  expect(new Set(seen).size, `остаток у читателей ЛК/ЛК-планы/история/Админ/Админ-список/API/база: ${JSON.stringify(seen)}`).toBe(1);
  expect(new Set([sum?.credited, item?.credited, api.total]).size, "«начислено» у Админа и API").toBe(1);
  return {
    remaining: { lkLimit: lk?.remaining, lkPlans: plans.remaining, lkHistory: hist.balance, adminSummary: sum?.remaining, adminPartners: item?.remaining, api: api.remaining, db: db!.remaining },
    credited: { adminSummary: sum?.credited, adminPartners: item?.credited, api: api.total },
    apiStatus: lim.status,
    apiReserved: api.reserved,
    /** История: что видит партнёр (и Админ в «Начислениях») — вид, ± и остаток после строки, заголовок. Номер строки не берём. */
    history: hist.rows.map((r) => ({ kind: r.kind, qty: r.qty, balance: r.balance, title: r.title })),
    ledgerReserves: Number(db!.reserves),
    ledgerOther: Number(db!.other),
  };
}
/** ВЕРСИЯ плана глазами каждого читателя. */
async function versions(co: Company, id: string) {
  const [j] = await pg`select bundle_version, result_version from trial_jobs where id = ${id}`;
  const api = await (await import("@/app/api/partner/v1/plans/[id]/vector/route")).GET(
    new Request(`http://app/api/partner/v1/plans/${id}/vector`, { headers: { authorization: `Bearer ${co.apiKey}`, "x-forwarded-for": ip() } }), { params: Promise.resolve({ id }) });
  const lkv = await L.lkVector.cabinetVector(co.partner.partnerId, id);
  const agent = await L.status.rebuildStatus(id, KEY);
  return {
    bundle: Number(j!.bundle_version),
    result: Number(j!.result_version),
    api: api.status === 200 ? ((await api.json()) as { vectorVersion: number }).vectorVersion : `api ${api.status}`,
    lk: typeof lkv === "string" ? lkv : lkv.json.vectorVersion,
    agent: "ok" in agent && agent.ok ? agent.version : "нет доступа",
  };
}
const same = (v: number) => ({ bundle: v, result: v, api: v, lk: v, agent: v });
/** До первой пересборки: итог задания поднял `result_version` до 2 (его видят API и кабинет), а `bundle_version` (его видит страница агента) остался 1. Первая же пересборка сводит их в одну версию. */
const START = { bundle: 1, result: 2, api: 2, lk: 2, agent: 1 };
const rebuildsOf = async (id: string) => (await pg`select kind, status, result_version::int as v from trial_rebuilds where job_id = ${id} order by created_at, id`).map((r) => ({ kind: String(r.kind), status: String(r.status), v: r.v == null ? null : Number(r.v) }));

describe.skipIf(!URL)("после правки совпадают версия, история и остаток в ЛК, Админе и API — №1030 (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.TRY_LOGIN = "1";     // вход сотрудников: ручки правки открыты заданиям кабинета (канал lk) по cookie
    process.env.PARTNER_API = "1";   // без него воркер партнёров заданий не получает и итог задания не рассчитывается
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    await fs.mkdir(DIR, { recursive: true });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      repo: await import("@/lib/trial/repo-worker"),
      rw: await import("@/lib/trial/repo-rebuild-worker"),
      acc: await import("@/lib/partner-api/repo"),
      limit: await import("@/lib/partner-api/limit"),
      bundle: await import("@/lib/trial/repo-bundle"),
      token: await import("@/lib/token"),
      editKey: await import("@/lib/trial/edit-key"),
      status: await import("@/lib/trial/repo-plan-status"),
      keys: await import("@/lib/partner-api/keys"),
      lk: await import("@/lib/lk/session"),
      lkLimit: await import("@/lib/lk/limit"),
      lkPlans: await import("@/lib/lk/plans"),
      lkPlansView: await import("@/lib/lk/plans-view"),
      lkLedger: await import("@/lib/lk/ledger"),
      lkVector: await import("@/lib/lk/vector"),
      adminSummary: await import("@/lib/admin/nachisleniya"),
      adminPartners: await import("@/lib/admin/partners"),
    };
    L.acc.resetAuthorColumns();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_workers`;
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("до правки: точка отсчёта: остаток 4 одинаков у всех; версия у ЛК и API 2 (`result_version` после итога), у страницы агента 1 (`bundle_version`) — расхождение существует до первой пересборки", async () => {
    const co = await company();
    const id = await done(co);
    expect(await versions(co, id)).toEqual(START);
    const m = await money(co);
    expect(m.remaining).toEqual({ lkLimit: 4, lkPlans: 4, lkHistory: 4, adminSummary: 4, adminPartners: 4, api: 4, db: 4 });
    expect(m.credited).toEqual({ adminSummary: 5, adminPartners: 5, api: 5 });
    expect(m.apiStatus).toBe(200);
    expect(m.ledgerReserves).toBe(1);
    expect(m.history.filter((r) => r.kind === "reserve")).toHaveLength(1);
  });

  it("одна правка: версия стала 3 везде (и `bundle_version`, и `result_version`), остаток и история денег прежние у ЛК, Админа и API, в истории правок одна строка", async () => {
    const co = await company();
    const id = await done(co);
    const before = await money(co);
    expect(await roomEdit(id)).toMatchObject({ status: 202, body: { ok: true, repeated: false, edit: { status: "queued" } } });
    // пока пересборка ждёт воркера, версия прежняя у всех, деньги не тронуты
    expect(await versions(co, id)).toEqual(START);
    expect(await money(co)).toEqual(before);
    expect(await workerPublishes(id)).toBe(3);
    expect(await versions(co, id)).toEqual(same(3));
    expect(await money(co)).toEqual(before);
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done", v: 3 }]);
  });

  it("несколько правок подряд: версии 3, 4, 5 без пропусков и везде одни и те же, остаток не уходит, в истории правок по строке на правку", async () => {
    const co = await company();
    const id = await done(co);
    const before = await money(co);
    for (const v of [3, 4, 5]) {
      expect(await roomEdit(id, { w_cm: 400 + v * 10 })).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
      expect(await workerPublishes(id)).toBe(v);
      expect(await versions(co, id)).toEqual(same(v));
      expect(await money(co)).toEqual(before);
    }
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done", v: 3 }, { kind: "edit", status: "done", v: 4 }, { kind: "edit", status: "done", v: 5 }]);
  });

  it("повтор той же правки и правка по устаревшей версии: вторая пересборка и вторая версия не появляются, остаток и история прежние", async () => {
    const co = await company();
    const id = await done(co);
    const before = await money(co);
    const b = { k: KEY, request_id: reqId(), base_version: 1, room: "bedroom-1", name: "Спальня 1", w_cm: 470, d_cm: 350 };
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { ok: true, repeated: true } });
    expect(await workerPublishes(id)).toBe(3);
    expect(await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner")).toBeNull();   // второй пересборки нет
    // повтор уже опубликованной правки тоже не делает версию 3
    expect(await post("room-edit", id, b)).toMatchObject({ body: { repeated: true } });
    expect(await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner")).toBeNull();
    expect(await versions(co, id)).toEqual(same(3));
    // правка, начатая с версии 1, когда уже 2, не принимается и версию не двигает
    const stale = await roomEdit(id, { base_version: 1, w_cm: 555 });
    expect(stale.status).toBeGreaterThanOrEqual(400);
    expect(await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner")).toBeNull();
    expect(await versions(co, id)).toEqual(same(3));
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done", v: 3 }]);
    expect(await money(co)).toEqual(before);
  });

  it("подтверждение планировки после правки: ещё одна версия, везде одна и та же; остаток и история денег те же", async () => {
    const co = await company();
    const id = await done(co);
    const before = await money(co);
    expect(await roomEdit(id, { draft: true })).toMatchObject({ status: 200, body: { ok: true, draft: true } });
    expect(await post("confirm", id, { k: KEY, request_id: reqId(), base_version: 1, rooms_ok: [] })).toMatchObject({ status: 202, body: { ok: true } });
    expect(await workerPublishes(id)).toBe(3);
    expect(await versions(co, id)).toEqual(same(3));
    expect(await money(co)).toEqual(before);
  });

  it("два задания одной компании: правка первого не меняет версию второго, остаток общий и у всех читателей одинаковый", async () => {
    const co = await company();
    const a = await done(co);
    const b = await done(co);
    const before = await money(co);
    expect(before.remaining).toEqual({ lkLimit: 3, lkPlans: 3, lkHistory: 3, adminSummary: 3, adminPartners: 3, api: 3, db: 3 });
    expect(await roomEdit(a)).toMatchObject({ status: 202 });
    expect(await workerPublishes(a)).toBe(3);
    expect(await versions(co, a)).toEqual(same(3));
    expect(await versions(co, b)).toEqual(START);
    expect(await money(co)).toEqual(before);
    expect((await money(co)).history.filter((r) => r.kind === "reserve")).toHaveLength(2);   // по резерву на задание, не больше
  });
});
