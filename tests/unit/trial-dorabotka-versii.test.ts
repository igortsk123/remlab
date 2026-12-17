import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { trialDorabotkaDeloIn, trialDorabotkaStatus } from "@/contracts/trial-dorabotka";
import { deriveVersii, slotOfVersion, type VyborFact } from "@/lib/trial/dorabotka-versii";

// «Поправить рамкой» (Z44, К4б): версии плана для листалки (`versii`) и «выбрать версию» (`delo: "vybrat"`). Первая часть — чистый вывод версий без базы;
// вторая — на НАСТОЯЩЕЙ Postgres (только при TEST_DATABASE_URL): версии после правок, выбор 0→1→2→0, повтор, 409 при правке в работе, вторая правка после
// возврата, «Подтвердить планировку», ручные правки, «Принять / Вернуть / Отменить». Воркера К5 играет `finish`, ручную правку К9 — `manual`.

const sel = (nomer: number, versiya: number, izNomer: number | null, izVersiya: number | null, ruchnaya = false): VyborFact => ({ nomer, versiya, izNomer, izVersiya, ruchnaya });

describe("версии плана: чистый вывод", () => {
  it("нет удавшихся правок — пустой список и текущей версии нет", () => {
    expect(deriveVersii([], [], 1)).toEqual({ versii: [], tekushchaya: null });
  });

  it("одна правка: 0 — её база, 1 — результат (текущая); две правки — 0/1/2", () => {
    expect(deriveVersii([{ baza: 1, result: 2 }], [], 2).versii).toEqual([
      { nomer: 0, podpis: "iskhodnaya", versiya_tura: 1, tekushchaya: false },
      { nomer: 1, podpis: "pervaya", versiya_tura: 2, tekushchaya: true },
    ]);
    const two = deriveVersii([{ baza: 1, result: 2 }, { baza: 2, result: 3 }], [], 3);
    expect(two.versii.map((v) => [v.nomer, v.podpis, v.versiya_tura, v.tekushchaya])).toEqual([
      [0, "iskhodnaya", 1, false], [1, "pervaya", 2, false], [2, "vtoraya", 3, true]]);
    expect(two.tekushchaya).toBe(2);
    for (const v of two.versii) expect(trialDorabotkaStatus.safeParse({ ostalos: 0, sostoyanie: "net", versiya: 3, versii: [v] }).success).toBe(true);
  });

  it("выбор версии: новая получает свой номер, прежние остаются; ручная правка делает последний номер версии новее и ставит ruchnaya", () => {
    const edits = [{ baza: 1, result: 2 }, { baza: 2, result: 3 }];
    const a = deriveVersii(edits, [sel(0, 4, 2, 3)], 4);
    expect(a.versii.map((v) => [v.nomer, v.versiya_tura, v.tekushchaya])).toEqual([[0, 4, true], [1, 2, false], [2, 3, false]]);
    const hand = deriveVersii(edits, [sel(0, 4, 2, 3)], 5);   // номер 5 — «Сохранить» поверх версии 0
    expect(hand.versii[0]).toEqual({ nomer: 0, podpis: "iskhodnaya", versiya_tura: 5, tekushchaya: true, ruchnaya: true });
    expect(hand.versii.slice(1).every((v) => v.ruchnaya === undefined)).toBe(true);
    // ушли на 2, вернулись на 0: признак «правили руками» переехал на новый номер
    const back = deriveVersii(edits, [sel(0, 4, 2, 3), sel(2, 6, 0, 5), sel(0, 7, 2, 6, true)], 7);
    expect(back.versii[0]).toMatchObject({ nomer: 0, versiya_tura: 7, tekushchaya: true, ruchnaya: true });
    expect(back.versii[2]).toMatchObject({ nomer: 2, versiya_tura: 6 });
  });

  it("версия плана по номеру тура: до результата — база, после — результат, после выбора — выбранная", () => {
    const edits = [{ baza: 1, result: 3 }];
    expect(slotOfVersion([], [], 5)).toBeNull();
    expect(slotOfVersion(edits, [], 1)).toBe(0);
    expect(slotOfVersion(edits, [], 2)).toBe(0);
    expect(slotOfVersion(edits, [], 3)).toBe(1);
    expect(slotOfVersion(edits, [sel(0, 4, 1, 3)], 5)).toBe(0);
  });
});

describe("выбор версии: контракт тела", () => {
  const K = "K".repeat(22);
  const ok = (v: unknown) => trialDorabotkaDeloIn.safeParse(v).success;
  it("vybrat — только с nomer_versii 0|1|2; у остальных решений его нет; лишнее поле — отказ", () => {
    const b = { k: K, delo: "vybrat", nomer_versii: 0, request_id: "req-00000001" };
    expect(ok(b)).toBe(true);
    expect(ok({ ...b, nomer_versii: 2 })).toBe(true);
    expect(ok({ ...b, nomer_versii: 3 })).toBe(false);
    expect(ok({ ...b, nomer_versii: -1 })).toBe(false);
    expect(ok({ ...b, nomer_versii: 1.5 })).toBe(false);
    expect(ok({ ...b, nomer_versii: "1" })).toBe(false);
    expect(ok({ k: K, delo: "vybrat", request_id: "req-00000001" })).toBe(false);
    expect(ok({ ...b, extra: 1 })).toBe(false);
    for (const d of ["prinyat", "vernut", "otmenit"]) {
      expect(ok({ k: K, delo: d, request_id: "req-00000001" })).toBe(true);
      expect(ok({ k: K, delo: d, request_id: "req-00000001", nomer_versii: 0 })).toBe(false);
    }
    expect(ok({ k: K, delo: "udalit", request_id: "req-00000001" })).toBe(false);
  });
});

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-dorabotka-versii-${process.pid}`);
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
  return { status: r.status, body: (await r.json()) as Record<string, unknown> & { dorabotka?: { ostalos: number; sostoyanie: string; versiya: number; versii: Array<Record<string, unknown>> } } };
}
const jobRow = async (id: string) => (await pg`select bundle_version, result_version, bundle_hash from trial_jobs where id = ${id}`)[0]!;
const ask = async (id: string, n: number) => send(id, { k: KEY, baza: (await jobRow(id)).bundle_version, oblasti: [FRAME], request_id: rid(n) });
const delo = (id: string, d: string, n: number) => send(id, { k: KEY, delo: d, request_id: rid(n) });
const vybrat = (id: string, to: unknown, n: number, over: Record<string, unknown> = {}) => send(id, { k: KEY, delo: "vybrat", nomer_versii: to, request_id: rid(n), ...over });
const rebuildOf = async (id: string, n: number) => (await pg`select r.id, r.status from trial_dorabotki d join trial_rebuilds r on r.id = d.rebuild_id
  where d.job_id = ${id} and d.request_id = ${rid(n)}`)[0]!;
const status = async (id: string) => (await repo.dorabotkaStatusFor(id, (await jobRow(id)).bundle_version as number))!;
const text = async (id: string, v: number) => bundles.readBundle(DIR, id, v);
const shown = async (id: string) => text(id, (await jobRow(id)).bundle_version as number);

/** Воркер К5 закончил: публикация новой версии (как `publishRebuild`) и строка очереди `done`. */
async function finish(id: string, n: number, rev: number): Promise<number> {
  const next = ((await jobRow(id)).result_version as number) + 1;
  const t = bundle(id, rev);
  await bundles.writeBundle(DIR, id, next, t);
  await pg`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${sha(t)} where id = ${id}`;
  await pg`update trial_rebuilds set status = 'done', result_version = ${next} where id = ${(await rebuildOf(id, n)).id}`;
  return next;
}
/** Ручная правка «Сохранить» (К9): обычная публикация нового номера поверх показанной версии. */
async function manual(id: string, rev: number): Promise<number> {
  const next = ((await jobRow(id)).result_version as number) + 1;
  const t = bundle(id, rev);
  await bundles.writeBundle(DIR, id, next, t);
  await pg`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${sha(t)} where id = ${id}`;
  return next;
}
/** Две удавшиеся правки: номера тура 1 (исходная, rev 1) → 2 (rev 2) → 3 (rev 3); обе принятые. */
async function twoEdits(id: string, accept = true): Promise<void> {
  expect((await ask(id, 1)).status).toBe(202);
  await finish(id, 1, 2);
  expect((await delo(id, "prinyat", 1)).status).toBe(200);
  expect((await ask(id, 2)).status).toBe(202);
  await finish(id, 2, 3);
  if (accept) expect((await delo(id, "prinyat", 2)).status).toBe(200);
}
const view = (r: { body: { dorabotka?: { versii: Array<Record<string, unknown>> } } }) => r.body.dorabotka!.versii.map((v) => [v.nomer, v.versiya_tura, v.tekushchaya, v.ruchnaya ?? false]);

describe.skipIf(!URL)("выбор версии плана (real postgres)", () => {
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

  it("миграция 061 повторяется", async () => {
    const t = await fs.readFile(path.join(process.cwd(), "db/init/061-trial-dorabotka-vybor.sql"), "utf8");
    await pg.unsafe(t);
    await pg.unsafe(t);
  });

  it("правок нет — `versii` пустой; сбойная, отменённая и «позже» правки версий не дают", async () => {
    const id = await job();
    expect((await status(id)).versii).toEqual([]);
    expect((await ask(id, 1)).body.dorabotka!.versii).toEqual([]);
    await pg`update trial_rebuilds set status = 'failed', error_code = 'pozzhe' where id = ${(await rebuildOf(id, 1)).id}`;
    expect((await status(id)).versii).toEqual([]);
    expect((await ask(id, 2)).status).toBe(202);
    expect((await delo(id, "otmenit", 2)).body.dorabotka!.versii).toEqual([]);
    expect((await status(id)).versii).toEqual([]);
    expect((await vybrat(id, 0, 3))).toMatchObject({ status: 409, body: { error: "stale" } });   // версии 0 ещё нет
  });

  it("после 1-й и 2-й удавшейся правки: 0 = база первой, 1 и 2 = результаты, текущая — последняя; сбой между ними нумерацию не сдвигает", async () => {
    const id = await job();
    await ask(id, 1);
    expect((await status(id)).versii).toEqual([]);   // ещё не готово
    await finish(id, 1, 2);
    expect((await status(id)).versii).toEqual([
      { nomer: 0, podpis: "iskhodnaya", versiya_tura: 1, tekushchaya: false },
      { nomer: 1, podpis: "pervaya", versiya_tura: 2, tekushchaya: true }]);
    await delo(id, "prinyat", 1);
    await ask(id, 2);
    await pg`update trial_rebuilds set status = 'failed', error_code = 'pozzhe' where id = ${(await rebuildOf(id, 2)).id}`;
    expect((await status(id)).versii).toHaveLength(2);
    expect((await ask(id, 3)).status).toBe(202);   // сбой правку не тратит
    await finish(id, 3, 3);
    const s = await status(id);
    expect(s.versii!.map((v) => [v.nomer, v.podpis, v.versiya_tura, v.tekushchaya])).toEqual([[0, "iskhodnaya", 1, false], [1, "pervaya", 2, false], [2, "vtoraya", 3, true]]);
    expect(trialDorabotkaStatus.safeParse({ ostalos: s.ostalos, sostoyanie: s.sostoyanie, versiya: s.versiya, versii: s.versii }).success).toBe(true);
  });

  it("выбрать 0 → 1 → 2 → 0: каждый раз новый номер тура и байты выбранной версии, прежние версии целы, «Осталось» не меняется", async () => {
    const id = await job();
    await twoEdits(id);
    const before = await status(id);
    expect(before).toMatchObject({ ostalos: 0, sostoyanie: "net", versiya: 3 });
    const r0 = await vybrat(id, 0, 10);
    expect(r0).toMatchObject({ status: 200, body: { ok: true, repeated: false, nomer: 0, dorabotka: { ostalos: 0, sostoyanie: "net", versiya: 4 } } });
    expect(view(r0)).toEqual([[0, 4, true, false], [1, 2, false, false], [2, 3, false, false]]);
    expect(await shown(id)).toBe(bundle(id, 1));
    const r1 = await vybrat(id, 1, 11);
    expect(r1.body.dorabotka).toMatchObject({ versiya: 5, ostalos: 0 });
    expect(view(r1)).toEqual([[0, 4, false, false], [1, 5, true, false], [2, 3, false, false]]);
    expect(await shown(id)).toBe(bundle(id, 2));
    const r2 = await vybrat(id, 2, 12);
    expect(view(r2)).toEqual([[0, 4, false, false], [1, 5, false, false], [2, 6, true, false]]);
    expect(await shown(id)).toBe(bundle(id, 3));
    const r3 = await vybrat(id, 0, 13);
    expect(r3.body.dorabotka).toMatchObject({ versiya: 7, ostalos: 0 });
    expect(view(r3)).toEqual([[0, 7, true, false], [1, 5, false, false], [2, 6, false, false]]);
    expect(await shown(id)).toBe(bundle(id, 1));
    // номера только растут, ни одна версия не потеряна: каждый номер тура хранит своё (исходная версия 1 уже убрана публикацией — её отдал снимок)
    const j = await jobRow(id);
    expect([j.bundle_version, j.result_version, j.bundle_hash]).toEqual([7, 7, sha(bundle(id, 1))]);
    expect(await text(id, 1)).toBeNull();
    expect(await text(id, 6)).toBe(bundle(id, 3));
    expect((await status(id)).versii).toEqual(r3.body.dorabotka!.versii);   // GET edits видит то же, что ответ
  });

  it("повтор того же request_id — тот же ответ без нового номера; выбор уже текущей версии — repeated, номер не растёт", async () => {
    const id = await job();
    await twoEdits(id);
    expect((await vybrat(id, 1, 20)).body).toMatchObject({ repeated: false, dorabotka: { versiya: 4 } });
    expect((await vybrat(id, 1, 20))).toMatchObject({ status: 200, body: { repeated: true, dorabotka: { versiya: 4 } } });
    expect((await vybrat(id, 1, 21))).toMatchObject({ status: 200, body: { repeated: true, nomer: 1, dorabotka: { versiya: 4 } } });
    expect((await jobRow(id)).bundle_version).toBe(4);
    expect(await pg`select 1 from trial_dorabotka_vybor where job_id = ${id}`).toHaveLength(1);
  });

  it("правка рамкой в очереди или идёт — 409 idet_pravka, ничего не меняется; после сбоя выбирать можно", async () => {
    const id = await job();
    await ask(id, 1);
    await finish(id, 1, 2);
    await delo(id, "prinyat", 1);
    await ask(id, 2);
    expect(await vybrat(id, 0, 30)).toMatchObject({ status: 409, body: { ok: false, error: "idet_pravka" } });
    await pg`update trial_rebuilds set status = 'running' where id = ${(await rebuildOf(id, 2)).id}`;
    expect(await vybrat(id, 0, 31)).toMatchObject({ status: 409, body: { error: "idet_pravka" } });
    expect((await jobRow(id)).bundle_version).toBe(2);
    await pg`update trial_rebuilds set status = 'failed', error_code = 'x' where id = ${(await rebuildOf(id, 2)).id}`;
    expect(await vybrat(id, 0, 32)).toMatchObject({ status: 200, body: { repeated: false, dorabotka: { versiya: 3 } } });
  });

  it("вторая правка после возврата на 0: идёт от текущей версии, нумерация версий по порядку удавшихся правок", async () => {
    const id = await job();
    await ask(id, 1);
    await finish(id, 1, 2);
    await delo(id, "prinyat", 1);
    const back = await vybrat(id, 0, 40);   // вернулись на исходную: номер 3
    expect(view(back)).toEqual([[0, 3, true, false], [1, 2, false, false]]);
    expect(await ask(id, 2)).toMatchObject({ status: 202, body: { dorabotka: { ostalos: 0, sostoyanie: "ochered" } } });
    expect(await pg`select baza_version from trial_dorabotki where job_id = ${id} and nomer = 2`).toMatchObject([{ baza_version: 3 }]);
    await finish(id, 2, 9);   // номер 4
    const s = await status(id);
    expect(s.versii!.map((v) => [v.nomer, v.podpis, v.versiya_tura, v.tekushchaya])).toEqual([[0, "iskhodnaya", 3, false], [1, "pervaya", 2, false], [2, "vtoraya", 4, true]]);
    expect(await shown(id)).toBe(bundle(id, 9));
    // все три версии выбираются и отдают своё
    expect(await vybrat(id, 1, 41)).toMatchObject({ status: 200 });
    expect(await shown(id)).toBe(bundle(id, 2));
    expect(await vybrat(id, 0, 42)).toMatchObject({ status: 200 });
    expect(await shown(id)).toBe(bundle(id, 1));
    expect(await vybrat(id, 2, 43)).toMatchObject({ status: 200 });
    expect(await shown(id)).toBe(bundle(id, 9));
  });

  it("готовый, но не принятый результат: выбор другой версии принимает его (правка не возвращается, запрос не висит busy)", async () => {
    const id = await job();
    await ask(id, 1);
    await finish(id, 1, 2);
    expect((await status(id)).sostoyanie).toBe("gotovo");
    const r = await vybrat(id, 0, 50);
    expect(r.body.dorabotka).toMatchObject({ ostalos: 1, sostoyanie: "net", versiya: 3 });
    expect(await pg`select reshenie from trial_dorabotki where job_id = ${id}`).toMatchObject([{ reshenie: "prinyato" }]);
    expect((await ask(id, 2)).status).toBe(202);
  });

  it("«Подтвердить планировку» берёт выбранную версию; после него выбор — 409 uzhe_podtverzhdeno, остальные решения по-прежнему zakryto", async () => {
    const id = await job();
    await twoEdits(id);
    expect((await vybrat(id, 0, 60)).status).toBe(200);
    const { askConfirm } = await import("@/lib/trial/repo-confirm");
    const c = await askConfirm(id, { k: KEY, request_id: "confirm-0001", base_version: 4, rooms_ok: [] }, DIR);
    expect(c).toMatchObject({ ok: true });
    // подтверждение собрано поверх текущей (выбранной) версии: её номер и её байты — исходные
    expect(await pg`select base_version from trial_rebuilds where job_id = ${id} and request_id = 'confirm-0001'`).toMatchObject([{ base_version: 4 }]);
    expect(await shown(id)).toBe(bundle(id, 1));
    expect(await vybrat(id, 2, 61)).toMatchObject({ status: 409, body: { ok: false, error: "uzhe_podtverzhdeno" } });
    expect(await delo(id, "prinyat", 1)).toMatchObject({ status: 200, body: { repeated: true } });
    expect(await ask(id, 3)).toMatchObject({ status: 403, body: { error: "zakryto" } });
    expect((await jobRow(id)).bundle_version).toBe(4);
  });

  it("«Принять / Вернуть / Отменить» работают как раньше; после «Вернуть» версия правки остаётся в листалке", async () => {
    const id = await job();
    await ask(id, 1);
    await finish(id, 1, 2);
    const v = await delo(id, "vernut", 1);   // назад на исходную: номер 3
    expect(v).toMatchObject({ status: 200, body: { ok: true, repeated: false, dorabotka: { versiya: 3, ostalos: 1, sostoyanie: "net" } } });
    expect(view(v)).toEqual([[0, 3, true, false], [1, 2, false, false]]);
    expect(await shown(id)).toBe(bundle(id, 1));
    expect((await delo(id, "vernut", 1)).body.repeated).toBe(true);
    expect(await vybrat(id, 1, 70)).toMatchObject({ status: 200, body: { dorabotka: { versiya: 4 } } });   // результат правки доступен и после «Вернуть»
    expect(await shown(id)).toBe(bundle(id, 2));
    const o = await job();
    await ask(o, 1);
    expect(await delo(o, "otmenit", 1)).toMatchObject({ status: 200, body: { dorabotka: { versiya: 1, versii: [] } } });
    expect((await jobRow(o)).bundle_version).toBe(1);
  });

  it("ручная правка не добавляет версию: у версии новый номер тура и ruchnaya; счётчик тот же; 2 → 0 возвращает 0 с ручными правками", async () => {
    const id = await job();
    await twoEdits(id);
    await vybrat(id, 0, 80);                       // номер 4
    expect(await manual(id, 100)).toBe(5);         // «Сохранить» поверх версии 0
    const s = await status(id);
    expect(s).toMatchObject({ ostalos: 0, sostoyanie: "net", versiya: 5 });
    expect(s.versii!.map((v) => [v.nomer, v.versiya_tura, v.tekushchaya, v.ruchnaya ?? false])).toEqual([[0, 5, true, true], [1, 2, false, false], [2, 3, false, false]]);
    const to2 = await vybrat(id, 2, 81);           // уходим: ручная версия 0 хранится, номер 5
    expect(view(to2)).toEqual([[0, 5, false, true], [1, 2, false, false], [2, 6, true, false]]);
    expect(await shown(id)).toBe(bundle(id, 3));
    const back = await vybrat(id, 0, 82);
    expect(await shown(id)).toBe(bundle(id, 100));
    expect(view(back)).toEqual([[0, 7, true, true], [1, 2, false, false], [2, 6, false, false]]);
    expect(await pg`select count(*)::int as n from trial_dorabotki where job_id = ${id}`).toMatchObject([{ n: 2 }]);
    expect(await manual(id, 101)).toBe(8);   // и снова руками: тот же слот, новый номер
    expect((await status(id)).versii![0]).toMatchObject({ nomer: 0, versiya_tura: 8, tekushchaya: true, ruchnaya: true });
  });

  it("ключ: чужой или без права — 403; тело не по контракту — 422; выключено — 404", async () => {
    const id = await job();
    await twoEdits(id);
    expect(await send(id, { k: "X".repeat(22), delo: "vybrat", nomer_versii: 0, request_id: rid(90) })).toMatchObject({ status: 403 });
    expect(await vybrat(id, 3, 91)).toMatchObject({ status: 422, body: { error: "bad_request" } });
    expect(await send(id, { k: KEY, delo: "vybrat", request_id: rid(92) })).toMatchObject({ status: 422 });
    expect(await send(id, { k: KEY, delo: "prinyat", nomer_versii: 0, request_id: rid(1) })).toMatchObject({ status: 422 });
    const off = await repo.decideDorabotka(id, { k: KEY, delo: "vybrat", nomer_versii: 0, request_id: rid(93) }, DIR, PIN, {});
    expect(off).toMatchObject({ ok: false, status: 404 });
    expect((await jobRow(id)).bundle_version).toBe(3);
  });
});
