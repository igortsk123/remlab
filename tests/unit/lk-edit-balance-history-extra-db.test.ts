import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";

// ДОДЕЛКА Z4462 к Z4198 (план Астры №1030; правило владельца TG 2000: единица пакета = законченная планировка, правка и повтор правки = 0).
// Тест Z4198 (`lk-edit-balance-history-db.test.ts`) сверяет читателей МЕЖДУ СОБОЙ и «до/после правки»: если все читатели вместе ошибутся одинаково (резерв −2 вместо −1,
// остаток строки истории не тот, знак у строки не тот), он остаётся зелёным (поломка «e» из приёмки Z4198). Здесь — АБСОЛЮТНЫЕ числа случая, записанные цифрами:
//  • пакет 5 планировок, одно задание (резерв −1): остаток 4, «начислено» 5, зарезервировано 1 — после правки, повтора, устаревшей правки, подтверждения и трёх правок подряд;
//  • история (как её видит партнёр и Админ → «Начисления», новые сверху): «Планировка …» −1 → остаток после строки 4; «Платный пакет выдан» +5 → остаток после строки 5;
//  • у правки своих денежных строк нет: после неё новых строк журнала с ненулевым числом нет, сумма по базе прежняя.
// Те же числа — у ЛК (`lkLimit`, `listPlans`, `ledgerOf`), Админа (`summaryOf`, `listPartners`) и API (`GET /api/partner/v1/limit`). Две компании-задания — остаток 3.
// На НАСТОЯЩЕЙ Postgres; платных вызовов нет. Гоняется только при TEST_DATABASE_URL (ПУСТАЯ база), иначе пропускается. Номера и ключи — только здесь.


const URL = process.env.TEST_DATABASE_URL;
const P = "ebx-";
const DIR = path.join(process.cwd(), ".vitest", `lk-edit-balance-history-extra-${process.pid}`);
const KEY = "H".repeat(22);
const OWN = "o".repeat(40);
let cookie = "";
let ipN = 0;
const WORKER = "papi-ebx";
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
  await pg`insert into partners (id, name, mode, email) values (${id}, ${"Партнёр " + id}, 'live', ${`${id}@ebx-test.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 5, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@ebx-test.example`}, 'admin') returning id`;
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

describe.skipIf(!URL)("после правки остаток и строки истории — ровно те числа, что были в случае, в ЛК, Админе и API — №1030, доделка Z4462 (real postgres)", () => {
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

  /** Числа случая: пакет 5, `jobs` заданий по резерву −1. Остаток 5 − jobs, начислено 5; история новыми сверху: резервы (остаток после строки 5 − k), внизу «пакет +5 → 5». Одинаково у всех читателей. */
  async function expectCase(co: Company, jobs: number) {
    const p = co.partner.partnerId;
    const left = 5 - jobs;
    const m = await money(co);
    expect(m.remaining, "остаток у ЛК / ЛК-планов / истории / Админа / списка Админа / API / базы").toEqual({ lkLimit: left, lkPlans: left, lkHistory: left, adminSummary: left, adminPartners: left, api: left, db: left });
    expect(m.credited, "«начислено» у Админа, списка и API").toEqual({ adminSummary: 5, adminPartners: 5, api: 5 });
    expect(m.apiStatus).toBe(200);
    expect(m.apiReserved, "API: в резерве (принятые и ещё не рассчитанные) — после итога заданий 0").toBe(0);
    expect(m.ledgerReserves).toBe(jobs);
    expect(m.ledgerOther, "строк журнала другого вида нет").toBe(0);
    // история: строка за строкой, с остатком после каждой (резервы новые сверху)
    const reserves = Array.from({ length: jobs }, (_, i) => ({ kind: "reserve", qty: -1, balance: 5 - (jobs - i) }));
    expect(m.history.map((r) => ({ kind: r.kind, qty: r.qty, balance: r.balance }))).toEqual([...reserves, { kind: "paid", qty: 5, balance: 5 }]);
    for (const r of m.history) expect(r.title, `заголовок строки «${r.kind}»`).toEqual(r.kind === "paid" ? "Платный пакет выдан" : expect.stringMatching(/^Планировка /));
    // независимый счёт по базе: по видам — пакет +5 одной строкой, резервы −1 на задание, остальные (кроме нулевых «charge») отсутствуют
    const byKind = await pg`select kind, sum(qty)::int as s, count(*)::int as c from partner_limit_ledger where partner_id = ${p} and kind <> 'charge' group by kind order by kind`;
    expect(byKind.map((r) => ({ kind: String(r.kind), s: Number(r.s), c: Number(r.c) }))).toEqual([{ kind: "paid", s: 5, c: 1 }, { kind: "reserve", s: -jobs, c: jobs }]);
    const [z] = await pg`select coalesce(sum(qty), 0)::int as s, count(*)::int as c from partner_limit_ledger where partner_id = ${p} and kind = 'charge'`;
    expect({ s: Number(z!.s), c: Number(z!.c) }, "итог каждого задания — одна нулевая строка «charge», не больше").toEqual({ s: 0, c: jobs });
  }
  const maxId = async (co: Company) => Number((await pg`select coalesce(max(id), 0)::bigint as m from partner_limit_ledger where partner_id = ${co.partner.partnerId}`)[0]!.m);
  /** У правки денежных строк нет: после `from` новых ненулевых строк журнала не появилось. */
  const noMoneyRowsSince = async (co: Company, from: number) =>
    Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${co.partner.partnerId} and id > ${from} and qty <> 0`)[0]!.n);

  it("точка отсчёта: одно задание — остаток 4 из 5, зарезервировано 1, история «Планировка −1 → 4», «Пакет +5 → 5» — у всех читателей", async () => {
    const co = await company();
    await done(co);
    await expectCase(co, 1);
  });

  it("одна правка: остаток 4, в истории те же две строки (−1 → 4 и +5 → 5), новых денежных строк нет — в ЛК, Админе и API одинаково", async () => {
    const co = await company();
    const id = await done(co);
    const from = await maxId(co);
    expect(await roomEdit(id)).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
    await expectCase(co, 1);                                   // правка принята, ждёт воркера
    expect(await workerPublishes(id)).toBe(3);
    await expectCase(co, 1);                                   // правка опубликована
    expect(await noMoneyRowsSince(co, from)).toBe(0);
  });

  it("три правки подряд: после каждой остаток по-прежнему 4, история из двух строк, в журнале ни одной новой ненулевой строки", async () => {
    const co = await company();
    const id = await done(co);
    const from = await maxId(co);
    for (const v of [3, 4, 5]) {
      expect(await roomEdit(id, { w_cm: 400 + v * 10 })).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
      expect(await workerPublishes(id)).toBe(v);
      await expectCase(co, 1);
    }
    expect(await noMoneyRowsSince(co, from)).toBe(0);
  });

  it("повтор той же правки и правка по устаревшей версии — 0: остаток 4 и две строки истории прежние", async () => {
    const co = await company();
    const id = await done(co);
    const from = await maxId(co);
    const b = { k: KEY, request_id: reqId(), base_version: 1, room: "bedroom-1", name: "Спальня 1", w_cm: 470, d_cm: 350 };
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { ok: true, repeated: true } });
    await expectCase(co, 1);
    expect(await workerPublishes(id)).toBe(3);
    expect(await post("room-edit", id, b)).toMatchObject({ body: { repeated: true } });       // повтор уже опубликованной
    expect((await roomEdit(id, { base_version: 1, w_cm: 555 })).status).toBeGreaterThanOrEqual(400);   // устаревшая
    await expectCase(co, 1);
    expect(await noMoneyRowsSince(co, from)).toBe(0);
  });

  it("подтверждение планировки после правки: остаток 4 и две строки истории прежние", async () => {
    const co = await company();
    const id = await done(co);
    const from = await maxId(co);
    expect(await roomEdit(id, { draft: true })).toMatchObject({ status: 200, body: { ok: true, draft: true } });
    expect(await post("confirm", id, { k: KEY, request_id: reqId(), base_version: 1, rooms_ok: [] })).toMatchObject({ status: 202, body: { ok: true } });
    expect(await workerPublishes(id)).toBe(3);
    await expectCase(co, 1);
    expect(await noMoneyRowsSince(co, from)).toBe(0);
  });

  it("два задания одной компании: остаток 3, история «−1 → 3», «−1 → 4», «+5 → 5»; правка первого ничего не меняет", async () => {
    const co = await company();
    const a = await done(co);
    await done(co);
    await expectCase(co, 2);
    const from = await maxId(co);
    expect(await roomEdit(a)).toMatchObject({ status: 202 });
    expect(await workerPublishes(a)).toBe(3);
    await expectCase(co, 2);
    expect(await noMoneyRowsSince(co, from)).toBe(0);
  });
});
