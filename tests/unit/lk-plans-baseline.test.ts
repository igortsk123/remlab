// Z3022 (план Астры О8, №109): «снимок» функций экрана «Задания» кабинета партнёра — загрузка, поиск, результат, продление, доступные действия.
// Тест ничего не меняет в коде: он фиксирует то, что экран и его ручки делают СЕЙЧАС, чтобы перенос страницы (О8) не потерял функцию.
// Без базы: база, права и вход подменены (`vi.mock`), SQL списка читаем текстом (`PgDialect`). Чистые функции экрана — в `lk-partner-plans.test.ts` и
// `lk-plans-actions.test.ts`; здесь — ручки `/api/lk/plans/*` и сборка списка (`lib/lk/plans.ts`). Настоящая Postgres — `lk-partner-plans-db.test.ts`.

import { beforeEach, describe, expect, it, vi } from "vitest";
import { PgDialect } from "drizzle-orm/pg-core";
import type { SQL } from "drizzle-orm";

const h = vi.hoisted(() => ({
  rows: vi.fn(),
  tryLogin: false,
  txQueue: [] as unknown[][],
  txSql: [] as string[],
  requirePerm: vi.fn(),
  actorFromRequest: vi.fn(),
  companyOf: vi.fn(),
  jobAccess: vi.fn(),
  cabinetVector: vi.fn(),
  prinyat: vi.fn(),
  extendTour: vi.fn(),
}));

vi.mock("@/lib/db", () => ({
  db: () => ({
    transaction: async (fn: (tx: unknown) => Promise<unknown>) =>
      fn({ execute: async (q: SQL) => { h.txSql.push(new PgDialect().sqlToQuery(q).sql); return h.txQueue.shift() ?? []; } }),
  }),
}));
vi.mock("@/lib/trial/sql", () => ({ rows: h.rows, iso: (c: unknown) => c }));
vi.mock("@/lib/partner-api/limit", async () => {
  const { sql } = await import("drizzle-orm");
  return { NACHISLENO: sql.raw("(NACH)"), extendTour: h.extendTour };
});
vi.mock("@/lib/trial/buyer-gate", async () => ({ CONFIRMED_SQL: (await import("drizzle-orm")).sql.raw("(CONF)") }));
vi.mock("@/lib/partner-api/switch", () => ({ tryLoginOn: () => h.tryLogin }));
vi.mock("@/lib/access/guard", () => ({ requirePerm: h.requirePerm }));
vi.mock("@/lib/access/actor", () => ({ actorFromRequest: h.actorFromRequest, companyOf: h.companyOf }));
vi.mock("@/lib/access/jobs", async () => {
  const scope = (await import("drizzle-orm")).sql.raw("(SCOPE)");
  return { jobAccess: h.jobAccess, jobScopeSql: () => scope };
});
vi.mock("@/lib/lk/vector", () => ({ cabinetVector: h.cabinetVector }));
vi.mock("@/lib/partner-api/prinyat", () => ({ prinyatZadanie: h.prinyat }));

import { permsOf, type ActorLite } from "@/lib/access/roles";
import { listPlans, type PlanItem } from "@/lib/lk/plans";
import { FILTERS, FILTER_LABEL, PER_PAGE, canUploadHere, rowActions, type PlanFilter, type PlansQuery } from "@/lib/lk/plans-view";
import { GET as listGet, POST as uploadPost } from "@/app/api/lk/plans/route";
import { DELETE as revoke, PATCH as rename } from "@/app/api/lk/plans/[id]/route";
import { POST as extend } from "@/app/api/lk/plans/[id]/extend/route";
import { GET as vector } from "@/app/api/lk/plans/[id]/vector/route";

const ID = "abcdefghijklmnopqrstuv";   // 22 знака — формат `TOKEN_RE`
const P = "partner-1";
const ctx = { params: Promise.resolve({ id: ID }) };
const url = (path: string): string => `https://remont-lab.online${path}`;
const dialect = new PgDialect();
type Asked = { text: string; params: unknown[] };
const asked: Asked[] = [];
const actor = (role: string, extra: Record<string, unknown> = {}) => ({ role, staffId: 7, partnerId: P, readOnly: false, partner: { mode: "live" }, ...extra });
const lite = (role: ActorLite["role"], extra: Partial<ActorLite> = {}): ActorLite => ({ role, staffId: 7, canTry: true, canApi: false, readOnly: false, ...extra });

type Raw = Record<string, unknown>;
const raw = (status: string, extra: Raw = {}): Raw => ({
  id: ID, label: null, ref: "ref-1", created_at: "2026-12-01T10:00:00.000Z", status, until: null, days_left: null, legacy: false,
  channel: "lk", staff_name: null, staff_phone: null, staff_id: null, confirmed: false, ...extra,
});

/** База списка: считает, сколько заданий всего (`n`), что в списке (`list`), числа по чипам и состояние пакета (`ledger`). */
function feed(o: { n?: number; list?: Raw[]; counts?: Record<PlanFilter, number>; ledger?: { remaining: number; total: number } }): void {
  h.rows.mockImplementation(async (q: SQL) => {
    const c = dialect.sqlToQuery(q);
    asked.push({ text: c.sql, params: c.params });
    if (c.sql.includes("count(*)::int as n")) return [{ n: o.n ?? 0 }];
    if (c.sql.includes("partner_limit_ledger")) return [o.ledger ?? { remaining: 0, total: 0 }];
    if (c.sql.includes(`as "all"`)) return [o.counts ?? { all: 0, done: 0, busy: 0, failed: 0, expired: 0 }];
    return o.list ?? [];
  });
}
const q = (extra: Partial<PlansQuery> = {}): PlansQuery => ({ filter: "all", q: "", page: 1, ...extra });
const listSql = (): Asked => asked.find((a) => a.text.includes("order by j.created_at desc")) as Asked;

beforeEach(() => {
  vi.clearAllMocks();
  asked.length = 0;
  h.tryLogin = false;
  h.txQueue = [];
  h.txSql = [];
  feed({});
});

describe("Загрузка планировки (POST /api/lk/plans)", () => {
  const post = (): Request => new Request(url("/api/lk/plans"), { method: "POST" });

  it("ручка просит право plans.create.lk и частоту 30 за 10 минут; отказ ворот отдаётся как есть", async () => {
    const denied = Response.json({ error: "forbidden_perm" }, { status: 403 });
    h.requirePerm.mockResolvedValue(denied);
    expect(await uploadPost(post())).toBe(denied);
    expect(h.requirePerm.mock.calls[0]?.[1]).toBe("plans.create.lk");
    expect(h.requirePerm.mock.calls[0]?.[2]).toEqual({ rate: ["lk-plan-upload", 30] });
    expect(h.prinyat).not.toHaveBeenCalled();
  });

  it("принято: 201, номер, короткий номер, «в очереди»; администратору — остаток числом, агенту — только «можно / нельзя»", async () => {
    h.prinyat.mockResolvedValue({ kind: "new", id: ID, remaining: 7 });
    h.requirePerm.mockResolvedValue(actor("admin"));
    const a = await uploadPost(post());
    expect(a.status).toBe(201);
    expect(a.headers.get("Cache-Control")).toBe("no-store");
    expect(await a.json()).toEqual({ id: ID, short: "abcdef", status: "queued", remaining: 7 });
    h.requirePerm.mockResolvedValue(actor("agent"));
    expect(await (await uploadPost(post())).json()).toEqual({ id: ID, short: "abcdef", status: "queued", remaining: null, available: true });
    h.prinyat.mockResolvedValue({ kind: "new", id: ID, remaining: 0 });
    expect((await (await uploadPost(post())).json()).available).toBe(false);
  });

  it("автор задания — вошедший сотрудник, канал «lk», ключа API нет; повтор той же отправки — 200 без остатка", async () => {
    h.requirePerm.mockResolvedValue(actor("admin"));
    h.prinyat.mockResolvedValue({ kind: "same", id: ID });
    const r = await uploadPost(post());
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ id: ID, short: "abcdef", status: "queued", remaining: null });
    expect(h.prinyat.mock.calls[0]?.[1]).toMatchObject({ author: { staffId: 7, channel: "lk", keyId: null } });
  });

  it("плохой файл — код и слово приёма; отказы приёма — свои коды (402 пакет кончился, 403 остановлена, 409, 429, 503)", async () => {
    h.requirePerm.mockResolvedValue(actor("admin"));
    h.prinyat.mockResolvedValue({ kind: "bad_file", status: 415, error: "unsupported_type" });
    const bad = await uploadPost(post());
    expect([bad.status, await bad.json()]).toEqual([415, { error: "unsupported_type" }]);
    const table: Array<[Record<string, unknown>, number, string, string | null]> = [
      [{ why: "limit_exhausted" }, 402, "limit_exhausted", null],
      [{ why: "stopped" }, 403, "company_stopped", null],
      [{ why: "busy" }, 503, "busy", "120"],
      [{ why: "queue_full", retryAfter: 30 }, 429, "queue_full", "30"],
      [{ why: "too_many_uploads", retryAfter: 45 }, 429, "too_many_uploads", "45"],
      [{ why: "keys_not_configured" }, 503, "keys_not_configured", null],
      [{ why: "not_migrated" }, 503, "not_migrated", null],
      [{ why: "ref_conflict" }, 409, "ref_conflict", null],
      [{ why: "что-то новое" }, 500, "internal", null],
    ];
    for (const [refuse, status, error, retry] of table) {
      h.prinyat.mockResolvedValue({ kind: "refuse", ...refuse });
      const r = await uploadPost(post());
      expect([r.status, (await r.json()).error, r.headers.get("Retry-After")]).toEqual([status, error, retry]);
    }
  });
});

describe("Список заданий и поиск (GET /api/lk/plans, listPlans)", () => {
  it("без входа — 401; вошедшему (в том числе остановленной компании) — список его компании с областью видимости", async () => {
    h.actorFromRequest.mockResolvedValue(null);
    expect((await listGet(new Request(url("/api/lk/plans")))).status).toBe(401);
    h.actorFromRequest.mockResolvedValue(actor("admin", { readOnly: true }));
    expect((await listGet(new Request(url("/api/lk/plans")))).status).toBe(200);
    h.actorFromRequest.mockResolvedValue(actor("admin"));
    feed({ n: 1, list: [raw("done")] });
    const ok = await listGet(new Request(url("/api/lk/plans?status=done&q=ref")));
    expect(ok.status).toBe(200);
    expect(ok.headers.get("Cache-Control")).toBe("no-store");
    expect(listSql().text).toContain("(SCOPE)");
    expect(listSql().text).toContain("j.partner_id = $");
  });

  it("чипы: «Все, Готово, В работе, Ошибка, Истёк срок» именно в таком порядке; по 20 на страницу", () => {
    expect(FILTERS).toEqual(["all", "done", "busy", "failed", "expired"]);
    expect(FILTERS.map((f) => FILTER_LABEL[f])).toEqual(["Все", "Готово", "В работе", "Ошибка", "Истёк срок"]);
    expect(PER_PAGE).toBe(20);
  });

  it("поиск: начало нашего номера или кусок «Вашего номера» без учёта регистра; число на чипах считается без поиска", async () => {
    await listPlans(P, q({ q: "AbC" }));
    const l = listSql();
    expect(l.text).toContain("starts_with(j.id, $");
    expect(l.text).toContain("position(lower($");
    expect(l.text).toContain("coalesce(j.partner_label, '')");
    expect(l.text).toContain("coalesce(j.partner_ref, '')");
    expect(l.params.filter((p) => p === "AbC")).toHaveLength(2);
    const chips = asked.find((a) => a.text.includes(`as "all"`)) as Asked;
    expect(chips.text).not.toContain("starts_with");
    expect(chips.params).toContain(P);
  });

  it("фильтры задают отбор: Готово — только готовые, В работе — очередь и работа, Ошибка, Истёк срок; «Все» — без отбора по статусу", async () => {
    const want: Record<PlanFilter, string | null> = {
      all: null,
      done: ") = 'done'",
      busy: "j.status in ('queued', 'running') and j.partner_revoked_at is null",
      failed: "j.status = 'failed' and j.partner_revoked_at is null",
      expired: ") = 'expired'",
    };
    for (const f of FILTERS) {
      asked.length = 0;
      await listPlans(P, q({ filter: f }));
      const count = asked.find((a) => a.text.includes("count(*)::int as n")) as Asked;
      const tail = count.text.split(" where ")[1] ?? "";
      if (want[f] === null) expect(tail).not.toMatch(/'done'|'expired'|'queued'|'failed'/);
      else expect(tail).toContain(want[f] as string);
    }
  });

  it("статус на экране: «снято» партнёром и «срок вышел» — отдельные от статуса задания", async () => {
    await listPlans(P, q());
    const t = listSql().text;
    expect(t).toContain("when j.partner_revoked_at is not null then 'revoked'");
    expect(t).toContain("j.status = 'done' and j.result_expires_at < now() then 'expired'");
  });

  it("страницы: число страниц по 20, слишком большая страница сжимается до последней, сдвиг и размер в запросе", async () => {
    feed({ n: 45, list: [raw("done")] });
    const r = await listPlans(P, q({ page: 9 }));
    expect([r.total, r.pages, r.page]).toEqual([45, 3, 3]);
    expect(listSql().params.slice(-2)).toEqual([20, 40]);
    feed({ n: 0 });
    const e = await listPlans(P, q());
    expect([e.total, e.pages, e.page, e.items]).toEqual([0, 1, 1, []]);
  });

  it("область видимости (агент — только своё) входит и в список, и в счёт, и в числа чипов", async () => {
    const { sql } = await import("drizzle-orm");
    await listPlans(P, q(), false, "", sql.raw("(MINE)"));
    expect(asked.filter((a) => a.text.includes("(MINE)"))).toHaveLength(3);
    expect(asked.filter((a) => a.text.includes("partner_limit_ledger") && a.text.includes("(MINE)"))).toHaveLength(0);
  });
});

describe("Результат: что видно у строки списка", () => {
  const one = async (status: string, readOnly = false, extra: Raw = {}): Promise<PlanItem> => {
    feed({ n: 1, list: [raw(status, extra)] });
    return (await listPlans(P, q(), readOnly, "https://remont-lab.online")).items[0] as PlanItem;
  };

  it("готовое можно снять, продлить и открыть чертёж; остальные статусы — только смотреть список", async () => {
    const done = await one("done", false, { days_left: 28 });
    expect([done.canRevoke, done.canExtend, done.canVector, done.daysLeft]).toEqual([true, true, true, 28]);
    for (const s of ["running", "queued", "failed", "expired", "revoked"]) {
      const it = await one(s);
      expect([s, it.canRevoke, it.canExtend, it.canVector]).toEqual([s, false, false, false]);
    }
  });

  it("остановленная компания: готовое смотрят и скачивают чертёж, но снять и продлить нельзя; пакет не «исчерпан»", async () => {
    const it = await one("done", true);
    expect([it.canRevoke, it.canExtend, it.canVector]).toEqual([false, false, true]);
    feed({ n: 0, ledger: { remaining: 0, total: 5 } });
    const r = await listPlans(P, q(), true);
    expect([r.readOnly, r.exhausted]).toEqual([true, false]);
  });

  it("«Ваш номер»: свой текст, иначе номер из API; наш короткий номер — первые 6 знаков; срок тура и автор", async () => {
    const mine = await one("done", false, { label: "Квартира 12", ref: "api-77", until: "2027-12-01T00:00:00.000Z", staff_id: "7", staff_name: "Иван" });
    expect([mine.yourNumber, mine.label, mine.short, mine.tourUntil, mine.authorName]).toEqual(["Квартира 12", "Квартира 12", "abcdef", "2027-12-01T00:00:00.000Z", "Иван"]);
    const api = await one("done", false, { label: null, ref: "api-77", channel: "api" });
    expect([api.yourNumber, api.label, api.authorName, api.channel]).toEqual(["api-77", null, "Ключ компании", "api"]);
  });

  it("пакет: «исчерпан» — когда пополнение было, а остаток кончился; остаток не уходит в минус", async () => {
    feed({ ledger: { remaining: 0, total: 10 } });
    expect(await listPlans(P, q())).toMatchObject({ exhausted: true, remaining: 0 });
    feed({ ledger: { remaining: -2, total: 10 } });
    expect(await listPlans(P, q())).toMatchObject({ exhausted: true, remaining: 0 });
    feed({ ledger: { remaining: 3, total: 10 } });
    expect(await listPlans(P, q())).toMatchObject({ exhausted: false, remaining: 3 });
    feed({ ledger: { remaining: 0, total: 0 } });
    expect((await listPlans(P, q())).exhausted).toBe(false);
  });

  it("ссылка покупателя: без входа по коду открыта у готового сразу; с входом у канала кабинета ждёт «Подтвердить планировку»", async () => {
    const open = await one("done");
    expect([open.buyerUrl, open.buyerWaits]).toEqual([`https://remont-lab.online/try/${ID}/tour?quiz=1`, false]);
    expect((await one("running")).buyerUrl).toBeNull();
    h.tryLogin = true;
    const waits = await one("done", false, { channel: "lk", confirmed: false });
    expect([waits.buyerUrl, waits.buyerWaits]).toEqual([null, true]);
    expect((await one("done", false, { channel: "lk", confirmed: true })).buyerUrl).toBe(`https://remont-lab.online/try/${ID}/tour?quiz=1`);
    expect((await one("done", false, { channel: "api" })).buyerWaits).toBe(false);
    feed({ n: 1, list: [raw("done", { confirmed: true })] });
    expect((await listPlans(P, q(), false, "")).items[0]?.buyerUrl).toBeNull();   // адреса сайта нет — ссылки нет
  });
});

describe("Результат: чертёж (GET /api/lk/plans/<id>/vector)", () => {
  const get = (query = ""): Promise<Response> => vector(new Request(url(`/api/lk/plans/${ID}/vector${query}`)), ctx);
  const ready = { json: { walls: [1, 2] }, svg: "<svg/>" };

  it("без входа — 401; чужой формат — 400; плохой номер — 404; нет доступа — его код; неготовое — 409; сбой — 500", async () => {
    h.actorFromRequest.mockResolvedValue(null);
    expect((await get()).status).toBe(401);
    h.actorFromRequest.mockResolvedValue(actor("admin"));
    expect([(await get("?format=pdf")).status, (await (await get("?format=pdf")).json()).error]).toEqual([400, "bad_format"]);
    const badId = await vector(new Request(url("/api/lk/plans/x/vector")), { params: Promise.resolve({ id: "x" }) });
    expect(badId.status).toBe(404);
    h.jobAccess.mockResolvedValue({ ok: false, status: 403, error: "forbidden_perm" });
    expect([(await get()).status, (await (await get()).json()).error]).toEqual([403, "forbidden_perm"]);
    h.jobAccess.mockResolvedValue({ ok: true });
    for (const [res, status, error] of [["not_found", 404, "not_found"], ["not_ready", 409, "not_ready"], ["broken", 500, "internal"]] as const) {
      h.cabinetVector.mockResolvedValue(res);
      const r = await get();
      expect([r.status, (await r.json()).error]).toEqual([status, error]);
    }
    expect(h.jobAccess.mock.calls[0]?.[2]).toBe("view");
  });

  it("картинка по умолчанию: svg, закрытая политика, «открыть»; download=1 — файлом plan-<номер>.svg", async () => {
    h.actorFromRequest.mockResolvedValue(actor("admin"));
    h.jobAccess.mockResolvedValue({ ok: true });
    h.cabinetVector.mockResolvedValue(ready);
    const r = await get();
    expect(h.cabinetVector).toHaveBeenCalledWith(P, ID);
    expect(await r.text()).toBe("<svg/>");
    expect(r.headers.get("Content-Type")).toBe("image/svg+xml; charset=utf-8");
    expect(r.headers.get("Content-Security-Policy")).toBe("default-src 'none'; style-src 'unsafe-inline'");
    expect(r.headers.get("Content-Disposition")).toBe(`inline; filename="plan-${ID}.svg"`);
    expect(r.headers.get("Cache-Control")).toBe("no-store");
    expect((await get("?download=1")).headers.get("Content-Disposition")).toBe(`attachment; filename="plan-${ID}.svg"`);
  });

  it("json: те же данные, что у API партнёров; имя файла plan-<номер>.json", async () => {
    h.actorFromRequest.mockResolvedValue(actor("admin"));
    h.jobAccess.mockResolvedValue({ ok: true });
    h.cabinetVector.mockResolvedValue(ready);
    const r = await get("?format=json&download=1");
    expect(r.headers.get("Content-Type")).toBe("application/json; charset=utf-8");
    expect(r.headers.get("Content-Disposition")).toBe(`attachment; filename="plan-${ID}.json"`);
    expect(await r.json()).toEqual(ready.json);
  });
});

describe("Продление тура (POST /api/lk/plans/<id>/extend)", () => {
  const until = "2027-03-01T12:00:00.000Z";
  const post = (body: unknown, raw = false): Request => new Request(url(`/api/lk/plans/${ID}/extend`), { method: "POST", body: raw ? (body as string) : JSON.stringify(body) });

  it("право plans.extend и частота 20 за 10 минут; отказ ворот — как есть; ничего не списано", async () => {
    const denied = Response.json({ error: "forbidden_perm" }, { status: 403 });
    h.requirePerm.mockResolvedValue(denied);
    expect(await extend(post({ expiresAt: until }), ctx)).toBe(denied);
    expect(h.requirePerm.mock.calls[0]?.[1]).toBe("plans.extend");
    expect(h.requirePerm.mock.calls[0]?.[2]).toEqual({ rate: ["lk-plan-extend", 20] });
    expect(h.extendTour).not.toHaveBeenCalled();
  });

  it("без срока, с кривым сроком или не JSON — 400 и ничего не списано; плохой номер — 404", async () => {
    h.requirePerm.mockResolvedValue(actor("admin"));
    for (const bad of [{}, { expiresAt: "завтра" }, { expiresAt: 5 }, null]) expect((await extend(post(bad), ctx)).status).toBe(400);
    expect((await extend(post("{не json", true), ctx)).status).toBe(400);
    const r = await extend(post({ expiresAt: until }), { params: Promise.resolve({ id: "x" }) });
    expect(r.status).toBe(404);
    expect(h.extendTour).not.toHaveBeenCalled();
  });

  it("срок, который человек видел на экране, уходит на списание как есть (ISO), с номером сотрудника; успех — новый срок и остаток", async () => {
    h.requirePerm.mockResolvedValue(actor("admin"));
    h.extendTour.mockResolvedValue({ ok: true, expiresAt: "2028-03-01T12:00:00.000Z", remaining: 4 });
    const r = await extend(post({ expiresAt: "2027-03-01T15:00:00+03:00" }), ctx);
    expect(h.extendTour).toHaveBeenCalledWith(P, ID, until, undefined, 7);
    expect([r.status, await r.json()]).toEqual([200, { ok: true, expiresAt: "2028-03-01T12:00:00.000Z", remaining: 4 }]);
  });

  it("отказы списания: нет такого 404, не готово и срок уже другой 409 (не списано), пакет кончился 402, нет колонки 503, остановлена 403", async () => {
    h.requirePerm.mockResolvedValue(actor("admin"));
    const table: Array<[string, number]> = [["not_found", 404], ["not_done", 409], ["changed", 409], ["limit_exhausted", 402], ["not_migrated", 503], ["stopped", 403]];
    for (const [error, status] of table) {
      h.extendTour.mockResolvedValue({ ok: false, error });
      const r = await extend(post({ expiresAt: until }), ctx);
      expect([error, r.status]).toEqual([error, status]);
      expect((await r.json()).error).toBe(error === "stopped" ? "company_stopped" : error);
    }
  });
});

describe("Доступные действия: «Ваш номер» (PATCH) и «Снять публикацию» (DELETE)", () => {
  const patch = (body: unknown): Request => new Request(url(`/api/lk/plans/${ID}`), { method: "PATCH", body: typeof body === "string" ? body : JSON.stringify(body) });
  const del = (): Request => new Request(url(`/api/lk/plans/${ID}`), { method: "DELETE" });
  const allow = (): void => { h.requirePerm.mockResolvedValue(actor("admin")); h.jobAccess.mockResolvedValue({ ok: true }); };

  it("кривой «Ваш номер» (не строка, длиннее 64, знаки < >, не JSON) — 400 bad_label до проверки прав и без счёта попыток", async () => {
    for (const label of [5, "x".repeat(65), "<b>", "a\u0007b"]) expect((await rename(patch({ label }), ctx)).status).toBe(400);
    expect((await rename(patch("{не json"), ctx)).status).toBe(400);
    expect((await (await rename(patch({}), ctx)).json()).error).toBe("bad_label");
    expect(h.requirePerm).not.toHaveBeenCalled();
  });

  it("правка номера: право plans.edit, 60 за 10 минут, доступ к ЭТОМУ заданию на правку; пусто — вернуть номер из API", async () => {
    allow();
    h.rows.mockResolvedValue([{ id: ID }]);
    const ok = await rename(patch({ label: "  Мой   дом " }), ctx);
    expect([ok.status, await ok.json()]).toEqual([200, { ok: true, label: "Мой дом" }]);
    expect(h.requirePerm.mock.calls[0]?.[1]).toBe("plans.edit");
    expect(h.requirePerm.mock.calls[0]?.[2]).toEqual({ rate: ["lk-plan-label", 60] });
    expect(h.jobAccess.mock.calls[0]?.slice(1)).toEqual([ID, "edit"]);
    const upd = dialect.sqlToQuery(h.rows.mock.calls[0]?.[0] as SQL);
    expect(upd.params).toEqual(["Мой дом", ID, P]);
    expect(upd.sql).toContain("where id = $2 and partner_id = $3");
    expect(await (await rename(patch({ label: "   " }), ctx)).json()).toEqual({ ok: true, label: null });
    expect(await (await rename(patch({ label: null }), ctx)).json()).toEqual({ ok: true, label: null });
  });

  it("правка номера: чужое или несуществующее — 404; доступа нет — его код (остановленная 403, агенту чужое 403)", async () => {
    allow();
    h.rows.mockResolvedValue([]);
    expect((await rename(patch({ label: "а" }), ctx)).status).toBe(404);
    h.jobAccess.mockResolvedValue({ ok: false, status: 403, error: "company_stopped" });
    const r = await rename(patch({ label: "а" }), ctx);
    expect([r.status, (await r.json()).error]).toEqual([403, "company_stopped"]);
    const gate = Response.json({ error: "unauthorized" }, { status: 401 });
    h.requirePerm.mockResolvedValue(gate);
    expect(await rename(patch({ label: "а" }), ctx)).toBe(gate);
  });

  it("снять: право plans.revoke, 20 за 10 минут; нет такого — 404; не готовое или уже снятое — 409 не тронуто", async () => {
    allow();
    h.txQueue = [[]];
    expect((await revoke(del(), ctx)).status).toBe(404);
    expect(h.requirePerm.mock.calls[0]?.[1]).toBe("plans.revoke");
    expect(h.requirePerm.mock.calls[0]?.[2]).toEqual({ rate: ["lk-plan-revoke", 20] });
    for (const row of [{ status: "queued", revoked: false }, { status: "failed", revoked: false }, { status: "expired", revoked: true }, { status: "done", revoked: true }]) {
      h.txQueue = [[row]];
      h.txSql = [];
      const r = await revoke(del(), ctx);
      expect([row.status, r.status, (await r.json()).error]).toEqual([row.status, 409, "not_done"]);
      expect(h.txSql).toHaveLength(1);   // только чтение, без записи
    }
  });

  it("снять готовое: результат и тур закрываются сразу, строка остаётся «Снято», лимит не возвращается", async () => {
    allow();
    h.txQueue = [[{ status: "done", revoked: false }], []];
    const r = await revoke(del(), ctx);
    expect([r.status, await r.json()]).toEqual([200, { ok: true }]);
    expect(h.txSql).toHaveLength(2);
    const [read, write] = h.txSql as [string, string];
    expect(read).toContain("for update");
    for (const part of ["status = 'expired'", "result = null", "partner_revoked_at = now()", "result_expires_at = now()", "listing_text = null"]) expect(write).toContain(part);
    expect(write).not.toContain("partner_limit_ledger");
    expect(h.extendTour).not.toHaveBeenCalled();
  });
});

describe("Доступные действия по ролям (кнопки строки, «Загрузить планировку»)", () => {
  const done = { status: "done" as const, canExtend: true, canRevoke: true };

  it("права ролей: администратор — всё, бухгалтер — смотрит все, агент — своё и правит своё", () => {
    const admin = permsOf(lite("admin"));
    for (const p of ["plans.view.all", "plans.create.lk", "plans.edit", "plans.extend", "plans.revoke"] as const) expect(admin).toContain(p);
    const acc = permsOf(lite("accountant"));
    expect(acc).toContain("plans.view.all");
    for (const p of ["plans.create.lk", "plans.edit", "plans.extend", "plans.revoke"] as const) expect(acc).not.toContain(p);
    const agent = permsOf(lite("agent"));
    for (const p of ["plans.view.own", "plans.edit", "plans.create.lk"] as const) expect(agent).toContain(p);
    for (const p of ["plans.view.all", "plans.extend", "plans.revoke"] as const) expect(agent).not.toContain(p);
  });

  it("таблица «роль × состояние»: редактор, подпись, продлить, снять; остановленная компания — ничего", () => {
    const row = (role: ActorLite["role"], ro = false, p: Partial<Omit<typeof done, "status">> & { status?: PlanItem["status"]; legacy?: boolean } = {}) =>
      rowActions(permsOf(lite(role)), { ...done, ...p }, ro);
    expect(row("admin")).toEqual({ editor: true, label: true, extend: true, revoke: true });
    expect(row("accountant")).toEqual({ editor: false, label: false, extend: false, revoke: false });
    expect(row("agent")).toEqual({ editor: true, label: true, extend: false, revoke: false });
    expect(row("admin", false, { status: "running", canExtend: false, canRevoke: false })).toEqual({ editor: false, label: true, extend: false, revoke: false });
    expect(row("admin", false, { canExtend: false })).toMatchObject({ extend: false, revoke: true });
    expect(row("admin", true, { canExtend: false, canRevoke: false })).toEqual({ editor: false, label: false, extend: false, revoke: false });
    expect(row("agent", false, { legacy: true }).editor).toBe(false);
    expect(row("admin", false, { legacy: true }).editor).toBe(true);
  });

  it("«Загрузить планировку»: администратору и агенту с /try — да; бухгалтеру, остановленной компании, агенту только с API — нет", () => {
    expect(canUploadHere(permsOf(lite("admin")), false)).toBe(true);
    expect(canUploadHere(permsOf(lite("agent")), false)).toBe(true);
    expect(canUploadHere(permsOf(lite("accountant")), false)).toBe(false);
    expect(canUploadHere(permsOf(lite("admin")), true)).toBe(false);
    expect(canUploadHere(permsOf(lite("agent", { canTry: false, canApi: true })), false)).toBe(false);
  });
});
