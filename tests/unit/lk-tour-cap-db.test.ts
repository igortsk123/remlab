import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { AUTO_RULES } from "@/lib/trial/auto-photos-pick";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4419 (доделка к Z4190; ДЕНЬГИ): потолок автофото на ТУР (`tour_cap_rub`, `tools/scout/rules/tour-auto-photos.json`: сейчас 50 ₽ за всё время тура, резерв одной задачи — 10 ₽,
// в пределах тура 5 задач) в `lib/trial/auto-photos-queue.ts`. Поломка A9 («потолок тура не действует») раньше не краснела ни одним тестом этой задачи.
// Что проверяем на НАСТОЯЩЕМ коде постановки `enqueueAutoPhotos` и пустой локальной PostgreSQL (без сети, без платных вызовов; свои компании и задания с приставкой `z4419-`, чужого не трогаем, файлы DB-тестов идут по одному под общим замком):
//   • тур дошёл до потолка — следующая задача фото не ставится: отказ с кодом `tour_cap`, новых строк задач нет, сумма резерва та же, партия «пустая»;
//   • повтор после потолка — то же: тот же номер публикации ничего не ставит, новый номер с той же правкой — снова `tour_cap`, сумма не растёт;
//   • другой тур той же компании (и тур другой компании) — свой счёт: потолок первого ему не мешает, и он сам упирается в свои 50 ₽;
//   • потолок работает и внутри ОДНОЙ партии (ставится не больше, чем влезает), а не только между партиями;
//   • правило TG 2000: фото, правка и повтор компанию НЕ списывают — журнал пакета компании (`partner_limit_ledger`) и её остаток не меняются, резерва пакета под фото нет.
// Суточный потолок на все туры (`daily_cap_rub`) в этом файле выключен: он общий на всю базу, и чужие строки за сутки мешали бы проверке потолка тура.
// Гоняется только при TEST_DATABASE_URL (пустая, локальная), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const PREFIX = "z4419-";
const RULES = { ...AUTO_RULES, daily_cap_rub: 1_000_000_000, daily_warn_rub: 1_000_000_000 };
const CAP = AUTO_RULES.tour_cap_rub;
const RESERVE = AUTO_RULES.reserve_rub;

const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid: `1_${role}`, sid: `1_${role}` } });
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
/** Пять пригодных комнат (гостиная и четыре спальни): это ровно «5 помещений максимум» правила, по 10 ₽ резерва — 50 ₽, как потолок тура. */
const ROOMS = [["living", "living", 20], ["bed-1", "bedroom", 15], ["bed-2", "bedroom", 14], ["bed-3", "bedroom", 13], ["bed-4", "bedroom", 12]] as const;
/** Тур: у комнат из `moved` мебель стоит иначе (`x`) — это другая расстановка, новая задача (у остальных — та же, повтор ничего не ставит). */
const tour = (id: string, moved: readonly string[] = [], x = 100) => JSON.stringify({
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => ({ id: r, src_id: `s-${r}`, name: r, kind: k, areaM2: a, bbox: { x: i * 400, y: 0, w: 400, d: 300 }, contour: [], flags: [] })), openings: [] }] },
  rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
  apartment_rooms: ROOMS.map(([r, k]) => ({ id: r, kind: k, furniture_state: "ready", photo_ok: true })),
  variants: ROOMS.map(([r]) => ({ id: `${r}-scandi`, room_id: r, style: "scandi", style_id: "scandi", title: "scandi",
    items: [item("диван", moved.includes(r) ? x : 100), item("стол", 300)], decor: [], cams: cams(10), room_size: { w: 400, d: 300 } })),
});

describe.skipIf(!URL)("потолок автофото на тур: тур у потолка — задача не ставится, деньги компании не тронуты (real postgres)", () => {
  type Sql = ReturnType<typeof postgresT>;
  let sql: Sql = undefined as unknown as Sql;      // открывается в beforeAll; afterAll проверяет, что он был открыт
  let lock: TrialDbLock | undefined;
  let enqueue: typeof import("@/lib/trial/auto-photos-queue")["enqueueAutoPhotos"];
  let run: (jobId: string, rebuildId: string, json: string, rules?: typeof RULES) => ReturnType<typeof enqueue>;
  let n = 0;
  let ready = false;
  const RUN = `${process.pid}${Date.now().toString(36)}`;

  /** Стереть только наше (по приставке): задания вместе с партиями и задачами фото (внешние ключи «каскадом»), журнал, компании. */
  const wipe = async (): Promise<void> => {
    await sql`delete from trial_jobs where partner_id like ${PREFIX + "%"}`;
    await sql`delete from partner_limit_ledger where partner_id like ${PREFIX + "%"}`;
    await sql`delete from partners where id like ${PREFIX + "%"}`;
  };
  const job = async (partnerId: string, status = "done"): Promise<string> => {
    const id = `${PREFIX}job-${RUN}-${++n}`;
    await sql`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_speed, source_channel)
      values (${id}, ${status}, 'image/png', 1, ${partnerId}, ${id}, 'online', 'api')`;
    return id;
  };
  const balance = async (partnerId: string) => Number((await sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${partnerId}`)[0]!.n);

  beforeAll(async () => {
    process.env.DATABASE_URL = URL;
    lock = await lockTrialDb(URL!);
    sql = (await import("postgres")).default(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await sql.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    await wipe();
    ready = true;
    const { db } = await import("@/lib/db");
    enqueue = (await import("@/lib/trial/auto-photos-queue")).enqueueAutoPhotos;
    run = (jobId, rebuildId, json, rules = RULES) => db().transaction((tx) => enqueue(tx, { jobId, version: 1, rebuildId, json }, rules));
  }, TRIAL_DB_LOCK_WAIT_MS + 60_000);
  afterAll(async () => {
    try {
      if (ready) await wipe();
    } finally {
      await (sql as Sql | undefined)?.end({ timeout: 5 }).catch(() => undefined);
      await lock?.release().catch(() => undefined);
    }
  });
  beforeEach(wipe);

  /** Компания с платным пакетом и одним туром (заданием). */
  const company = async (): Promise<{ id: string; job: string }> => {
    const id = `${PREFIX}c${++n}`;
    await sql`insert into partners (id, name, mode, email, stopped) values (${id}, ${"Z4419 тест " + id}, 'live', ${id + "@example.test"}, false)`;
    await sql`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 10, 120)`;
    return { id, job: await job(id) };
  };
  const tasks = async (jobId: string) =>
    (await sql`select room_id, reserve_rub::float8 as rub, status from trial_photo_tasks where job_id = ${jobId} order by room_id`) as unknown as { room_id: string; rub: number; status: string }[];
  const sumRub = async (jobId: string) => (await tasks(jobId)).reduce((s, t) => s + t.rub, 0);
  const ledger = async (partnerId: string) => (await sql`select id, kind, qty, job_id from partner_limit_ledger where partner_id = ${partnerId} order by id`) as unknown as { id: number; kind: string; qty: number; job_id: string | null }[];
  const batchStatus = async (jobId: string) => (await sql`select status from trial_photo_batches where job_id = ${jobId} order by created_at, id`).map((r) => String(r.status));

  it("значения правила: потолок тура 50 ₽ и резерв 10 ₽ — из самого правила, не выдуманные (в потолок влезает 5 задач)", () => {
    expect(CAP).toBeGreaterThan(0);
    expect(RESERVE).toBeGreaterThan(0);
    expect(CAP / RESERVE).toBe(ROOMS.length);      // набор комнат теста рассчитан на правило: ровно потолок
    expect(AUTO_RULES.max_rooms).toBeGreaterThanOrEqual(ROOMS.length);
  });

  it("тур дошёл до потолка: следующая задача не ставится (tour_cap), строк и суммы не прибавилось, партия пустая; пакет и журнал компании не тронуты", async () => {
    const c = await company();
    const before = await ledger(c.id);
    const was = await balance(c.id);
    const first = await run(c.job, `rb-${++n}`, tour(c.job));
    expect(first).toMatchObject({ tasks: ROOMS.length, reservedRub: CAP });
    expect(await sumRub(c.job)).toBe(CAP);
    // комната переставлена — это новая расстановка, а место в туре кончилось
    const next = await run(c.job, `rb-${++n}`, tour(c.job, ["living"], 160));
    expect(next).toMatchObject({ tasks: 0, reservedRub: 0, warn: null });
    expect(next!.refused).toContainEqual({ room: "living", code: "tour_cap" });
    expect((await tasks(c.job)).map((t) => t.room_id).sort()).toEqual(ROOMS.map(([r]) => r).sort());      // ни одной новой строки задач
    expect(await sumRub(c.job)).toBe(CAP);
    expect(await batchStatus(c.job)).toEqual(["queued", "empty"]);
    // TG 2000: фото компанию не списывает — ни резерва пакета под фото, ни движения остатка
    expect(await ledger(c.id)).toEqual(before);
    expect(await balance(c.id)).toBe(was);
    expect((await ledger(c.id)).filter((r) => r.job_id === c.job)).toHaveLength(0);
  });

  it("повтор после потолка — то же: тот же номер публикации ничего не ставит; новый номер с той же правкой — снова tour_cap, сумма не растёт", async () => {
    const c = await company();
    await run(c.job, `rb-${++n}`, tour(c.job));
    const moved = tour(c.job, ["bed-1", "bed-2"], 170);
    const again = `rb-${++n}`;
    const r1 = await run(c.job, again, moved);
    expect(r1).toMatchObject({ tasks: 0 });
    expect(r1!.refused).toEqual(expect.arrayContaining([{ room: "bed-1", code: "tour_cap" }, { room: "bed-2", code: "tour_cap" }]));
    expect(await run(c.job, again, moved)).toBeNull();      // тот же номер публикации — своя партия уже есть, вторая не пишется
    const r2 = await run(c.job, `rb-${++n}`, moved);
    expect(r2).toMatchObject({ tasks: 0, reservedRub: 0 });
    expect(r2!.refused).toEqual(expect.arrayContaining([{ room: "bed-1", code: "tour_cap" }, { room: "bed-2", code: "tour_cap" }]));
    expect(await tasks(c.job)).toHaveLength(ROOMS.length);
    expect(await sumRub(c.job)).toBe(CAP);
    // без правки (та же расстановка) — тоже ничего: комнаты уже сняты или снимаются, это не отказ и не трата
    expect(await run(c.job, `rb-${++n}`, tour(c.job))).toMatchObject({ tasks: 0, refused: [] });
    expect(await sumRub(c.job)).toBe(CAP);
  });

  it("другой тур той же компании (и тур другой компании) — свой счёт: потолок первого им не мешает, каждый упирается в свои 50 ₽", async () => {
    const a = await company();
    const b2 = await job(a.id);      // второй тур той же компании
    const other = await company();                                       // тур другой компании
    const before = await ledger(a.id);
    expect(await run(a.job, `rb-${++n}`, tour(a.job))).toMatchObject({ tasks: ROOMS.length, reservedRub: CAP });
    expect((await run(a.job, `rb-${++n}`, tour(a.job, ["living"], 150)))!.refused).toContainEqual({ room: "living", code: "tour_cap" });
    // первый тур у потолка, второй и чужой — с нуля
    expect(await run(b2, `rb-${++n}`, tour(b2))).toMatchObject({ tasks: ROOMS.length, reservedRub: CAP });
    expect(await run(other.job, `rb-${++n}`, tour(other.job))).toMatchObject({ tasks: ROOMS.length, reservedRub: CAP });
    // и второй тур теперь у своего потолка — отдельно от первого
    const r = await run(b2, `rb-${++n}`, tour(b2, ["bed-4"], 150));
    expect(r).toMatchObject({ tasks: 0 });
    expect(r!.refused).toContainEqual({ room: "bed-4", code: "tour_cap" });
    for (const j of [a.job, b2, other.job]) expect(await sumRub(j)).toBe(CAP);
    expect(await ledger(a.id)).toEqual(before);
  });

  it("потолок действует и внутри одной партии: ставится ровно столько задач, сколько влезает, остальные — tour_cap", async () => {
    const c = await company();
    const low = { ...RULES, tour_cap_rub: RESERVE * 2 + RESERVE / 2 };      // влезают две задачи из пяти
    const r = await run(c.job, `rb-${++n}`, tour(c.job), low);
    expect(r).toMatchObject({ tasks: 2, reservedRub: RESERVE * 2 });
    expect(r!.refused.filter((x) => x.code === "tour_cap")).toHaveLength(ROOMS.length - 2);
    expect(await tasks(c.job)).toHaveLength(2);
    expect(await sumRub(c.job)).toBe(RESERVE * 2);
  });

  it("место освобождается только ФАКТОМ: оплаченная дешевле резерва возвращает разницу, сорвавшаяся без траты — весь резерв; в потолок идёт факт, пока он известен", async () => {
    const c = await company();
    await run(c.job, `rb-${++n}`, tour(c.job));
    // Расклад подобран так, чтобы счёт по ФАКТУ и счёт по РЕЗЕРВУ давали РАЗНЫЙ исход (Z4425; раньше 40 + 10 = 50 влезало при любом счёте и поломка «в потолок идёт резерв» не краснела):
    //   living и bed-2 сняты за 3 ₽ вместо резерва 10 (факт 3 + 3); bed-1 сорвалась без траты (номера фото нет — денег не держит, 0); bed-3 и bed-4 ждут с резервом 10 + 10.
    //   По факту в туре занято 3 + 0 + 3 + 10 + 10 = 26 ₽, по резерву (10 + 0 + 10 + 10 + 10) было бы 40 ₽.
    await sql`update trial_photo_tasks set status = 'done', photo_id = 'p1', spent_rub = 3 where job_id = ${c.job} and room_id in ('living', 'bed-2')`;
    await sql`update trial_photo_tasks set status = 'failed', photo_id = null where job_id = ${c.job} and room_id = 'bed-1'`;
    const r = await run(c.job, `rb-${++n}`, tour(c.job, ["bed-3", "bed-4"], 170));
    // bed-1 встаёт заново на своё место (та же строка): по факту 26 + 10 = 36 влезает (по резерву 40 + 10 = 50 — тоже). Переставленная bed-3: по факту 36 + 10 = 46 влезает,
    // по резерву 50 + 10 = 60 — нет. Переставленная bed-4: по факту 46 + 10 = 56 — уже не влезает. Итог по факту: две новые задачи, одна отказ; по резерву — одна задача и два отказа.
    expect(r).toMatchObject({ tasks: 2, reservedRub: RESERVE * 2 });
    expect(r!.refused.filter((x) => x.code === "tour_cap").map((x) => x.room)).toEqual(["bed-4"]);
    const rows = await tasks(c.job);
    expect(rows.filter((t) => t.room_id === "bed-3")).toHaveLength(2);      // старая строка bed-3 и новая (переставленная): место в туре нашлось только по факту
    expect(await sumRub(c.job)).toBe(CAP + RESERVE);      // резерв по строкам: 5 старых + 1 новая bed-3 (bed-1 переставлена на месте) = 60; фактом оплачено дешевле
  });
});
