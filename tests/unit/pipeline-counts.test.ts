import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type { SnimokTovar } from "@/contracts/magaziny";
import { countProducts, countsAgree, firstOpenStage, groupOf, readPipelineCounts, reconcile } from "@/lib/admin/pipeline-counts";
import { MAGAZINY_FILE, resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";

// Счётчики по магазину (план Астры №1004, Z4161): поступившие = готовые + ждущие + остановленные + «не нужна», сверка со строкой магазина в списке.
// Чистые функции — на своих строках; чтение — на примерах снимка c3 (tests/fixtures/magaziny, снимок 2026-12-29T16:07:14Z; магазин hoff — 7 годных строк).

type Znak = "ok" | "fail" | "wip" | "wait" | "na";
const ST = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
/** Строка товара: только то, что читает подсчёт (состояние и знаки этапов). */
function row(sostoyanie: SnimokTovar["sostoyanie"], znaks: [Znak, Znak, Znak, Znak, Znak]): SnimokTovar {
  const stadii = Object.fromEntries(ST.map((s, i) => [s, { znak: znaks[i], prichina: "", s: null }]));
  return { sostoyanie, stadii } as unknown as SnimokTovar;
}
const OK5: [Znak, Znak, Znak, Znak, Znak] = ["ok", "ok", "ok", "ok", "ok"];
const READY = row("model_est", OK5);
const WAIT_MODEL = row("goden_net_modeli", ["ok", "ok", "ok", "ok", "wip"]);
const STOP_VYBOR = row("ne_goden", ["fail", "wait", "wait", "wait", "wait"]);
const STOP_MODEL = row("ne_goden", ["ok", "ok", "ok", "ok", "fail"]);
const STOP_GAB = row("ne_goden", ["ok", "ok", "fail", "wait", "wait"]);
const NOT_NEEDED = row("ne_nuzhna", ["ok", "ok", "ok", "ok", "na"]);

describe("группа и этап товара", () => {
  it("каждое состояние снимка — своя группа", () => {
    expect([READY, WAIT_MODEL, STOP_VYBOR, NOT_NEEDED].map(groupOf)).toEqual(["ready", "waiting", "stopped", "not_needed"]);
  });
  it("первый не пройденный этап: «в работе», «не прошёл», «не дошёл» — открыты; «ok» и «не нужна» — нет; всё пройдено — null", () => {
    expect(firstOpenStage(STOP_GAB)).toBe("gabarity");
    expect(firstOpenStage(WAIT_MODEL)).toBe("model");
    expect(firstOpenStage(row("ne_goden", ["ok", "wait", "ok", "ok", "ok"]))).toBe("zagruzka");
    expect(firstOpenStage(row("ne_goden", ["na", "ok", "ok", "ok", "fail"]))).toBe("model");
    expect(firstOpenStage(NOT_NEEDED)).toBeNull();
    expect(firstOpenStage(READY)).toBeNull();
  });
});

describe("countProducts: итоги сходятся", () => {
  const rows = [READY, READY, READY, WAIT_MODEL, WAIT_MODEL, STOP_VYBOR, STOP_VYBOR, STOP_MODEL, STOP_GAB, NOT_NEEDED];
  it("поступило = готовые + ждущие + остановленные + не нужна, по группам верные числа", () => {
    const c = countProducts(rows);
    expect(c).toMatchObject({ arrived: 10, ready: 3, waiting: 2, stopped: 4, notNeeded: 1 });
    expect(c.ready + c.waiting + c.stopped + c.notNeeded).toBe(c.arrived);
    expect(countsAgree(c)).toBe(true);
  });
  it("где стоят: по первому не пройденному этапу, сумма по этапам = число ждущих / остановленных", () => {
    const c = countProducts(rows);
    expect(c.waitingAt).toEqual({ vybor: 0, zagruzka: 0, gabarity: 0, stili: 0, model: 2, none: 0 });
    expect(c.stoppedAt).toEqual({ vybor: 2, zagruzka: 0, gabarity: 1, stili: 0, model: 1, none: 0 });
    const sum = (o: Record<string, number>) => Object.values(o).reduce((a, b) => a + b, 0);
    expect(sum(c.waitingAt)).toBe(c.waiting);
    expect(sum(c.stoppedAt)).toBe(c.stopped);
  });
  it("остановлен, но ни один этап не «не прошёл» — в отдельную строку none, не теряется", () => {
    const c = countProducts([row("ne_goden", OK5), row("goden_net_modeli", OK5)]);
    expect(c).toMatchObject({ stopped: 1, waiting: 1 });
    expect([c.stoppedAt.none, c.waitingAt.none]).toEqual([1, 1]);
  });
  it("«готов», но этап не пройден — считается готовым и отдельно выносится (слову снимка не противим, но не прячем)", () => {
    const c = countProducts([row("model_est", ["fail", "wait", "wait", "wait", "ok"]), READY]);
    expect(c).toMatchObject({ ready: 2, readyWithOpenStage: 1 });
  });
  it("пустой магазин: всё по нулям и сходится", () => {
    const c = countProducts([]);
    expect(c).toMatchObject({ arrived: 0, ready: 0, waiting: 0, stopped: 0, notNeeded: 0 });
    expect(countsAgree(c)).toBe(true);
  });
  it("countsAgree ловит неверные итоги: лишний товар в группе, потерянный товар, неразложенные по этапам", () => {
    const c = countProducts([READY, WAIT_MODEL, STOP_VYBOR, NOT_NEEDED]);
    expect(countsAgree(c)).toBe(true);
    expect(countsAgree({ ...c, ready: c.ready + 1 })).toBe(false);
    expect(countsAgree({ ...c, arrived: c.arrived + 1 })).toBe(false);
    expect(countsAgree({ ...c, notNeeded: 0 })).toBe(false);
    expect(countsAgree({ ...c, waitingAt: { ...c.waitingAt, model: 0 } })).toBe(false);
    expect(countsAgree({ ...c, stoppedAt: { ...c.stoppedAt, vybor: 2 } })).toBe(false);
  });
});

describe("reconcile: сверка со строкой магазина", () => {
  const c = countProducts([READY, WAIT_MODEL, STOP_VYBOR, STOP_MODEL, NOT_NEEDED]);
  const list = { tovarov: 5, sostoyaniya: { model_est: 1, goden_net_modeli: 1, ne_goden: 2, ne_nuzhna: 1 } };
  it("совпало — пусто", () => {
    expect(reconcile(c, list)).toEqual([]);
  });
  it("каждое поле сверяется отдельно и называется по-своему", () => {
    expect(reconcile(c, { ...list, tovarov: 6 })).toEqual([{ field: "arrived", fromProducts: 5, fromList: 6 }]);
    expect(reconcile(c, { ...list, sostoyaniya: { ...list.sostoyaniya, model_est: 2 } })).toEqual([{ field: "ready", fromProducts: 1, fromList: 2 }]);
    expect(reconcile(c, { ...list, sostoyaniya: { ...list.sostoyaniya, goden_net_modeli: 0 } })).toEqual([{ field: "waiting", fromProducts: 1, fromList: 0 }]);
    expect(reconcile(c, { ...list, sostoyaniya: { ...list.sostoyaniya, ne_goden: 3 } })).toEqual([{ field: "stopped", fromProducts: 2, fromList: 3 }]);
    expect(reconcile(c, { ...list, sostoyaniya: { ...list.sostoyaniya, ne_nuzhna: 9 } })).toEqual([{ field: "notNeeded", fromProducts: 1, fromList: 9 }]);
  });
});

// ── чтение настоящих файлов ──────────────────────────────────────────────────

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const T0 = Date.parse("2026-12-29T16:07:14Z");
const HOUR = 3_600_000;
const HOFF = 900001;
let tmp: string;
let n = 0;
beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "pipeline-counts-"));
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(() => resetSnapshotCache());

/** Папка снимка: копии примеров; в списке магазинов hoff подгоняется под 7 годных строк файла, если не сказано иное. */
async function dirWith(patch: (m: Record<string, unknown>[]) => Record<string, unknown>[] | void = () => undefined, skip: string[] = []): Promise<string> {
  const dir = path.join(tmp, `d${++n}`);
  await fs.mkdir(dir, { recursive: true });
  for (const f of [MAGAZINY_FILE, tovaryFile(HOFF)]) {
    if (skip.includes(f)) continue;
    const j = JSON.parse(await fs.readFile(path.join(FIX, f), "utf8")) as Record<string, unknown>;
    if (f === MAGAZINY_FILE) {
      const list = j.magaziny as Record<string, unknown>[];
      const hoff = list.find((m) => m.mid === HOFF)!;
      Object.assign(hoff, { tovarov: 7, sostoyaniya: { model_est: 2, goden_net_modeli: 1, ne_goden: 3, ne_nuzhna: 1 } });
      j.magaziny = patch(list) ?? list;
    }
    await fs.writeFile(path.join(dir, f), JSON.stringify(j));
  }
  return dir;
}

describe("readPipelineCounts: из файлов снимка", () => {
  it("считает по файлу товаров и сходится со списком магазинов", async () => {
    const r = await readPipelineCounts(HOFF, { dir: await dirWith(), now: T0 + HOUR });
    expect(r.status).toBe("ok");
    if (r.status === "ok") {
      expect(r.data.counts).toMatchObject({ arrived: 7, ready: 2, waiting: 1, stopped: 3, notNeeded: 1, readyWithOpenStage: 1 });
      expect(r.data.counts.stoppedAt).toMatchObject({ vybor: 2, model: 1 });
      expect(r.data.check).toEqual({ kind: "match" });
      expect(r.data.magazin).toBe("hoff.ru");
    }
  });
  it("список говорит другое — differ с перечнем, цифры из товаров не подгоняются", async () => {
    const dir = await dirWith((l) => { (l.find((m) => m.mid === HOFF)!.sostoyaniya as Record<string, number>).ne_goden = 5; });
    const r = await readPipelineCounts(HOFF, { dir, now: T0 + HOUR });
    expect(r.status).toBe("ok");
    if (r.status === "ok") {
      expect(r.data.check).toEqual({ kind: "differ", differences: [{ field: "stopped", fromProducts: 3, fromList: 5 }] });
      expect(r.data.counts.stopped).toBe(3);
    }
  });
  it("не подогнанный пример (как в настоящем снимке: в списке 23 009, годных строк 7) — differ по всем группам, где не сходится", async () => {
    const r = await readPipelineCounts(HOFF, { dir: FIX, now: T0 + HOUR });
    expect(r.status).toBe("ok");
    if (r.status === "ok") expect(r.data.check.kind).toBe("differ");
  });
  it("старые товары: данные отданы, статус stale (свежесть — как у читателя №1003)", async () => {
    const r = await readPipelineCounts(HOFF, { dir: await dirWith(), now: T0 + 30 * HOUR });
    expect(r.status).toBe("stale");
    if (r.status === "stale") expect(r.data.counts.arrived).toBe(7);
  });
  it("списка магазинов нет / повреждён / в нём нет магазина — счётчики есть, сверка no_list с причиной", async () => {
    const nol = await readPipelineCounts(HOFF, { dir: await dirWith(undefined, [MAGAZINY_FILE]), now: T0 });
    expect(nol.status === "ok" && nol.data.check).toEqual({ kind: "no_list", listStatus: "missing" });
    const bad = await dirWith();
    await fs.writeFile(path.join(bad, MAGAZINY_FILE), "{");
    const br = await readPipelineCounts(HOFF, { dir: bad, now: T0 });
    expect(br.status === "ok" && br.data.check).toEqual({ kind: "no_list", listStatus: "broken" });
    const ns = await readPipelineCounts(HOFF, { dir: await dirWith((l) => l.filter((m) => m.mid !== HOFF)), now: T0 });
    expect(ns.status === "ok" && ns.data.check).toEqual({ kind: "no_list", listStatus: "no_store" });
  });
  it("файла товаров нет — missing/no_file, а не нули; файл повреждён — broken; плохой номер — bad_mid", async () => {
    expect(await readPipelineCounts(HOFF, { dir: await dirWith(undefined, [tovaryFile(HOFF)]), now: T0 })).toEqual({ status: "missing", reason: "no_file" });
    const d = await dirWith();
    await fs.writeFile(path.join(d, tovaryFile(HOFF)), "мусор");
    expect(await readPipelineCounts(HOFF, { dir: d, now: T0 })).toEqual({ status: "broken", reason: "bad_file" });
    expect(await readPipelineCounts(-3, { dir: d, now: T0 })).toEqual({ status: "missing", reason: "bad_mid" });
  });
});
