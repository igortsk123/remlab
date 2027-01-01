import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";

// ПЛАН АСТРЫ №1026 (группа «Единый пакет и правки агента»; поправка владельца TG 2000): правка агента, подтверждение планировки, пересборка («Обустроить»),
// обновление фото и повтор той же отправки НЕ создают второй резерв и вообще никаких денежных строк: по заданию в журнале `partner_limit_ledger` ровно один резерв
// и не больше одного расчёта (их ставит приём и итог задания), а всё, что делает агент после этого, журнал, остаток, «в резерве» и очередь сообщений партнёру не меняет.
// На НАСТОЯЩЕЙ Postgres, настоящим приёмом партнёра (`acceptPartnerUpload`: резерв вместе с заданием) и настоящими ручками/функциями правки (`/api/trial/<id>/room-edit`,
// `opening-edit`, `confirm`, `askRebuild`, `askPhoto`), воркер пересборки — настоящий `claimRebuild`/`publishRebuild`/`failRebuild`. Сервис кадров подменён (`send`): платных вызовов нет.
// Тест сверяет СНИМОК журнала до и после каждой операции, а не «сколько должно быть»: как считать расчёт (списать или вернуть) решают задачи №956–962, тест от них не зависит.
// Гоняется только при TEST_DATABASE_URL (ПУСТАЯ база: тесты чистят таблицы), иначе пропускается. Номера и ключи — только здесь.

const URL = process.env.TEST_DATABASE_URL;
const P = "nch-";
const DIR = path.join(process.cwd(), ".vitest", `lk-edit-no-charge-${process.pid}`);
const KEY = "N".repeat(22);
const OWN = "o".repeat(40);
let cookie = "";
let ipN = 0;
const WORKER = "papi-nch";
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const room = (id: string, src: string, x: number, kind: string) => ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
/** Версия данных: гостиная (фото можно), спальня 1 (готова), спальня 2 (ждёт проверки размера — её берёт «Обустроить»), дверь между гостиной и спальней 1. */
const planBundle = (id: string, rev: number) => JSON.stringify(bundleOf(id, {
  rev,
  rooms_geo: { living: geo, "bedroom-1": geo },
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: false },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "awaiting_check", photo_ok: false }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom"), room("bedroom-2", "r3", 800, "bedroom")],
    openings: [{ kind: "door", c: [400, 150], widthCm: 80, exterior: false }] }] },
}));
const VIEWS = [{ camera: "C1", id: "a".repeat(64) }, { camera: "C2", id: "b".repeat(64) }];
const order = () => ({ room_id: "living", views: VIEWS, room: { w: 400, d: 300 }, items: [{ role: "диван", x: 1, y: 1, msid: "1_a", img: "https://shop.example/a.jpg", price: 100 }], quality: "draft" });

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  rw: typeof import("@/lib/trial/repo-rebuild-worker");
  acc: typeof import("@/lib/partner-api/repo");
  limit: typeof import("@/lib/partner-api/limit");
  bundle: typeof import("@/lib/trial/repo-bundle");
  token: typeof import("@/lib/token");
  editKey: typeof import("@/lib/trial/edit-key");
  rebuild: typeof import("@/lib/trial/repo-rebuild");
  photo: typeof import("@/lib/trial/repo-photo");
  contracts: typeof import("@/contracts/trial");
  lk: typeof import("@/lib/lk/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let rev = 100;
let rq = 0;
const reqId = () => `req-${String(++rq).padStart(8, "0")}`;

type Company = { partner: ApiPartner; staff: number };
/** Компания с пакетом в 5 планировок и один сотрудник (автор заданий из кабинета). */
async function company(): Promise<Company> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${"Партнёр " + id}, 'live', ${`${id}@nch-test.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 5, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@nch-test.example`}, 'admin') returning id`;
  cookie = `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
  return { partner: { partnerId: id, mode: "live", speed: "online", keyKind: "live", concurrent: 5, rate10: null, keyHash: null }, staff: Number(s!.id) };
}
/** Приём из кабинета, как делает `prinyat.ts`: файл → `acceptPartnerUpload` (резерв вместе с заданием); `body` — содержимое файла (другое — другой хеш). */
async function accept(co: Company, ref: string, body = "a") {
  const id = L.token.randomJobId();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  const staged = { partPath, mime: "image/png" as const, bytes: 100, inputHash: sha(ref + body), listing: null };
  const r = await L.acc.acceptPartnerUpload(staged, id, DIR, co.partner, ref, process.env, new Date(), {
    channel: "lk", staffId: co.staff, keyId: null, edit: { hash: L.editKey.editKeyHash(KEY), enc: null },
  });
  return { id, r };
}
/** Задание идёт: принято, взято воркером партнёров, опубликована первая версия данных. */
async function running(co: Company) {
  const a = await accept(co, `lk-${co.staff}-${reqId()}`);
  if (a.r.kind !== "new") throw new Error(`приём не создал задание: ${a.r.kind}`);
  const c = (await L.repo.claim(WORKER, "partner"))!;
  const f = { id: a.id, attempt: c.attempt, leaseToken: c.leaseToken };
  await L.bundle.publishBundle(f, planBundle(a.id, 1), sha(planBundle(a.id, 1)), DIR, PIN);
  return { id: a.id, f };
}
/** Задание готово (планировка получилась): итог записан, резерв рассчитан. */
async function done(co: Company) {
  const j = await running(co);
  expect(await L.repo.acceptResult({ ...j.f, furniture: true }, JSON.stringify(sampleResult()), "r".repeat(64))).toBe("ok");
  return j.id;
}
/** Всё денежное партнёра: журнал (без номера строки), сообщения партнёру, остаток и «в резерве». Сверяется до и после каждой операции агента. */
async function snap(co: Company) {
  const p = co.partner.partnerId;
  const ledger = (await pg`select kind, qty::int as qty, job_id, note, staff_id from partner_limit_ledger where partner_id = ${p} order by id`)
    .map((r): { kind: string; qty: number; job_id: string | null; note: string | null; staff_id: number | null } =>
      ({ kind: String(r.kind), qty: Number(r.qty), job_id: r.job_id ?? null, note: r.note ?? null, staff_id: r.staff_id == null ? null : Number(r.staff_id) }));
  const outbox = (await pg`select type, job_id from partner_webhook_outbox where partner_id = ${p} order by id`).map((r) => ({ ...r }));
  const v = await L.limit.limitView(p);
  return { ledger, outbox, remaining: v?.remaining, reserved: v?.reserved };
}
const post = async (route: "room-edit" | "opening-edit" | "confirm", id: string, b: Record<string, unknown>) => {
  const mod = route === "room-edit" ? await import("@/app/api/trial/[id]/room-edit/route")
    : route === "opening-edit" ? await import("@/app/api/trial/[id]/opening-edit/route") : await import("@/app/api/trial/[id]/confirm/route");
  const r = await mod.POST(new Request(`http://app/api/trial/${id}/${route}`, { method: "POST", headers: { "content-type": "application/json", cookie, "x-forwarded-for": `10.7.${Math.floor(++ipN / 250)}.${(ipN % 250) + 1}` }, body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
};
const version = async (id: string) => Number((await pg`select bundle_version from trial_jobs where id = ${id}`)[0]!.bundle_version);
const rebuildsOf = async (id: string) => (await pg`select kind, status from trial_rebuilds where job_id = ${id} order by created_at, id`).map((r) => ({ ...r }));
const roomEdit = async (id: string, over: Record<string, unknown> = {}) => post("room-edit", id, { k: KEY, request_id: reqId(), base_version: await version(id), room: "bedroom-1", name: "Спальня 1", w_cm: 460, d_cm: 345, ...over });
const confirm = async (id: string, over: Record<string, unknown> = {}) => post("confirm", id, { k: KEY, request_id: reqId(), base_version: await version(id), rooms_ok: [], ...over });
/** Воркер забирает ждущую пересборку и публикует новую версию данных (или сообщает сбой); возвращает номер версии. */
async function workerPublishes(id: string): Promise<number> {
  const g = (await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner"))!;
  expect(g, "воркер партнёров забрал пересборку").not.toBeNull();
  const out = planBundle(id, ++rev);
  const r = await L.rw.publishRebuild({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, jobId: id }, out, sha(out), DIR, PIN);
  expect(r).toMatchObject({ repeated: false });
  return (r as { version: number }).version;
}

describe.skipIf(!URL)("правка, подтверждение, пересборка и фото не создают второй резерв — №1026 (real postgres)", () => {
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
      rebuild: await import("@/lib/trial/repo-rebuild"),
      photo: await import("@/lib/trial/repo-photo"),
      contracts: await import("@/contracts/trial"),
      lk: await import("@/lib/lk/session"),
    };
    L.acc.resetAuthorColumns();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_workers`;
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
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

  it("приём: один резерв на задание; тот же номер и файл — то же задание, другой файл с тем же номером — отказ; второго резерва нет", async () => {
    const co = await company();
    const a = await accept(co, "lk-1-aaaaaaaa");
    expect(a.r).toMatchObject({ kind: "new", remaining: 4 });
    expect(await snap(co)).toMatchObject({ remaining: 4, reserved: 1 });
    const again = await accept(co, "lk-1-aaaaaaaa");
    expect(again.r).toEqual({ kind: "same", id: a.id });
    expect((await accept(co, "lk-1-aaaaaaaa", "другой файл")).r).toEqual({ kind: "ref_conflict" });
    const s = await snap(co);
    expect(s.ledger.filter((r) => r.kind === "reserve")).toEqual([{ kind: "reserve", qty: -1, job_id: a.id, note: null, staff_id: co.staff }]);
    expect(s).toMatchObject({ remaining: 4, reserved: 1 });
    expect(await pg`select count(*)::int as n from trial_jobs where partner_id = ${co.partner.partnerId}`).toEqual([{ n: 1 }]);
  });

  it("пока задание идёт: «Подтвердить планировку» принимается (пересборка ждёт), журнал, остаток и «в резерве» прежние; повтор — та же пересборка", async () => {
    const co = await company();
    const j = await running(co);
    const base = await snap(co);
    expect(base).toMatchObject({ remaining: 4, reserved: 1 });
    const b = { k: KEY, request_id: reqId(), base_version: 1, rooms_ok: [] };
    const r = await post("confirm", j.id, b);
    expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" } } });
    expect(await post("confirm", j.id, b)).toMatchObject({ status: 202, body: { repeated: true, rebuild: r.body.rebuild } });
    expect(await rebuildsOf(j.id)).toEqual([{ kind: "edit", status: "queued" }]);
    expect(await snap(co)).toEqual(base);
  });

  it("правка комнаты: черновик, правка, повтор, вторая правка после пересборки — журнал прежний, резерв один", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    expect(base.ledger.filter((r) => r.kind === "reserve")).toHaveLength(1);
    expect(await roomEdit(id, { draft: true })).toMatchObject({ status: 200, body: { ok: true, draft: true } });
    const b = { k: KEY, request_id: reqId(), base_version: 1, room: "bedroom-1", name: "Спальня 1", w_cm: 470, d_cm: 350 };
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { ok: true, repeated: false, edit: { status: "queued" } } });
    expect(await post("room-edit", id, b)).toMatchObject({ status: 202, body: { repeated: true } });
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "queued" }]);
    expect(await snap(co)).toEqual(base);
    expect(await workerPublishes(id)).toBeGreaterThan(1);
    expect(await snap(co)).toEqual(base);
    expect(await roomEdit(id, { w_cm: 500, d_cm: 380 })).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
    await workerPublishes(id);
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done" }, { kind: "edit", status: "done" }]);
    expect(await snap(co)).toEqual(base);
  });

  it("окно или дверь: черновик проёма и подтверждение — одна пересборка, журнал прежний", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    const op = { k: KEY, request_id: reqId(), base_version: 1, panel: "p0", draft: true, ops: [{ key: "s0", kind: "door", c: [400, 150], w_cm: 80, removed: true }] };
    expect(await post("opening-edit", id, op)).toMatchObject({ status: 200, body: { ok: true, draft: true } });
    expect(await pg`select count(*)::int as n from trial_opening_edits where job_id = ${id}`).toEqual([{ n: 1 }]);
    expect(await snap(co)).toEqual(base);
    expect(await confirm(id)).toMatchObject({ status: 202, body: { ok: true, confirmed: { openings: 1 } } });
    await workerPublishes(id);
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done" }]);
    expect(await snap(co)).toEqual(base);
  });

  it("«Подтвердить планировку»: два нажатия разом — одна пересборка (второе «занято»), повтор того же — та же, журнал прежний", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    await roomEdit(id, { draft: true });
    const [x, y] = await Promise.all([confirm(id), confirm(id)]);
    expect([x.status, y.status].sort()).toEqual([202, 409]);
    expect([x, y].find((r) => r.status === 409)!.body).toMatchObject({ error: "busy" });
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "queued" }]);
    const rid = ([x, y].find((r) => r.status === 202)!.body.rebuild as { id: string }).id;
    expect(await pg`select request_id from trial_rebuilds where id = ${rid}`).toHaveLength(1);
    expect(await snap(co)).toEqual(base);
    await workerPublishes(id);
    const [row] = await pg`select request_id from trial_rebuilds where id = ${rid}`;
    expect(await post("confirm", id, { k: KEY, request_id: row!.request_id, base_version: 1, rooms_ok: [] })).toMatchObject({ status: 202, body: { repeated: true } });
    expect(await rebuildsOf(id)).toEqual([{ kind: "edit", status: "done" }]);
    expect(await snap(co)).toEqual(base);
  });

  it("«Обустроить»: пересборка ставится и ждёт, второй не бывает, задание остаётся готовым — журнал прежний", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    const ask = async () => L.rebuild.askRebuild(id, { k: KEY, request_id: reqId(), base_version: await version(id), rooms: "all" }, DIR);
    expect(await ask()).toMatchObject({ ok: true, repeated: false, rebuild: { status: "queued" } });
    expect(await rebuildsOf(id)).toEqual([{ kind: "furnish", status: "queued" }]);
    expect(await pg`select status from trial_jobs where id = ${id}`).toEqual([{ status: "done" }]);
    expect(await snap(co)).toEqual(base);
    // воркер партнёров «Обустроить» не берёт (очередь партнёров — только edit/oblast): пересборка ждёт, денег не трогает
    expect(await L.rw.claimRebuild(WORKER, { edit: true }, DIR, "partner")).toBeNull();
    expect(await ask()).toMatchObject({ ok: false });   // вторая, пока первая ждёт, — отказ, а не вторая строка
    expect(await rebuildsOf(id)).toEqual([{ kind: "furnish", status: "queued" }]);
    expect(await snap(co)).toEqual(base);
  });

  it("фото из тура: заказ (платит сервис кадров, не пакет), второй заказ и отказ сервиса — журнал прежний", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    const ask = async (reply: { status: number; body: Record<string, unknown> | null }) =>
      L.photo.askPhoto(id, L.contracts.trialPhotoIn.parse(order()), "10.0.0.7", async () => reply, DIR, process.env);
    expect(await ask({ status: 200, body: { job: "dj-1" } })).toEqual({ ok: true, job: "dj-1" });
    expect(await ask({ status: 200, body: { job: "dj-2" } })).toEqual({ ok: true, job: "dj-2" });
    expect(await ask({ status: 500, body: { code: "draft_failed" } })).toMatchObject({ ok: false });
    expect(await pg`select count(*)::int as n from trial_photos where job_id = ${id}`).toEqual([{ n: 2 }]);
    expect(await snap(co)).toEqual(base);
  });

  it("всё подряд на одном задании, потом повтор приёма: по заданию один резерв и один расчёт, остаток и сообщения партнёру те же", async () => {
    const co = await company();
    const id = await done(co);
    const base = await snap(co);
    expect(base.remaining).toBe(4);
    await roomEdit(id);
    await workerPublishes(id);
    await roomEdit(id, { draft: true, room: "living", name: "Гостиная", w_cm: 450, d_cm: 320 });
    await confirm(id);
    await workerPublishes(id);
    expect(await L.rebuild.askRebuild(id, { k: KEY, request_id: reqId(), base_version: await version(id), rooms: "all" }, DIR)).toMatchObject({ ok: true });
    expect(await L.photo.askPhoto(id, L.contracts.trialPhotoIn.parse(order()), "10.0.0.7", async () => ({ status: 200, body: { job: "dj-9" } }), DIR, process.env)).toMatchObject({ ok: true });
    expect((await accept(co, "lk-1-zzzzzzzz")).r).toMatchObject({ kind: "new" });   // новая отправка — новое задание и ровно один его резерв
    const after = await snap(co);
    expect(after.ledger.slice(0, base.ledger.length)).toEqual(base.ledger);
    const mine = after.ledger.filter((r) => r.job_id === id);
    expect(mine.filter((r) => r.kind === "reserve")).toHaveLength(1);
    expect(mine.filter((r) => r.kind === "charge" || r.kind === "refund").length).toBeLessThanOrEqual(1);
    expect(mine.filter((r) => r.kind === "extend")).toHaveLength(0);
    expect(after.ledger.length).toBe(base.ledger.length + 1);   // прибавился ровно резерв нового задания
    expect(after.outbox.filter((r) => r.job_id === id)).toEqual(base.outbox.filter((r) => r.job_id === id));
  });
});
