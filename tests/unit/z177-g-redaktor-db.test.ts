import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import type { AgentActor } from "@/lib/trial/agent-link";
import type { TourCreds } from "@/lib/trial/buyer-gate";

// Z177 · зона Г на НАСТОЯЩЕЙ Postgres: какие партнёрские задания открыты ручкам /try (канал lk/try — да, api и без канала — нет; выключено — как раньше), ворота покупателя,
// ссылка редактора по сессии (все роли), два маршрута и «без ключа правки не пускает». Колонки миграции А (`source_channel`, `created_by_staff_id`) здесь добавляются сами,
// пока миграция 095 не влита (потом строка `add column if not exists` ничего не делает).
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z177-g-db-${process.pid}`);
const SECRET = Buffer.alloc(32, 7).toString("base64");          // тестовый секрет шифра ключей, не настоящий
let actor: AgentActor | null = null;
vi.mock("@/lib/trial/agent-actor", () => ({ agentActorOfRequest: async () => actor, agentActorOfSession: async () => actor }));

type Lib = {
  open: typeof import("@/lib/trial/open-id");
  lk: typeof import("@/lib/lk/session");
  gate: typeof import("@/lib/trial/buyer-gate");
  link: typeof import("@/lib/trial/agent-link");
  box: typeof import("@/lib/trial/key-box");
  ekey: typeof import("@/lib/trial/edit-key");
  linkRoute: typeof import("@/app/api/trial/[id]/agent-link/route");
  openRoute: typeof import("@/app/try/[id]/open/route");
  confirm: typeof import("@/app/api/trial/[id]/confirm/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
const ids: string[] = [];
const newId = (): string => { const id = `Z177g${String(++n).padStart(4, "0")}${"x".repeat(13)}`; ids.push(id); return id; };

const slots = new Map<string, number>();
/** Настоящий сотрудник компании для «слота» (FK 095: `trial_jobs.created_by_staff_id` → `partner_staff(id)`); один на (компания, слот). Возвращает его id. */
async function st(partner: string, slot: number): Promise<number> {
  const key = `${partner}:${slot}`;
  const have = slots.get(key);
  if (have) return have;
  const [r] = await pg`insert into partner_staff (partner_id, email, role) values (${partner}, ${`slot${++n}-${slot}@z177.test`}, 'admin') returning id`;
  slots.set(key, Number(r!.id));
  return Number(r!.id);
}

type Seed = { legacy?: boolean; channel?: string | null; partner?: string | null; staff?: number | null; status?: string; revoked?: boolean; expired?: boolean; sealed?: boolean };
/** Задание с настоящим ключом правки; возвращает номер и ключ. */
async function job(o: Seed = {}): Promise<{ id: string; key: string }> {
  const id = newId();
  const { key, hash } = L.ekey.newEditKey();
  const enc = o.sealed === false ? null : L.box.sealEditKey(id, key);
  const partner = o.partner === undefined ? "acme" : o.partner;
  const staffId = o.staff === null || partner === null ? null : await st(partner, o.staff ?? 7);          // номер слота → настоящий сотрудник
  await pg`insert into trial_jobs (id, input_mime, input_bytes, status, edit_key_hash, edit_key_enc, partner_id, source_channel, created_by_staff_id, legacy, partner_revoked_at, result_expires_at)
    values (${id}, 'image/png', 2048, ${o.status ?? "done"}, ${hash}, ${enc}, ${partner}, ${o.channel === undefined ? "try" : o.channel}, ${staffId}, ${o.legacy ?? false},
      ${o.revoked ? new Date() : null}, ${o.expired ? new Date(Date.now() - 3600_000) : new Date(Date.now() + 86400_000)})`;
  return { id, key };
}
const as = (partnerId: string, staffId: number | null, role: AgentActor["role"]): AgentActor => ({ partnerId, staffId, role });
const params = (id: string) => ({ params: Promise.resolve({ id }) });
const env = (login: boolean, api = true): void => {
  if (api) process.env.PARTNER_API = "1"; else delete process.env.PARTNER_API;
  if (login) process.env.TRY_LOGIN = "1"; else delete process.env.TRY_LOGIN;
};

describe.skipIf(!URL)("Z177 зона Г: авторизованный редактор (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_KEY_SECRET = SECRET;
    process.env.TRIAL_OWN_KEY = "z177-test-owner-key-" + "0123456789".repeat(3);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    await pg`alter table trial_jobs add column if not exists source_channel text`;
    await pg`alter table trial_jobs add column if not exists created_by_staff_id bigint`;
    await pg`alter table trial_jobs add column if not exists legacy boolean not null default false`;
    await pg`insert into partners (id, name) values ('acme', 'acme'), ('other-co', 'other-co') on conflict do nothing`;
    L = {
      lk: await import("@/lib/lk/session"), open: await import("@/lib/trial/open-id"), gate: await import("@/lib/trial/buyer-gate"), link: await import("@/lib/trial/agent-link"),
      box: await import("@/lib/trial/key-box"), ekey: await import("@/lib/trial/edit-key"),
      linkRoute: await import("@/app/api/trial/[id]/agent-link/route"), openRoute: await import("@/app/try/[id]/open/route"),
      confirm: await import("@/app/api/trial/[id]/confirm/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(() => { actor = null; env(true); });

  afterAll(async () => {
    if (pg && ids.length) await pg`delete from trial_jobs where id = any(${ids})`;
    if (pg) await pg`delete from partner_staff where email like '%@z177.test'`;
    await pg?.end();
    await dbLock?.release();
    delete process.env.DATABASE_URL; delete process.env.PARTNER_API; delete process.env.TRY_LOGIN; delete process.env.TRIAL_KEY_SECRET; delete process.env.TRIAL_OWN_KEY;
  });

  it("openTrialId: TRY_LOGIN выключен — любое партнёрское задание закрыто, как раньше; не партнёрское и мусорный номер — по-старому", async () => {
    env(false);
    for (const channel of ["lk", "try", "api", null]) expect(await L.open.openTrialId((await job({ channel })).id)).toBe(false);
    expect(await L.open.openTrialId((await job({ partner: null, channel: null })).id)).toBe(true);
    expect(await L.open.openTrialId("NoSuchJob0000000000000")).toBe(true);        // «нет такого» отвечает сама ручка
    expect(await L.open.openTrialId("bad id")).toBe(false);
  });
  it("openTrialId: TRY_LOGIN=1 — открыты lk и try; api, legacy и без канала закрыты; PARTNER_API на вход не влияет; оба флага выключены — всё как на origin/main", async () => {
    expect(await L.open.openTrialId((await job({ channel: "lk" })).id)).toBe(true);
    expect(await L.open.openTrialId((await job({ channel: "try" })).id)).toBe(true);
    expect(await L.open.openTrialId((await job({ channel: "api" })).id)).toBe(false);
    expect(await L.open.openTrialId((await job({ channel: null })).id)).toBe(false);
    expect(await L.open.openTrialId((await job({ partner: null, channel: null })).id)).toBe(true);
    expect(await L.open.openTrialId((await job({ channel: "lk", legacy: true })).id)).toBe(false);
    for (const api of [true, false]) {                                  // все сочетания двух флагов: вход решает только TRY_LOGIN
      env(true, api);
      expect(await L.open.openTrialId((await job({ channel: "try" })).id)).toBe(true);
      expect(await L.open.openTrialId((await job({ channel: "api" })).id)).toBe(false);
    }
    env(false, true);
    expect(await L.open.openTrialId((await job({ channel: "try" })).id)).toBe(false);   // только PARTNER_API: партнёрские задания закрыты, как раньше
    env(false, false);
    expect(await L.open.openTrialId((await job({ channel: "api" })).id)).toBe(true);    // оба выключены: ровно origin/main
  });

  it("ворота покупателя: lk/try без подтверждения — закрыты без ключа, ключ агента пускает; api и без канала — открыты сразу; выключено — как раньше", async () => {
    const t = await job({ channel: "try" });
    const api = await job({ channel: "api" });
    const old = await job({ channel: null });
    const NONE: TourCreds = { urlKey: null, cookieKey: null, worker: false };
    const g = (id: string, creds = NONE, page = true) => L.gate.gateCheck({ access: L.gate.tourAccess, creds }, id, page);
    expect((await g(t.id)).open).toBe(false);
    expect((await g(t.id, { ...NONE, urlKey: "x".repeat(22) })).open).toBe(false);
    expect((await g(t.id, { ...NONE, urlKey: t.key })).open).toBe(true);
    expect((await g(api.id)).open).toBe(true);
    expect((await g(old.id)).open).toBe(true);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, progress, status)
      values (${"rb" + t.id.slice(2)}, ${t.id}, 'req-00000001', '[]'::jsonb, 1, 'edit', '{"confirm": true}'::jsonb, 'done')`;
    expect((await g(t.id)).open).toBe(true);                          // подтвердили — открыто покупателю без ключа
    env(false);
    expect((await g((await job({ channel: "try" })).id)).open).toBe(true);   // TRY_LOGIN выключен: как на origin/main (партнёрскому ключа не даём)
  });

  it("agentLinkOf на живой базе: админ, свой агент — ссылка, которая открывает правку; чужой агент, бухгалтер, чужая компания, api, снятое, срок, без шифра — отказ", async () => {
    const mine = await job({ staff: 7 });
    for (const who of [as("acme", await st("acme", 1), "admin"), as("acme", await st("acme", 7), "agent")]) {
      const r = await L.link.agentLinkOf(mine.id, who);
      expect(r).toEqual({ ok: true, url: `/try/${mine.id}?k=${mine.key}` });
    }
    expect(await L.link.agentLinkOf(mine.id, as("acme", await st("acme", 8), "agent"))).toMatchObject({ ok: false, status: 403 });
    expect(await L.link.agentLinkOf(mine.id, as("acme", await st("acme", 9), "accountant"))).toMatchObject({ ok: false, status: 403 });
    expect(await L.link.agentLinkOf(mine.id, as("other-co", await st("other-co", 1), "admin"))).toMatchObject({ ok: false, status: 404 });
    expect(await L.link.agentLinkOf((await job({ channel: "api" })).id, as("acme", await st("acme", 1), "admin"))).toMatchObject({ ok: false, status: 409, error: "not_editable" });
    expect(await L.link.agentLinkOf((await job({ revoked: true })).id, as("acme", await st("acme", 1), "admin"))).toMatchObject({ ok: false, status: 410 });
    expect(await L.link.agentLinkOf((await job({ expired: true })).id, as("acme", await st("acme", 1), "admin"))).toMatchObject({ ok: false, status: 410 });
    expect(await L.link.agentLinkOf((await job({ sealed: false })).id, as("acme", await st("acme", 1), "admin"))).toMatchObject({ ok: false, status: 409, error: "not_saved" });
    expect(await L.link.agentLinkOf(mine.id, as("acme", await st("acme", 1), "admin"), { load: L.link.loadEditJob, openKey: L.box.openEditKey, boxOn: () => false, emit: async () => undefined }))
      .toMatchObject({ ok: false, status: 503, error: "keys_not_configured" });
  });

  it("ссылка не перевыпускает ключ: хэш в базе до и после не меняется, а выданный ключ подходит к хэшу", async () => {
    const j = await job();
    const before = (await pg`select edit_key_hash, edit_key_enc from trial_jobs where id = ${j.id}`)[0]!;
    const r = await L.link.agentLinkOf(j.id, as("acme", await st("acme", 1), "admin"));
    expect(r.ok).toBe(true);
    const after = (await pg`select edit_key_hash, edit_key_enc from trial_jobs where id = ${j.id}`)[0]!;
    expect(after).toEqual(before);
    expect(L.ekey.editKeyMatches(j.key, after.edit_key_hash as string)).toBe(true);
  });

  it("POST /api/trial/<id>/agent-link: выключено 404; без входа 401; вошёл — {ok,url} с no-store; чужой агент 403; ключ только в теле ответа", async () => {
    const j = await job({ staff: 7 });
    const call = () => L.linkRoute.POST(new Request(`http://app/api/trial/${j.id}/agent-link`, { method: "POST" }), params(j.id));
    env(false);
    expect((await call()).status).toBe(404);
    env(true);
    expect((await call()).status).toBe(401);
    actor = as("acme", await st("acme", 7), "agent");
    const ok = await call();
    expect(ok.status).toBe(200);
    expect(ok.headers.get("cache-control")).toContain("no-store");
    expect(await ok.json()).toEqual({ ok: true, url: `/try/${j.id}?k=${j.key}` });
    actor = as("acme", await st("acme", 8), "agent");
    const no = await call();
    expect(no.status).toBe(403);
    expect(JSON.stringify(await no.json())).not.toContain(j.key);
  });

  it("GET /try/<id>/open: без входа 302 на вход с возвратом; вошёл — 302 на ссылку редактора с no-store и no-referrer; чужое — 403/404 без ключа; выключено 404", async () => {
    const j = await job({ staff: 7 });
    const call = (id = j.id) => L.openRoute.GET(new Request(`http://app/try/${id}/open`), params(id));
    const a = await call();
    expect(a.status).toBe(302);
    expect(a.headers.get("location")).toBe(`/lk/vhod?next=${encodeURIComponent(`/try/${j.id}/open`)}`);
    actor = as("acme", await st("acme", 7), "agent");
    const b = await call();
    expect(b.status).toBe(302);
    expect(b.headers.get("location")).toBe(`/try/${j.id}?k=${j.key}`);
    expect(b.headers.get("cache-control")).toContain("no-store");
    expect(b.headers.get("referrer-policy")).toBe("no-referrer");
    actor = as("acme", await st("acme", 8), "agent");
    const c = await call();
    expect(c.status).toBe(403);
    expect(await c.text()).not.toContain(j.key);
    actor = as("other-co", await st("other-co", 1), "admin");
    expect((await call()).status).toBe(404);
    expect((await call("short")).status).toBe(404);
    env(false);
    expect((await call()).status).toBe(404);
  });

  it("права при каждой правке на живой базе: без входа 401; админ компании проходит к проверке ключа (чужой k — 403); бухгалтер 403; чужая компания 404; сотрудник остановлен — всё 403; компания остановлена — GET можно, POST нельзя", async () => {
    const staffOf = async (partner: string, role: "admin" | "accountant", active = true) => {
      const [s] = await pg`insert into partner_staff (partner_id, email, role, active) values (${partner}, ${`s${++n}@z177.test`}, ${role}, ${active}) returning id`;
      return `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
    };
    const t = await job({ channel: "try", staff: 7 });
    const body = JSON.stringify({ k: "x".repeat(22), request_id: "req-00000099", base_version: 1, rooms_ok: [] });
    const post = (cookie: string | null, id = t.id) => L.confirm.POST(new Request(`http://app/api/trial/${id}/confirm`, { method: "POST", body, headers: cookie ? { cookie } : {} }), params(id));
    const edits = async (cookie: string | null, id = t.id) => (await import("@/app/api/trial/[id]/edits/route")).GET(
      new Request(`http://app/api/trial/${id}/edits?k=${t.key}`, { headers: cookie ? { cookie } : {} }), params(id));
    expect((await post(null)).status).toBe(401);
    const admin = await staffOf("acme", "admin");
    expect((await post(admin)).status).toBe(403);                         // право есть, ключ чужой → отказ уже от самой ручки: ключ тоже нужен
    expect(await (await post(admin)).json()).toMatchObject({ error: "forbidden" });
    expect((await post(await staffOf("acme", "accountant"))).status).toBe(403);
    expect((await post(await staffOf("other-co", "admin"))).status).toBe(404);
    expect((await post(await staffOf("acme", "admin", false))).status).toBe(403);
    expect((await edits(await staffOf("acme", "admin", false))).status).toBe(403);   // остановленный сотрудник — ни чтения
    expect((await post(`${L.lk.LK_COOKIE}=1.9999999999999.${"0".repeat(64)}`)).status).toBe(401);   // подделанный cookie
    await pg`update partners set stopped = true where id = 'acme'`;
    try {
      const stopped = await staffOf("acme", "admin");
      expect(await (await post(stopped)).json()).toMatchObject({ error: "company_stopped" });
      expect((await edits(stopped)).status).toBe(200);                          // чтение остановленной компании с верным ключом — можно
      expect((await edits(await staffOf("acme", "admin", false))).status).toBe(403);   // а остановленному сотруднику и с верным ключом — нет
    } finally {
      await pg`update partners set stopped = false where id = 'acme'`;
    }
  });

  it("ручки агента при закрытом входе и для закрытых заданий: api и legacy — 404 даже с верным ключом; TRY_LOGIN выключен — 404 как раньше", async () => {
    const api = await job({ channel: "api" });
    const old = await job({ channel: "lk", legacy: true });
    const t = await job({ channel: "try" });
    const post = (j: { id: string; key: string }) => L.confirm.POST(new Request(`http://app/api/trial/${j.id}/confirm`, { method: "POST",
      body: JSON.stringify({ k: j.key, request_id: "req-00000098", base_version: 1, rooms_ok: [] }) }), params(j.id));
    expect((await post(api)).status).toBe(404);
    expect((await post(old)).status).toBe(404);
    env(false);
    expect((await post(t)).status).toBe(404);
  });

  it("вид, result, photos, sluzhebny: агент (с ключом) — только по сессии кабинета; покупатель по ссылке без ключа — как раньше (ворота подтверждения); TRY_LOGIN выключен — как было", async () => {
    const [s] = await pg`insert into partner_staff (partner_id, email, role) values ('acme', ${`v${++n}@z177.test`}, 'admin') returning id`;
    const cookie = `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
    const [o] = await pg`insert into partner_staff (partner_id, email, role) values ('other-co', ${`v${++n}@z177.test`}, 'admin') returning id`;
    const alien = `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(o!.id), Date.now())!}`;
    const t = await job({ channel: "try" });
    const get = async (route: "view" | "result" | "photos" | "sluzhebny", o: { cookie?: string; k?: string | null; id?: string } = {}) => {
      const id = o.id ?? t.id;
      const sub = route === "view" ? "" : `/${route}`;
      const q = o.k === null ? "" : `?k=${o.k ?? t.key}`;
      const mod = route === "view" ? await import("@/app/api/trial/[id]/route") : route === "result" ? await import("@/app/api/trial/[id]/result/route")
        : route === "photos" ? await import("@/app/api/trial/[id]/photos/route") : await import("@/app/api/trial/[id]/sluzhebny/route");
      return mod.GET(new Request(`http://app/api/trial/${id}${sub}${q}`, { headers: o.cookie ? { cookie: o.cookie, "x-forwarded-for": "10.7.7.7" } : { "x-forwarded-for": "10.7.7.7" } }), params(id));
    };
    // вид и служебный режим — без входа 401 всегда (даже без ключа в адресе); чужая компания — 404
    expect((await get("view", { k: null })).status).toBe(401);
    expect((await get("view")).status).toBe(401);
    expect((await get("sluzhebny")).status).toBe(401);
    expect((await get("view", { cookie: alien })).status).toBe(404);
    expect([401, 403, 404]).not.toContain((await get("view", { cookie })).status);        // свой админ с входом — дальше отвечает сама ручка
    // result и photos: с ключом агента — по сессии
    for (const route of ["result", "photos"] as const) {
      expect((await get(route)).status).toBe(401);
      expect((await get(route, { cookie: alien })).status).toBe(404);
      expect((await get(route, { cookie, k: "x".repeat(22) })).status).not.toBe(401);       // вход есть: ключ тут не проверяется, отвечает ворота/ручка
    }
    // покупатель: без ключа и без входа — ворота подтверждения; до подтверждения закрыто, после — открыто
    const before = await get("photos", { k: null });
    expect(before.status).toBe(403);
    expect(await before.json()).toMatchObject({ error: "not_active" });
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, progress, status)
      values (${"pb" + t.id.slice(2)}, ${t.id}, 'req-00000077', '[]'::jsonb, 1, 'edit', '{"confirm": true}'::jsonb, 'done')`;
    expect([401, 403]).not.toContain((await get("photos", { k: null })).status);
    // выключено — как было: партнёрское задание закрыто для всех этих ручек
    env(false);
    for (const route of ["view", "result", "sluzhebny"] as const) expect((await get(route, { cookie })).status).toBe(404);
    expect((await get("photos", { cookie })).status).toBe(200);                                 // DEF-2812-005: живой тур партнёра отвечает /photos как покупателю (кадры без причин)
  });

  it("DEF-2812-005: /photos живого тура партнёра с каналом api (/try его не открывает) — 200 без причин «фото нет»; снятый и просроченный — 404; обычный /try прежний", async () => {
    const photos = async (id: string, k = "") => (await import("@/app/api/trial/[id]/photos/route")).GET(new Request(`http://app/api/trial/${id}/photos${k}`, { headers: { "x-forwarded-for": "10.8.8.8" } }), params(id));
    for (const login of [false, true]) {
      env(login);
      const live = await job({ channel: "api" });
      const r = await photos(live.id);
      expect(r.status).toBe(200);
      expect(await r.json()).toMatchObject({ ok: true, shots: [], pending: 0, status: null });
      expect((await photos((await job({ channel: "api", revoked: true })).id)).status).toBe(404);
      expect((await photos((await job({ channel: "api", expired: true })).id)).status).toBe(404);
      expect((await photos((await job({ channel: "api", status: "queued" })).id)).status).toBe(404);
    }
    env(false, false);                                                                         // всё выключено — обычное задание, ворота подтверждения как раньше
    const plain = await photos((await job({ partner: null, channel: null })).id);
    expect(plain.status).toBe(403);
    expect(await plain.json()).toMatchObject({ error: "not_active" });
  });
});
