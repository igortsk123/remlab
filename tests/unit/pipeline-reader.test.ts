import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { FUTURE_SLACK_MIN, judgeAge, readPhrase, readPipelineMagaziny, readPipelineProduct, readPipelineState, readPipelineTovary, worstStatus, type PipelineRead } from "@/lib/admin/pipeline-reader";
import { MAGAZINY_FILE, resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";
import { FIDY_STALE_H, TOVARY_STALE_H } from "@/lib/admin/magaziny/view";

// Чтение подготовленного состояния (план Астры №1003, Z4160): «нет», «повреждено», «устарело» и «свежее» — четыре разных ответа; данные устаревшего не прячутся.
// Файлы — примеры снимка c3 из tests/fixtures/magaziny (время снимка 2026-12-29T16:07:14Z); время «сейчас» подставляем, настоящих часов тут нет.

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const T0 = Date.parse("2026-12-29T16:07:14Z");   // время снимка
const HOUR = 3_600_000;
const HOFF = 900001;
const HOFF_ID = "900001_80412311";

let tmp: string;
let n = 0;
beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "pipeline-reader-"));
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(() => resetSnapshotCache());

/** Своя папка снимка: копии примеров; `patch` правит разобранный JSON файла до записи. */
async function dirWith(patch: Record<string, (j: Record<string, unknown>) => void> = {}, skip: string[] = []): Promise<string> {
  const dir = path.join(tmp, `d${++n}`);
  await fs.mkdir(dir, { recursive: true });
  for (const f of [MAGAZINY_FILE, tovaryFile(HOFF), tovaryFile(99272)]) {
    if (skip.includes(f)) continue;
    const j = JSON.parse(await fs.readFile(path.join(FIX, f), "utf8")) as Record<string, unknown>;
    patch[f]?.(j);
    await fs.writeFile(path.join(dir, f), JSON.stringify(j));
  }
  return dir;
}
const at = (ms: number) => new Date(ms).toISOString();

describe("judgeAge: давность по времени снимка", () => {
  it("порог строгий: ровно на пороге ещё свежий, на миллисекунду позже — старый", () => {
    expect(judgeAge(at(T0), T0 + 3 * HOUR, 3)).toMatchObject({ kind: "ok", ageMin: 180 });
    expect(judgeAge(at(T0), T0 + 3 * HOUR + 1, 3)).toMatchObject({ kind: "stale" });
  });
  it("возраст в минутах, время отдаётся ISO UTC; время с поясом и с пробелом разбирается", () => {
    expect(judgeAge("2026-12-29T16:07:14+00:00", T0 + 90 * 60_000, 3)).toEqual({ kind: "ok", iso: "2026-12-29T16:07:14.000Z", ageMin: 90 });
    expect(judgeAge("2026-12-29 18:07:14+02", T0, 3)).toMatchObject({ kind: "ok", iso: "2026-12-29T16:07:14.000Z" });
  });
  it("минуты округляются ВНИЗ: 90 мин 30 с — это 90, а не 91 (и не «по-школьному»: 90 мин 59 с — тоже 90)", () => {
    expect(judgeAge(at(T0), T0 + 90 * 60_000 + 30_000, 3)).toMatchObject({ kind: "ok", ageMin: 90 });
    expect(judgeAge(at(T0), T0 + 90 * 60_000 + 59_999, 3)).toMatchObject({ kind: "ok", ageMin: 90 });
    expect(judgeAge(at(T0), T0 + 90 * 60_000 + 1, 3)).toMatchObject({ kind: "ok", ageMin: 90 });
    expect(judgeAge(at(T0), T0 + 29_000, 3)).toMatchObject({ kind: "ok", ageMin: 0 });
  });
  it("нет времени или не время — bad_time, а не «устарел» и не «свежий»", () => {
    for (const v of [null, undefined, "", "вчера", "2026-13-45", "31.12.2026"]) expect(judgeAge(v, T0, 3), String(v)).toEqual({ kind: "bad_time" });
  });
  it("из будущего: в пределах допуска — возраст 0 и свежий; дальше допуска — не свежий, а «время не то»", () => {
    expect(judgeAge(at(T0), T0 - (FUTURE_SLACK_MIN - 1) * 60_000, 3)).toMatchObject({ kind: "ok", ageMin: 0 });
    expect(judgeAge(at(T0), T0 - (FUTURE_SLACK_MIN + 1) * 60_000, 3)).toEqual({ kind: "time_in_future", iso: at(T0) });
  });
});

describe("магазины: нет / повреждён / старый / свежий", () => {
  it("свежий: данные, время снимка и порог часов", async () => {
    const r = await readPipelineMagaziny({ dir: await dirWith(), now: T0 + HOUR });
    expect(r).toMatchObject({ status: "ok", sdelano: at(T0), ageMin: 60, staleAfterH: FIDY_STALE_H });
    if (r.status === "ok") expect(r.data.magaziny.length).toBeGreaterThan(0);
  });
  it("старый: данные ОТДАНЫ, статус stale (цифры не прячем), порог у магазинов 3 ч", async () => {
    const dir = await dirWith();
    const r = await readPipelineMagaziny({ dir, now: T0 + FIDY_STALE_H * HOUR + 60_000 });
    expect(r.status).toBe("stale");
    if (r.status === "stale") {
      expect(r.data.magaziny.length).toBeGreaterThan(0);
      expect(r.ageMin).toBe(FIDY_STALE_H * 60 + 1);
    }
    expect((await readPipelineMagaziny({ dir, now: T0 + FIDY_STALE_H * HOUR })).status, "ровно на пороге").toBe("ok");
  });
  it("файла нет (и папки нет) — missing/no_file, не «битый» и не «устарел»", async () => {
    expect(await readPipelineMagaziny({ dir: await dirWith({}, [MAGAZINY_FILE]), now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    expect(await readPipelineMagaziny({ dir: path.join(tmp, "net-takoj-papki"), now: T0 })).toEqual({ status: "missing", reason: "no_file" });
  });
  it("на месте файла лежит папка или в файле мусор или не та схема — broken/bad_file, не «нет»", async () => {
    const d1 = await dirWith({}, [MAGAZINY_FILE]);
    await fs.mkdir(path.join(d1, MAGAZINY_FILE));
    expect(await readPipelineMagaziny({ dir: d1, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
    const d2 = await dirWith();
    await fs.writeFile(path.join(d2, MAGAZINY_FILE), "{не json");
    expect(await readPipelineMagaziny({ dir: d2, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
    const d3 = await dirWith();
    await fs.writeFile(path.join(d3, MAGAZINY_FILE), JSON.stringify({ sdelano: at(T0), magaziny: "не список" }));
    expect(await readPipelineMagaziny({ dir: d3, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
  });
  it("время в файле не время — broken/bad_time; время из будущего — broken/time_in_future", async () => {
    expect(await readPipelineMagaziny({ dir: await dirWith({ [MAGAZINY_FILE]: (j) => { j.sdelano = "вчера вечером"; } }), now: T0 })).toEqual({ status: "broken", reason: "bad_time" });
    expect(await readPipelineMagaziny({ dir: await dirWith(), now: T0 - 3 * HOUR })).toEqual({ status: "broken", reason: "time_in_future" });
  });
  it("минуты давности доходят до ответа читателя тоже вниз: 90 мин 30 с назад — ageMin 90", async () => {
    const r = await readPipelineMagaziny({ dir: await dirWith(), now: T0 + 90 * 60_000 + 30_000 });
    expect(r).toMatchObject({ status: "ok", ageMin: 90 });
  });
  it("файл появился позже — следующий вопрос видит его (ответ «нет» не запоминается)", async () => {
    const dir = await dirWith({}, [MAGAZINY_FILE]);
    expect((await readPipelineMagaziny({ dir, now: T0 })).status).toBe("missing");
    await fs.copyFile(path.join(FIX, MAGAZINY_FILE), path.join(dir, MAGAZINY_FILE));
    expect((await readPipelineMagaziny({ dir, now: T0 })).status).toBe("ok");
  });
});

describe("товары магазина: свои пороги и свои причины", () => {
  it("у товаров порог 26 ч, не 3: через 5 часов магазины уже старые, товары ещё свежие", async () => {
    const dir = await dirWith();
    const now = T0 + 5 * HOUR;
    expect((await readPipelineMagaziny({ dir, now })).status).toBe("stale");
    const t = await readPipelineTovary(HOFF, { dir, now });
    expect(t).toMatchObject({ status: "ok", staleAfterH: TOVARY_STALE_H });
    expect((await readPipelineTovary(HOFF, { dir, now: T0 + TOVARY_STALE_H * HOUR + 1 })).status).toBe("stale");
  });
  it("старые товары отдаются вместе с данными", async () => {
    const r = await readPipelineTovary(HOFF, { dir: await dirWith(), now: T0 + 30 * HOUR });
    expect(r.status).toBe("stale");
    if (r.status === "stale") {
      expect(r.data.tovary.length).toBe(7);   // в файле 8 строк, одна не по схеме — читатель её пропускает (как и экран «Магазины»)
      expect(r.data.poId.has(HOFF_ID)).toBe(true);
    }
  });
  it("нет файла магазина — missing/no_file; не тот номер магазина (отрицательный, дробный, не число) — bad_mid и в файлы не лезет", async () => {
    expect(await readPipelineTovary(555, { dir: await dirWith(), now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    for (const mid of [-1, 1.5, Number.NaN, Number.MAX_SAFE_INTEGER + 2]) expect(await readPipelineTovary(mid, { dir: await dirWith(), now: T0 }), String(mid)).toEqual({ status: "missing", reason: "bad_mid" });
  });
  it("битый файл товаров — broken/bad_file; время «из будущего» — broken/time_in_future", async () => {
    const dir = await dirWith();
    await fs.writeFile(path.join(dir, tovaryFile(HOFF)), "[]");
    expect(await readPipelineTovary(HOFF, { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
    expect(await readPipelineTovary(99272, { dir, now: T0 - 2 * HOUR })).toEqual({ status: "broken", reason: "time_in_future" });
  });
});

describe("один товар по номеру", () => {
  it("находит строку товара; свежесть берётся у файла его магазина", async () => {
    const r = await readPipelineProduct(HOFF_ID, { dir: await dirWith(), now: T0 + 2 * HOUR });
    expect(r).toMatchObject({ status: "ok", ageMin: 120, staleAfterH: TOVARY_STALE_H });
    if (r.status === "ok") expect(r.data.model_id).toBe(HOFF_ID);
  });
  it("чужой магазин не подсовывается: номер с другим mid берёт файл ТОГО магазина", async () => {
    const r = await readPipelineProduct("99272_5001", { dir: await dirWith(), now: T0 });
    expect(r.status).toBe("ok");
    if (r.status === "ok") expect(r.data.model_id).toBe("99272_5001");
    expect(await readPipelineProduct("99272_80412311", { dir: await dirWith(), now: T0 })).toEqual({ status: "missing", reason: "no_product", snapshotStale: false });
  });
  it("старый снимок: товар найден — stale с данными; не найден — no_product и snapshotStale=true (возможно, появился позже)", async () => {
    const dir = await dirWith();
    const now = T0 + 30 * HOUR;
    const найден = await readPipelineProduct(HOFF_ID, { dir, now });
    expect(найден.status).toBe("stale");
    expect(await readPipelineProduct("900001_net-takogo", { dir, now })).toEqual({ status: "missing", reason: "no_product", snapshotStale: true });
    expect(await readPipelineProduct("900001_net-takogo", { dir, now: T0 + HOUR })).toEqual({ status: "missing", reason: "no_product", snapshotStale: false });
  });
  it("номер не того вида — bad_product_id; файла магазина нет — no_file; файл битый — bad_file (причины файла не теряются)", async () => {
    const dir = await dirWith();
    for (const id of ["", "abc", "0_1", "900001", "900001_", "900001_a b", "-5_x"]) expect(await readPipelineProduct(id, { dir, now: T0 }), id).toEqual({ status: "missing", reason: "bad_product_id" });
    expect(await readPipelineProduct("777_1", { dir, now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    await fs.writeFile(path.join(dir, tovaryFile(99272)), "мусор");
    expect(await readPipelineProduct("99272_5001", { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
  });
});

// Z4424: «нет файла» и «файл есть, но нельзя прочитать» — разные ответы, и различие — цель читателя. Ошибка доступа (нет прав) — это «есть, но нельзя» (broken), не «нет» (missing).
// Права (chmod) не действуют на владельца-root: там тесты пропускаются с причиной (на cpu1 и в CI тесты идут не под root).
const ROOT = typeof process.getuid === "function" && process.getuid() === 0;
const NO_RIGHTS = " [пропуск, если запуск под root: chmod 000 на него не действует — отказа доступа не будет]";

describe("нет прав: «нельзя прочитать» — это broken, а не «файла нет»", () => {
  it.skipIf(ROOT)("файл без прав (chmod 000): broken/bad_file, не missing" + NO_RIGHTS, async () => {
    const dir = await dirWith();
    const file = path.join(dir, MAGAZINY_FILE);
    await fs.chmod(file, 0o000);
    try {
      expect(await readPipelineMagaziny({ dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
      await fs.chmod(path.join(dir, tovaryFile(HOFF)), 0o000);
      expect(await readPipelineTovary(HOFF, { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
      expect(await readPipelineProduct(HOFF_ID, { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
    } finally {
      await fs.chmod(file, 0o600);
      await fs.chmod(path.join(dir, tovaryFile(HOFF)), 0o600);
    }
  });
  it.skipIf(ROOT)("папка без права входа (chmod 000; «узнать, есть ли файл» сама даёт EACCES): broken/bad_file, не missing" + NO_RIGHTS, async () => {
    const dir = await dirWith();
    await fs.chmod(dir, 0o000);
    try {
      expect(await readPipelineMagaziny({ dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
      expect(await readPipelineTovary(HOFF, { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
      expect(await readPipelineProduct(HOFF_ID, { dir, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
      const st = await readPipelineState(HOFF, { dir, now: T0 });
      expect([st.magaziny.status, st.tovary.status, st.worst]).toEqual(["broken", "broken", "broken"]);
      expect(readPhrase(st.magaziny)).toContain("повреждён");
      expect(readPhrase(st.magaziny)).not.toContain("ещё нет");
    } finally {
      await fs.chmod(dir, 0o700);
    }
  });
  it("контроль «нет» остаётся «нет»: если вместо папки снимка лежит обычный файл (ENOTDIR) или папки нет (ENOENT) — missing/no_file, не broken", async () => {
    const notDir = path.join(tmp, `ne-papka-${++n}`);
    await fs.writeFile(notDir, "я файл, а не папка");
    expect(await readPipelineMagaziny({ dir: notDir, now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    expect(await readPipelineTovary(HOFF, { dir: notDir, now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    expect(await readPipelineMagaziny({ dir: path.join(tmp, "net-papki-vovse"), now: T0 })).toEqual({ status: "missing", reason: "no_file" });
  });
});

describe("состояние магазина целиком и слова для экрана", () => {
  it("общая оценка — самая плохая из двух; порядок: свежее < старое < нет < повреждено", async () => {
    const dir = await dirWith();
    expect((await readPipelineState(HOFF, { dir, now: T0 + HOUR })).worst).toBe("ok");
    const st = await readPipelineState(HOFF, { dir, now: T0 + 5 * HOUR });
    expect([st.magaziny.status, st.tovary.status, st.worst]).toEqual(["stale", "ok", "stale"]);
    expect((await readPipelineState(555, { dir, now: T0 + 5 * HOUR })).worst, "магазины старые, файла товаров нет").toBe("missing");
    await fs.writeFile(path.join(dir, MAGAZINY_FILE), "{");
    expect((await readPipelineState(555, { dir, now: T0 })).worst, "магазины повреждены, товаров нет").toBe("broken");
    const r = (status: PipelineRead<unknown>["status"]): PipelineRead<unknown> =>
      status === "ok" || status === "stale" ? { status, data: 0, sdelano: "", ageMin: 0, staleAfterH: 1 } : status === "missing" ? { status, reason: "no_file" } : { status, reason: "bad_file" };
    expect(worstStatus([])).toBe("ok");
    expect(worstStatus([r("stale"), r("ok")])).toBe("stale");
    expect(worstStatus([r("missing"), r("stale")])).toBe("missing");
    expect(worstStatus([r("broken"), r("missing"), r("stale")])).toBe("broken");
  });
  it("фраза для экрана у «нет», «повреждён», «устарел» и «свежий» разная, у устаревшего — сколько часов назад", async () => {
    const dir = await dirWith();
    const свежий = readPhrase(await readPipelineMagaziny({ dir, now: T0 + HOUR }));
    const старый = readPhrase(await readPipelineMagaziny({ dir, now: T0 + 4 * HOUR }));
    const нет = readPhrase(await readPipelineTovary(555, { dir, now: T0 }));
    await fs.writeFile(path.join(dir, tovaryFile(99272)), "{");
    const битый = readPhrase(await readPipelineTovary(99272, { dir, now: T0 }));
    expect(new Set([свежий, старый, нет, битый]).size).toBe(4);
    expect(свежий).toBe("Данные свежие");
    expect(старый).toBe("Данные устарели: обновлены 4 ч назад (норма — до 3 ч)");
    expect(нет).toContain("ещё нет");
    expect(битый).toContain("повреждён");
    expect(readPhrase({ status: "stale", data: 0, sdelano: "", ageMin: 25, staleAfterH: 0 })).toBe("Данные устарели: обновлены 25 мин назад (норма — до 0 ч)");
    expect(readPhrase({ status: "missing", reason: "no_product", snapshotStale: true })).toContain("устарели");
    expect(readPhrase({ status: "missing", reason: "no_product", snapshotStale: false })).not.toContain("устарели");
  });
});
