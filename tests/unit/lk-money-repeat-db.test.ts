import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { FURNITURE_MARK } from "@/contracts/partner-api";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { moneyDbUrl, openMoneyDb, type MoneyDb } from "./lk-money-fixture";
import { png } from "./_trial-helpers";

// Z4155 (план Астры №68, «О5 Схема, лимит, деньги»): повтор задания. «Повтор с тем же номером не создаёт второй резерв и второй итог.»
// Поправка Астры: тест дополнен двумя случаями — повтор ПОСЛЕ готовности планировки и повтор ПОСЛЕ ошибки 3D (пересборки) не создают нового расхода.
// Что значит «тот же номер»: у партнёра это `externalRef` (у кабинета и ключа — свой ключ «компания + автор + номер», автор сотрудник или пусто). Приём находит задание по нему
// и отвечает «то же», а не резервирует заново; другой файл под тем же номером — отказ `ref_conflict`; кабинет без своего номера узнаёт двойной клик по файлу и автору за 30 секунд.
// Тест идёт на НАСТОЯЩЕМ коде: приём `acceptPartnerUpload` (резерв вместе с заданием), итог задания `settleIfOn`, настоящая пустая локальная PostgreSQL; данные — заготовка №061
// (`lk-money-fixture.ts`, только наши строки с приставкой `lkm-`). Пути и файлы задания — во временной папке этого теста. Платных вызовов нет.
// Как списывает итог (charge или refund) решают другие задачи (№064, №067, Z4054): тест берёт случаи, где результат одинаков при любом из правил — done с отметкой «мебель есть»
// (списано) и failed (возвращено), — и сверяет СНИМОК журнала до и после повтора, а не «сколько должно быть» по правилу.
// Гоняется только при TEST_DATABASE_URL (пустая, локальная), иначе пропускается.

const URL = moneyDbUrl();
const DIR = path.join(process.cwd(), ".vitest", `lk-money-repeat-${process.pid}`);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");

type Lib = {
  acc: typeof import("@/lib/partner-api/repo");
  settle: typeof import("@/lib/partner-api/settle");
  dbMod: typeof import("@/lib/db");
  token: typeof import("@/lib/token");
};
type Extra = NonNullable<Parameters<Lib["acc"]["acceptPartnerUpload"]>[7]>;
type Accepted = Awaited<ReturnType<Lib["acc"]["acceptPartnerUpload"]>>;

describe.skipIf(!URL)("повтор задания: тот же номер не создаёт второй резерв и второй итог (real postgres)", () => {
  let m: MoneyDb;
  let L: Lib;
  let n = 0;

  beforeAll(async () => {
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";   // без него итог задания не считается
    m = await openMoneyDb(URL);
    await fs.mkdir(DIR, { recursive: true });
    L = { acc: await import("@/lib/partner-api/repo"), settle: await import("@/lib/partner-api/settle"), dbMod: await import("@/lib/db"), token: await import("@/lib/token") };
  }, 660_000);
  afterAll(async () => {
    if (m) {
      await m.close();
    }
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });
  beforeEach(async () => {
    await m.wipe();
  });

  /** Компания с платным пакетом на `size` планировок. */
  const company = async (size: number): Promise<{ id: string; partner: ApiPartner }> => {
    const id = await m.company(`r${++n}`, { mode: "live" });
    await m.pack(id, { qty: size, kind: "paid" });
    return { id, partner: { partnerId: id, mode: "live", speed: "online", keyKind: "live", concurrent: 5, rate10: null, keyHash: null } };
  };
  /** Приём как у настоящей ручки: файл → `acceptPartnerUpload`. `body` — содержимое (другое — другой хеш файла). */
  const accept = async (partner: ApiPartner, ref: string, body = "a", extra?: Extra): Promise<{ id: string; r: Accepted }> => {
    const id = L.token.randomJobId();
    const partPath = path.join(DIR, `${id}.part`);
    await fs.writeFile(partPath, png(100));
    const staged = { partPath, mime: "image/png" as const, bytes: 100, inputHash: sha(body), listing: null };
    return { id, r: await L.acc.acceptPartnerUpload(staged, id, DIR, partner, ref, process.env, new Date(), extra) };
  };
  const apiKey: Extra = { channel: "api", staffId: null, keyId: null };
  const byStaff = (staffId: number): Extra => ({ channel: "lk", staffId, keyId: null });
  const settle = (jobId: string) => L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`);
  const setStatus = async (jobId: string, status: string, mark: string | null = null): Promise<void> => {
    await m.sql`update trial_jobs set status = ${status}, error_code = ${mark} where id = ${jobId}`;
  };
  const ledger = async (partnerId: string) =>
    (await m.sql`select kind, qty::int as qty, job_id from partner_limit_ledger where partner_id = ${partnerId} order by id`) as unknown as { kind: string; qty: number; job_id: string | null }[];
  const jobs = async (partnerId: string) =>
    (await m.sql`select id, status, partner_ref from trial_jobs where partner_id = ${partnerId} order by created_at, id`) as unknown as { id: string; status: string; partner_ref: string }[];
  const kinds = (rows: { kind: string; job_id: string | null }[], jobId: string) => rows.filter((r) => r.job_id === jobId).map((r) => r.kind);
  const newId = (a: { id: string; r: Accepted }): string => {
    expect(a.r.kind).toBe("new");
    return a.id;
  };

  it("тот же номер и тот же файл (ключ API): второй приём — «то же» задание, резерв один, остаток не меняется", async () => {
    const c = await company(10);
    const a = await accept(c.partner, "ref-1", "f", apiKey);
    expect(a.r).toMatchObject({ kind: "new", remaining: 9 });
    const b = await accept(c.partner, "ref-1", "f", apiKey);
    expect(b.r).toEqual({ kind: "same", id: a.id });
    const rows = await ledger(c.id);
    expect(rows).toEqual([{ kind: "paid", qty: 10, job_id: null }, { kind: "reserve", qty: -1, job_id: a.id }]);
    expect(await jobs(c.id)).toHaveLength(1);
    expect(await m.balance(c.id)).toBe(9);
  });

  it("пять одинаковых приёмов одновременно: одно новое задание, четыре «то же», один резерв", async () => {
    const c = await company(10);
    // Гонку делаем настоящей, а не «как повезёт по времени»: держим общий замок очереди приёма, пока все пять приёмов дойдут до него (каждый уже посмотрел «был ли такой номер» и не нашёл),
    // и только потом отпускаем. Без замка на номер все пять вставили бы задание (ошибка уникального ключа), с замком — один новый и четыре «то же».
    let release!: () => void;
    let locked!: () => void;
    const held = new Promise<void>((r) => (release = r));
    const gotLock = new Promise<void>((r) => (locked = r));
    const blocker = m.sql.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(hashtext(${L.acc.PARTNER_QUEUE_LOCK}))`;
      locked();
      await held;
    });
    await gotLock;
    const running = [1, 2, 3, 4, 5].map(() => accept(c.partner, "ref-par", "f", apiKey));
    await new Promise((r) => setTimeout(r, 500));
    release();
    await blocker;
    const all = await Promise.all(running);
    const news = all.filter((x) => x.r.kind === "new");
    expect(news).toHaveLength(1);
    const real = news[0]!.id;
    for (const x of all) if (x.r.kind !== "new") expect(x.r).toEqual({ kind: "same", id: real });
    expect(kinds(await ledger(c.id), real)).toEqual(["reserve"]);
    expect(await jobs(c.id)).toHaveLength(1);
    expect(await m.balance(c.id)).toBe(9);
  });

  it("тот же номер, но ДРУГОЙ файл — отказ ref_conflict: ни задания, ни резерва, журнал не меняется", async () => {
    const c = await company(10);
    const a = await accept(c.partner, "ref-2", "first", apiKey);
    const before = await ledger(c.id);
    const b = await accept(c.partner, "ref-2", "second", apiKey);
    expect(b.r).toEqual({ kind: "ref_conflict" });
    expect(await ledger(c.id)).toEqual(before);
    expect(await jobs(c.id)).toEqual([{ id: a.id, status: "queued", partner_ref: "ref-2" }]);
    expect(await m.balance(c.id)).toBe(9);
  });

  it("другой номер — отдельное задание с отдельным резервом, даже если файл тот же (повтор — только по номеру)", async () => {
    const c = await company(10);
    const a = newId(await accept(c.partner, "ref-a", "same-file", apiKey));
    const b = newId(await accept(c.partner, "ref-b", "same-file", apiKey));
    expect(b).not.toBe(a);
    expect(await m.balance(c.id)).toBe(8);
    // и через кабинет с включённой защитой двойного клика: защита смотрит только на номера вида lk-/try-, а не на чужие номера партнёра
    const d = newId(await accept(c.partner, "ext-1", "same-file", { ...apiKey, dedupe: true }));
    const e = newId(await accept(c.partner, "ext-2", "same-file", { ...apiKey, dedupe: true }));
    expect(new Set([a, b, d, e]).size).toBe(4);
    expect(await m.balance(c.id)).toBe(6);
  });

  it("номер свой у каждого автора: сотрудник А и сотрудник Б с одним номером — два задания, два резерва; повтор каждого — своё, третьего резерва нет", async () => {
    const c = await company(10);
    const sa = await m.staff(c.id), sb = await m.staff(c.id, "agent");
    const a = newId(await accept(c.partner, "ref-x", "f", byStaff(sa)));
    const b = newId(await accept(c.partner, "ref-x", "f", byStaff(sb)));
    expect(a).not.toBe(b);
    expect(await m.balance(c.id)).toBe(8);
    expect((await accept(c.partner, "ref-x", "f", byStaff(sa))).r).toEqual({ kind: "same", id: a });
    expect((await accept(c.partner, "ref-x", "f", byStaff(sb))).r).toEqual({ kind: "same", id: b });
    expect(await m.balance(c.id)).toBe(8);
    expect((await ledger(c.id)).filter((r) => r.kind === "reserve")).toHaveLength(2);
  });

  it("повтор ПОСЛЕ готовности планировки: второго резерва и второго итога нет, журнал и остаток те же, и после повторного расчёта тоже", async () => {
    const c = await company(10);
    const id = newId(await accept(c.partner, "ref-done", "f", apiKey));
    await setStatus(id, "done", FURNITURE_MARK);
    expect(await settle(id)).toBe(true);
    const after = await ledger(c.id);
    expect(kinds(after, id)).toEqual(["reserve", "charge"]);
    expect(await m.balance(c.id)).toBe(9);
    const again = await accept(c.partner, "ref-done", "f", apiKey);
    expect(again.r).toEqual({ kind: "same", id });
    expect(await settle(id)).toBe(true);                       // и догоняющий расчёт после повтора молча отбрасывается, а не падает
    expect(await ledger(c.id)).toEqual(after);
    expect(await m.balance(c.id)).toBe(9);
    expect((await jobs(c.id)).map((j) => j.status)).toEqual(["done"]);
  });

  it("повтор ПОСЛЕ ошибки 3D (пересборка упала, планировка готова и списана): нового расхода нет, журнал не меняется", async () => {
    const c = await company(10);
    const id = newId(await accept(c.partner, "ref-3d", "f", apiKey));
    await setStatus(id, "done", FURNITURE_MARK);
    await settle(id);
    const snapshot = await ledger(c.id);
    await m.sql`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, status, attempt, error_code, error_detail, finished_at)
      values (${"rb-" + id}, ${id}, ${"req-3d-" + id}, ${m.sql.json(["*"])}, 1, 'failed', 2, 'render_failed', 'сервис кадров не ответил', now())`;
    expect((await accept(c.partner, "ref-3d", "f", apiKey)).r).toEqual({ kind: "same", id });
    expect(await settle(id)).toBe(true);
    expect(await ledger(c.id)).toEqual(snapshot);
    expect(kinds(snapshot, id)).toEqual(["reserve", "charge"]);
    expect(await m.balance(c.id)).toBe(9);
  });

  it("повтор ПОСЛЕ ошибки задания (failed → возврат): резерв не берётся заново, возврат не удваивается, остаток 10", async () => {
    const c = await company(10);
    const id = newId(await accept(c.partner, "ref-fail", "f", apiKey));
    await setStatus(id, "failed");
    expect(await settle(id)).toBe(true);
    const after = await ledger(c.id);
    expect(kinds(after, id)).toEqual(["reserve", "refund"]);
    expect(await m.balance(c.id)).toBe(10);
    expect((await accept(c.partner, "ref-fail", "f", apiKey)).r).toEqual({ kind: "same", id });
    expect(await settle(id)).toBe(true);
    expect(await ledger(c.id)).toEqual(after);
    expect(await m.balance(c.id)).toBe(10);
    expect((await jobs(c.id)).map((j) => j.status)).toEqual(["failed"]);
  });

  it("пакет кончился: повтор уже принятого номера отвечает «то же», а не «лимит»; новый номер — limit_exhausted без задания и резерва", async () => {
    const c = await company(1);
    const a = newId(await accept(c.partner, "ref-last", "f", apiKey));
    expect(await m.balance(c.id)).toBe(0);
    expect((await accept(c.partner, "ref-last", "f", apiKey)).r).toEqual({ kind: "same", id: a });
    expect((await accept(c.partner, "ref-next", "g", apiKey)).r).toEqual({ kind: "limit_exhausted" });
    expect(await jobs(c.id)).toHaveLength(1);
    expect((await ledger(c.id)).filter((r) => r.kind === "reserve")).toHaveLength(1);
    expect(await m.balance(c.id)).toBe(0);
  });

  it("двойной клик в кабинете (номера lk-…, защита включена): тот же файл и автор за 30 секунд — то же задание; другой автор — своё; позже окна — новое", async () => {
    const c = await company(10);
    const sa = await m.staff(c.id), sb = await m.staff(c.id, "agent");
    const dbl = (s: number): Extra => ({ channel: "lk", staffId: s, keyId: null, dedupe: true });
    const first = newId(await accept(c.partner, `lk-${sa}-aaaa1111`, "plan", dbl(sa)));
    expect((await accept(c.partner, `lk-${sa}-bbbb2222`, "plan", dbl(sa))).r).toEqual({ kind: "same", id: first });
    expect(await m.balance(c.id)).toBe(9);
    const other = newId(await accept(c.partner, `lk-${sb}-cccc3333`, "plan", dbl(sb)));   // тот же файл, другой автор — не двойной клик
    expect(other).not.toBe(first);
    expect(await m.balance(c.id)).toBe(8);
    await m.sql`update trial_jobs set created_at = now() - interval '61 seconds' where id = ${first}`;   // окно 30 секунд прошло
    const later = newId(await accept(c.partner, `lk-${sa}-dddd4444`, "plan", dbl(sa)));
    expect(later).not.toBe(first);
    expect(await m.balance(c.id)).toBe(7);
    expect((await ledger(c.id)).filter((r) => r.kind === "reserve")).toHaveLength(3);
  });

  // Z4406: очистка заготовки не зависит от порядка строк. Сотрудники стираются ПОСЛЕДНИМИ (после заданий, журнала, счетов): иначе связь задания с сотрудником обнуляется,
  // и два задания разных сотрудников с одним номером совпадают по ключу (партнёр, автор 0, номер) — очистка падает с 23505. Раньше это обходил `dropJobs` в самом тесте.
  it("очистка заготовки: два сотрудника с одним номером задания, журнал и счёт с их номерами — очистка не падает на ключах и не оставляет ни строки", async () => {
    const id = await m.company(`w${++n}`, { mode: "live" });
    const s1 = await m.staff(id, "agent");
    const s2 = await m.staff(id, "accountant");
    await m.pack(id, { qty: 5, kind: "paid", staffId: s1 });
    const j1 = await m.job(id, `w${n}a`, { ref: "same-ref", staffId: s1 });
    const j2 = await m.job(id, `w${n}b`, { ref: "same-ref", staffId: s2 });
    await m.reserve(id, j1);
    await m.reserve(id, j2);
    await m.invoice(id, { qty: 3, unitRub: 100, staffId: s2 });
    expect(await m.leftovers()).toBeGreaterThan(0);
    await expect(m.wipe()).resolves.toBeUndefined();
    expect(await m.leftovers()).toBe(0);
    expect(await m.sql`select id from trial_jobs where partner_id = ${id}`).toHaveLength(0);
    expect(await m.sql`select id from partner_staff where partner_id = ${id}`).toHaveLength(0);
    await expect(m.wipe()).resolves.toBeUndefined();      // повторная очистка пустого — тоже без ошибок
    // остаток считает и сотрудников: компания + один сотрудник — ровно две наши строки
    const id2 = await m.company(`w${++n}`);
    await m.staff(id2, "admin");
    expect(await m.leftovers()).toBe(2);
  });

  // НАЙДЕН ДЕФЕКТ приёма (Z4155, не исправлен — задача «только тест»): `acceptPartnerUpload` кладёт строку задания с пустым автором и только потом ставит автора (`update … created_by_staff_id`);
  // уникальный индекс `trial_jobs_partner_ref_uq` считает пустого автора нулём — поэтому сотрудник, чей номер совпал с уже принятым номером ключа API той же компании, упирается в ключ 23505
  // на вставке (приём падает ошибкой, а не принимает второе задание). Обратный порядок (сначала сотрудник, потом ключ) работает. Пока не исправлено — проверка ниже ждёт починки (`it.todo`: её тело падало бы ошибкой 23505 и роняло соседние тесты файла — проверено прогоном);
  // когда приём ставит автора сразу при вставке, превратить `it.todo` в обычный тест: завести ключ API и сотрудника с одним номером, ждать два разных задания и два резерва, остаток 8, повтор каждого — «то же».
  it.todo("ключ API компании и сотрудник, оба с номером ref-y: у ключа автора нет — это отдельные задания (правило Астры, ответ 3 § 1); повтор каждого — своё");
});
