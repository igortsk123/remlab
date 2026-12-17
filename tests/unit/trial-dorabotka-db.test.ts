import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Поправить рамкой» на /try (Z44, К4) на НАСТОЯЩЕЙ Postgres: миграция 058 повторяется (и 025/028/031 после неё при строках `oblast`),
// запрос → очередь `oblast`, повтор request_id, busy / stale / limit (3-я отказ, суточного лимита нет), чужой и пустой ключ, 422 по контракту,
// «Подтвердить планировку» закрывает, «Принять» оставляет версию, «Вернуть» — новая версия с байтами прежней, «Отменить» версии не создаёт, сбой и
// `pozzhe` правку не тратят. Гоняется только при TEST_DATABASE_URL (CI — сервис postgres; локально — временный контейнер), иначе пропускается.
// Задания сеются прямой вставкой (не `claim`): общая БД с другими пробными тестами, чужие задания не трогаем. Воркера К5 играет `finish`.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-dorabotka-${process.pid}`);
const KEY = "K".repeat(22);
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const bundle = (id: string, rev: number) => JSON.stringify({ trial: { job_id: id }, rev });
const PIN = async (): Promise<"exists"> => "exists";
const rid = (n: number) => `req-${String(n).padStart(8, "0")}`;
const FRAME = { n: 1, uroven: null, oblast_m: { x1: 1, y1: 1, x2: 3, y2: 3 } };

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let tok: typeof import("@/lib/token");
let repo: typeof import("@/lib/trial/repo-dorabotka");
let bundles: typeof import("@/lib/trial/bundle");
let route: typeof import("@/app/api/trial/[id]/dorabotka/route");

async function job(): Promise<string> {
  const id = tok.randomToken();
  const { editKeyHash } = await import("@/lib/trial/edit-key");
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash)
    values (${id}, 'done', 'done', 'image/png', 100, ${editKeyHash(KEY)}, 1, 1, ${sha(bundle(id, 1))})`;
  await bundles.writeBundle(DIR, id, 1, bundle(id, 1));
  return id;
}

let hits = 0;   // свой адрес на каждый запрос: счётчик лимита (120/мин на адрес, в БД) общий для всех файлов пробы
async function send(id: string, b: Record<string, unknown>) {
  const ip = `10.${process.pid % 250}.${(++hits >> 8) & 255}.${hits & 255}`;
  const r = await route.POST(new Request(`http://app/api/trial/${id}/dorabotka`, { method: "POST", headers: { "x-forwarded-for": ip }, body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
}
const ask = (id: string, n = 1, over: Record<string, unknown> = {}) => send(id, { k: KEY, baza: 1, oblasti: [FRAME], request_id: rid(n), ...over });
const delo = (id: string, d: string, n = 1, over: Record<string, unknown> = {}) => send(id, { k: KEY, delo: d, request_id: rid(n), ...over });
const rebuildOf = async (id: string, n: number) => (await pg`select r.id, r.status, r.kind, r.base_version, r.error_code, r.rooms from trial_dorabotki d
  join trial_rebuilds r on r.id = d.rebuild_id where d.job_id = ${id} and d.request_id = ${rid(n)}`)[0]!;
const jobRow = async (id: string) => (await pg`select bundle_version, result_version, bundle_hash from trial_jobs where id = ${id}`)[0]!;
const status = async (id: string) => (await repo.dorabotkaStatusFor(id, (await jobRow(id)).bundle_version as number))!;

/** Воркер К5 закончил: публикация новой версии (как `publishRebuild`) и строка очереди `done`. */
async function finish(id: string, n: number, rev: number): Promise<number> {
  const j = await jobRow(id);
  const next = (j.result_version as number) + 1;
  const text = bundle(id, rev);
  await bundles.writeBundle(DIR, id, next, text);
  await pg`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${sha(text)} where id = ${id}`;
  await pg`update trial_rebuilds set status = 'done', result_version = ${next} where id = ${(await rebuildOf(id, n)).id}`;
  return next;
}
const failWork = async (id: string, n: number, code: string) => pg`update trial_rebuilds set status = 'failed', error_code = ${code}
  where id = ${(await rebuildOf(id, n)).id}`;

describe.skipIf(!URL)("поправить рамкой: таблица, ручка, лимит 2, версии (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_DORABOTKA = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    await fs.mkdir(DIR, { recursive: true });
    tok = await import("@/lib/token");
    repo = await import("@/lib/trial/repo-dorabotka");
    bundles = await import("@/lib/trial/bundle");
    route = await import("@/app/api/trial/[id]/dorabotka/route");
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_DORABOTKA;
  });

  it("миграция 058 повторяется; 025/028/031 после неё не падают на строке `oblast`", async () => {
    const text = await fs.readFile(path.join(process.cwd(), "db/init/058-trial-dorabotki.sql"), "utf8");
    await pg.unsafe(text);
    await pg.unsafe(text);
    const id = await job();
    expect((await ask(id)).status).toBe(202);
    for (const f of ["025-trial-listing-text.sql", "028-trial-room-edits.sql", "031-trial-reparse.sql", "058-trial-dorabotki.sql"]) {
      await pg.unsafe(await fs.readFile(path.join(process.cwd(), "db/init", f), "utf8"));
    }
    expect((await rebuildOf(id, 1)).kind).toBe("oblast");
  });

  it("запрос → 202, строка очереди `oblast` (комнат нет, база = показанная), статус «ждёт, 1 из 2»; повтор request_id — без второй работы", async () => {
    const id = await job();
    expect(await ask(id)).toMatchObject({ status: 202, body: { ok: true, repeated: false, nomer: 1, dorabotka: { ostalos: 1, sostoyanie: "ochered", versiya: 1 } } });
    expect(await rebuildOf(id, 1)).toMatchObject({ status: "queued", kind: "oblast", base_version: 1, rooms: [] });
    const [d] = await pg`select nomer, oblasti, baza_version, reshenie from trial_dorabotki where job_id = ${id}`;
    expect(d).toMatchObject({ nomer: 1, oblasti: [FRAME], baza_version: 1, reshenie: null });
    expect(await ask(id)).toMatchObject({ status: 200, body: { repeated: true, nomer: 1, dorabotka: { ostalos: 1, sostoyanie: "ochered" } } });
    expect(await pg`select 1 from trial_dorabotki where job_id = ${id}`).toHaveLength(1);
    expect(await pg`select 1 from trial_rebuilds where job_id = ${id}`).toHaveLength(1);
  });

  it("идёт → «идёт»; пока идёт или ждёт решения — новый запрос 409 busy; чужая очередь тоже busy", async () => {
    const id = await job();
    await ask(id);
    expect(await ask(id, 2)).toMatchObject({ status: 409, body: { error: "busy" } });
    await pg`update trial_rebuilds set status = 'running' where id = ${(await rebuildOf(id, 1)).id}`;
    expect((await status(id)).sostoyanie).toBe("idet");
    expect(await ask(id, 2)).toMatchObject({ status: 409, body: { error: "busy" } });
    await finish(id, 1, 2);
    expect(await status(id)).toMatchObject({ sostoyanie: "gotovo", ostalos: 1, versiya: 2 });
    expect(await ask(id, 2, { baza: 2 })).toMatchObject({ status: 409, body: { error: "busy" } });
    const other = await job();
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version) values ('rb-other', ${other}, 'req-other001', '["*"]', 1)`;
    expect(await ask(other)).toMatchObject({ status: 409, body: { error: "busy" } });
  });

  it("устаревшая база — 409 stale с показанной версией; задание не готово — 409 not_ready; нет задания 404; выключено 404", async () => {
    const id = await job();
    expect(await ask(id, 1, { baza: 5 })).toMatchObject({ status: 409, body: { error: "stale", version: 1 } });
    await pg`update trial_jobs set status = 'running' where id = ${id}`;
    expect(await ask(id)).toMatchObject({ status: 409, body: { error: "not_ready" } });
    expect((await ask(tok.randomToken())).status).toBe(404);
    process.env.TRIAL_DORABOTKA = "0";
    const id2 = await job();
    expect(await ask(id2)).toMatchObject({ status: 404, body: { error: "not_found" } });
    expect(await repo.dorabotkaStatusFor(id2, 1)).toBeNull();
    process.env.TRIAL_DORABOTKA = "1";
  });

  it("ключ: без ключа, короткий, чужой — 403 forbidden, строк нет; покупатель (без ключа) отказан", async () => {
    const id = await job();
    for (const k of [undefined, "short", "X".repeat(22)]) {
      expect(await ask(id, 1, { k })).toMatchObject({ status: 403, body: { error: "forbidden" } });
      expect((await delo(id, "prinyat", 1, { k })).status).toBe(403);
    }
    expect(await pg`select 1 from trial_dorabotki where job_id = ${id}`).toHaveLength(0);
  });

  it("тело не по контракту — 422: любой tekst, рамок > 5, пусто, дубль номера, лишнее поле; 5 рамок проходят", async () => {
    const id = await job();
    const f = (n: number) => ({ ...FRAME, n });
    for (const bad of [{ tekst: "" }, { tekst: "сдвинь стену" }, { oblasti: [1, 2, 3, 4, 5, 5].map((n) => f(n)) }, { oblasti: [] }, { oblasti: [f(1), f(1)] },
      { extra: 1 }, { baza: 0 }, { request_id: "short" }]) {
      expect(await ask(id, 1, bad)).toMatchObject({ status: 422, body: { error: "bad_request" } });
    }
    expect((await send(id, { k: KEY, delo: "otmenit" })).status).toBe(422);
    expect((await ask(id, 1, { oblasti: [1, 2, 3, 4, 5].map((n) => f(n)) })).status).toBe(202);
    expect((await pg`select count(*)::int as n from information_schema.columns where table_name = 'trial_dorabotki' and column_name = 'tekst'`)[0]!.n).toBe(0);
  });

  it("лимит 2: третья — 429 limit без суточного (две подряд в один день проходят); сбой, `pozzhe` и «Отменить» правку не тратят", async () => {
    const id = await job();
    await ask(id, 1);
    await failWork(id, 1, "timeout");                                           // сбой
    expect(await status(id)).toMatchObject({ sostoyanie: "sboj", ostalos: 2 });
    await ask(id, 2);
    await failWork(id, 2, "pozzhe");                                            // занято окно подписки
    expect(await status(id)).toMatchObject({ sostoyanie: "sboj", ostalos: 2 });
    await ask(id, 3);
    expect(await delo(id, "otmenit", 3)).toMatchObject({ status: 200, body: { dorabotka: { ostalos: 2, sostoyanie: "net" } } });
    await ask(id, 4);
    expect(await status(id)).toMatchObject({ ostalos: 1 });
    const v2 = await finish(id, 4, 2);
    expect(await delo(id, "prinyat", 4)).toMatchObject({ status: 200, body: { dorabotka: { ostalos: 1, sostoyanie: "net", versiya: v2 } } });
    expect(await ask(id, 5, { baza: v2 })).toMatchObject({ status: 202, body: { nomer: 5, dorabotka: { ostalos: 0, sostoyanie: "ochered" } } });
    await finish(id, 5, 3);
    expect((await delo(id, "prinyat", 5)).status).toBe(200);
    expect(await status(id)).toMatchObject({ ostalos: 0, sostoyanie: "net" });
    expect(await ask(id, 6, { baza: (await jobRow(id)).bundle_version })).toMatchObject({ status: 429, body: { error: "limit" } });
    expect((await pg`select count(*)::int as n from trial_dorabotki where job_id = ${id}`)[0]!.n).toBe(5);
  });

  it("«Принять»: версия остаётся (файл цел), прежняя тоже; повтор «Принять» — тот же ответ", async () => {
    const id = await job();
    await ask(id);
    const v2 = await finish(id, 1, 2);
    expect(await delo(id, "prinyat")).toMatchObject({ status: 200, body: { repeated: false, dorabotka: { sostoyanie: "net", versiya: v2, ostalos: 1 } } });
    expect(await delo(id, "prinyat")).toMatchObject({ status: 200, body: { repeated: true } });
    expect((await jobRow(id)).bundle_version).toBe(v2);
    expect(await bundles.readBundle(DIR, id, v2)).toBe(bundle(id, 2));
    expect(await bundles.readBundle(DIR, id, 1)).toBe(bundle(id, 1));
    expect((await pg`select reshenie, result_version from trial_dorabotki where job_id = ${id}`)[0]).toMatchObject({ reshenie: "prinyato", result_version: v2 });
  });

  it("«Вернуть»: новая версия с байтами прежней (номера растут), хэш как у прежней; из «готово» и после «Принять»; повтор — без второй версии", async () => {
    const id = await job();
    await ask(id);
    const v2 = await finish(id, 1, 2);
    const back = await repo.decideDorabotka(id, { k: KEY, delo: "vernut", request_id: rid(1) }, DIR, PIN);
    expect(back).toMatchObject({ ok: true, repeated: false, dorabotka: { sostoyanie: "net", versiya: v2 + 1, ostalos: 1 } });
    const j = await jobRow(id);
    expect([j.bundle_version, j.result_version, j.bundle_hash]).toEqual([v2 + 1, v2 + 1, sha(bundle(id, 1))]);
    expect(await bundles.readBundle(DIR, id, v2 + 1)).toBe(bundle(id, 1));
    expect(await repo.decideDorabotka(id, { k: KEY, delo: "vernut", request_id: rid(1) }, DIR, PIN)).toMatchObject({ ok: true, repeated: true });
    expect((await jobRow(id)).bundle_version).toBe(v2 + 1);

    const id2 = await job();                                                    // принято, потом передумал
    await ask(id2);
    const w2 = await finish(id2, 1, 2);
    await repo.decideDorabotka(id2, { k: KEY, delo: "prinyat", request_id: rid(1) }, DIR, PIN);
    expect(await repo.decideDorabotka(id2, { k: KEY, delo: "vernut", request_id: rid(1) }, DIR, PIN)).toMatchObject({ ok: true, dorabotka: { versiya: w2 + 1 } });
    expect(await bundles.readBundle(DIR, id2, w2 + 1)).toBe(bundle(id2, 1));
    expect(await pg`select 1 from trial_dorabotki where job_id = ${id2} and reshenie = 'vernuto'`).toHaveLength(1);
  });

  it("«Вернуть» после того, как страница уже менялась — 409 stale (возвращать поверх чужого нельзя); правка при этом не тратится заново", async () => {
    const id = await job();
    await ask(id);
    const v2 = await finish(id, 1, 2);
    await pg`update trial_jobs set bundle_version = ${v2 + 1}, result_version = ${v2 + 1} where id = ${id}`;   // агент успел сохранить правку комнаты
    expect(await repo.decideDorabotka(id, { k: KEY, delo: "vernut", request_id: rid(1) }, DIR, PIN)).toMatchObject({ ok: false, status: 409, error: "stale" });
    expect((await pg`select reshenie from trial_dorabotki where job_id = ${id}`)[0]!.reshenie).toBeNull();
  });

  it("«Отменить»: пока ждёт или идёт — строка очереди снята, версии нет; когда готово или неизвестный запрос — нельзя", async () => {
    const id = await job();
    await ask(id);
    const before = await jobRow(id);
    expect(await delo(id, "otmenit")).toMatchObject({ status: 200, body: { dorabotka: { sostoyanie: "net", ostalos: 2, versiya: 1 } } });
    expect(await rebuildOf(id, 1)).toMatchObject({ status: "failed", error_code: "cancelled" });
    expect(await jobRow(id)).toEqual(before);
    expect(await bundles.readBundle(DIR, id, 2)).toBeNull();
    expect(await delo(id, "otmenit")).toMatchObject({ status: 200, body: { repeated: true } });
    await ask(id, 2);
    await pg`update trial_rebuilds set status = 'running' where id = ${(await rebuildOf(id, 2)).id}`;
    expect((await delo(id, "otmenit", 2)).status).toBe(200);
    await ask(id, 3);
    await finish(id, 3, 2);
    expect(await delo(id, "otmenit", 3)).toMatchObject({ status: 409, body: { error: "stale" } });
    expect(await delo(id, "prinyat", 9)).toMatchObject({ status: 404, body: { error: "not_found" } });
    expect(await delo(id, "prinyat", 2)).toMatchObject({ status: 409 });        // отменённый «принять» нельзя
  });

  it("после «Подтвердить планировку» — всё закрыто: запрос и решения 403 zakryto (повтор прежнего ответа остаётся)", async () => {
    const id = await job();
    await ask(id);
    await finish(id, 1, 2);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress)
      values (${tok.randomToken()}, ${id}, 'req-confirm01', '[]', 2, 'edit', 'done', '{"confirm": true}')`;
    expect(await delo(id, "prinyat")).toMatchObject({ status: 403, body: { error: "zakryto" } });
    expect(await delo(id, "vernut")).toMatchObject({ status: 403, body: { error: "zakryto" } });
    expect(await ask(id, 2, { baza: 2 })).toMatchObject({ status: 403, body: { error: "zakryto" } });
    expect(await ask(id, 1)).toMatchObject({ status: 200, body: { repeated: true } });
  });

  it("статус в `GET edits` страницы: поле `dorabotka` есть при включённой функции и нет при выключенной", async () => {
    const id = await job();
    const { editsView } = await import("@/lib/trial/repo-plan-status");
    expect(await editsView(id, KEY, DIR)).toMatchObject({ ok: true, version: 1, dorabotka: { ostalos: 2, sostoyanie: "net", versiya: 1 } });
    await ask(id);
    expect(await editsView(id, KEY, DIR)).toMatchObject({ dorabotka: { ostalos: 1, sostoyanie: "ochered" } });
    process.env.TRIAL_DORABOTKA = "0";
    expect(await editsView(id, KEY, DIR)).not.toHaveProperty("dorabotka");
    process.env.TRIAL_DORABOTKA = "1";
  });

  it("два одновременных одинаковых запроса — одна строка и одна очередь; два разных — один busy", async () => {
    const id = await job();
    const same = await Promise.all([ask(id, 1), ask(id, 1)]);
    expect(same.map((r) => r.status).sort()).toEqual([200, 202]);
    const id2 = await job();
    const two = await Promise.all([ask(id2, 1), ask(id2, 2)]);
    expect(two.map((r) => r.status).sort()).toEqual([202, 409]);
    expect(await pg`select 1 from trial_dorabotki where job_id = ${id2}`).toHaveLength(1);
  });
});
