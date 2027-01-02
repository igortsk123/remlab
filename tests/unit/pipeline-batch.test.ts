import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type { SnimokTovar } from "@/contracts/magaziny";
import { batchAgrees, openStopGroup, readPipelineBatch, rowKey, stopReason, summarizeBatch, type BatchReport } from "@/lib/admin/pipeline-batch";
import { resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";

// Партия поступивших товаров (план Астры №1043, Z4131): каждый товар партии учтён один раз, причины остановок раскрываются до номеров.
// Чистые функции — на своих строках; чтение — на настоящих файлах снимка: контрольная партия 1000 товаров (записана в папку теста по образцу строки снимка c3).

type Znak = "ok" | "fail" | "wip" | "wait" | "na";
const ST = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
type Z5 = [Znak, Znak, Znak, Znak, Znak];
const OK5: Z5 = ["ok", "ok", "ok", "ok", "ok"];

/** Строка товара: то, что читает партия — номер, состояние, знаки и слова этапов, причина товара, ведомость. */
function row(mid: number, eid: string, sostoyanie: SnimokTovar["sostoyanie"], znaks: Z5, o: { stage?: Partial<Record<(typeof ST)[number], string>>; prichina?: string; itog?: string; kod?: string } = {}): SnimokTovar {
  const stadii = Object.fromEntries(ST.map((s, i) => [s, { znak: znaks[i], prichina: o.stage?.[s] ?? "", s: null }]));
  return { mid, eid, sostoyanie, stadii, prichina: o.prichina ?? "", vedomost: { etap: null, itog: o.itog ?? "", kod: o.kod ?? "", ogrehi: [] } } as unknown as SnimokTovar;
}
const ids = (mid: number, ...eids: string[]) => eids.map((e) => `${mid}_${e}`);
const byMid = (mid: number, rows: SnimokTovar[]) => new Map<number, readonly SnimokTovar[]>([[mid, rows]]);
const spec = (productIds: string[]) => ({ id: "b1", arrivedAt: "2026-12-30T08:00:00Z", productIds });
const total = (c: BatchReport["counts"]) => Object.values(c).reduce((a, b) => a + b, 0);

describe("summarizeBatch: каждый товар — один раз", () => {
  const rows = [
    row(1, "a", "model_est", OK5),
    row(1, "b", "goden_net_modeli", ["ok", "ok", "ok", "ok", "wip"]),
    row(1, "c", "ne_goden", ["fail", "wait", "wait", "wait", "wait"], { stage: { vybor: "нет в наличии" } }),
    row(1, "d", "ne_nuzhna", ["ok", "ok", "ok", "ok", "na"]),
  ];
  it("четыре состояния — по одному; сумма состояний = числу разных номеров", () => {
    const r = summarizeBatch(spec(ids(1, "a", "b", "c", "d")), byMid(1, rows));
    expect(r.counts).toEqual({ ready: 1, waiting: 1, stopped: 1, notNeeded: 1, notInSnapshot: 0, noData: 0, badId: 0 });
    expect(r.unique).toBe(4);
    expect(r.accounted).toBe(4);
    expect(batchAgrees(r)).toBe(true);
    expect(r.lines.map((l) => [l.productId, l.state])).toEqual([["1_a", "ready"], ["1_b", "waiting"], ["1_c", "stopped"], ["1_d", "not_needed"]]);
  });
  it("повтор номера в списке не считается второй раз: он в duplicates, лишние копии — в extraCopies", () => {
    const r = summarizeBatch(spec(ids(1, "a", "c", "a", "a", "c")), byMid(1, rows));
    expect(r).toMatchObject({ listed: 5, unique: 2, extraCopies: 3, duplicates: ["1_a", "1_c"] });
    expect(r.counts).toMatchObject({ ready: 1, stopped: 1 });
    expect(r.accounted).toBe(2);
    expect(r.stops).toHaveLength(1);
    expect(r.stops[0]).toMatchObject({ count: 1, productIds: ["1_c"] });
    expect(batchAgrees(r)).toBe(true);
  });
  it("одноимённые товары разных магазинов различаются: номер включает магазин", () => {
    const m = new Map<number, readonly SnimokTovar[]>([
      [1, [row(1, "A", "model_est", OK5)]],
      [2, [row(2, "A", "ne_goden", ["fail", "wait", "wait", "wait", "wait"], { stage: { vybor: "пропал из фида" } })]],
    ]);
    const r = summarizeBatch(spec(["1_A", "2_A"]), m);
    expect(r.lines.map((l) => [l.productId, l.state])).toEqual([["1_A", "ready"], ["2_A", "stopped"]]);
    expect(r.counts).toMatchObject({ ready: 1, stopped: 1 });
    expect(rowKey({ mid: 2, eid: "A" })).toBe("2_A");
  });
  it("номер, которого нет в снимке, магазин без данных и негодный номер — не теряются, каждый в своей строке", () => {
    const r = summarizeBatch(spec(["1_a", "1_zzz", "9_x", "мусор", "1_"]), byMid(1, rows));
    expect(r.lines.map((l) => [l.productId, l.state])).toEqual([["1_a", "ready"], ["1_zzz", "not_in_snapshot"], ["9_x", "no_data"], ["мусор", "bad_id"], ["1_", "bad_id"]]);
    expect(r.counts).toEqual({ ready: 1, waiting: 0, stopped: 0, notNeeded: 0, notInSnapshot: 1, noData: 1, badId: 2 });
    expect(r.accounted).toBe(5);
    expect(batchAgrees(r)).toBe(true);
  });
  it("пустая партия сходится: нули", () => {
    const r = summarizeBatch(spec([]), new Map());
    expect(r).toMatchObject({ listed: 0, unique: 0, accounted: 0, extraCopies: 0, stops: [], lines: [] });
    expect(batchAgrees(r)).toBe(true);
  });
  it("строка снимка с тем же номером дважды: товар один, побеждает последняя строка (как в карточке товара), неоднозначность названа", () => {
    const twice = [row(1, "a", "model_est", OK5), row(1, "a", "ne_goden", ["fail", "wait", "wait", "wait", "wait"]), row(1, "b", "model_est", OK5)];
    const r = summarizeBatch(spec(ids(1, "a", "b")), byMid(1, twice));
    expect(r.counts).toMatchObject({ ready: 1, stopped: 1 });
    expect(r.ambiguousInSnapshot).toEqual(["1_a"]);
    expect(r.accounted).toBe(2);
  });
  it("batchAgrees ловит подгонку: потерянный товар, лишняя группа остановок, неверное число копий", () => {
    const base = summarizeBatch(spec(ids(1, "a", "b", "c", "a")), byMid(1, rows));
    expect(batchAgrees(base)).toBe(true);
    expect(batchAgrees({ ...base, counts: { ...base.counts, ready: base.counts.ready + 1 }, accounted: base.accounted + 1 })).toBe(false);
    expect(batchAgrees({ ...base, accounted: base.accounted - 1 })).toBe(false);
    expect(batchAgrees({ ...base, lines: base.lines.slice(1) })).toBe(false);
    expect(batchAgrees({ ...base, stops: [] })).toBe(false);
    expect(batchAgrees({ ...base, extraCopies: 0 })).toBe(false);
  });
  it("batchAgrees пересчитывает из строк: подмена состояний с той же суммой, дубль строки, товар переставлен в другую группу — не проходят", () => {
    const base = summarizeBatch(spec(ids(1, "a", "b", "c", "d")), byMid(1, rows));
    expect(batchAgrees(base)).toBe(true);
    // счётчики ready и waiting поменяли местами: сумма та же, а строки говорят другое
    expect(batchAgrees({ ...base, counts: { ...base.counts, ready: 0, waiting: 2 } })).toBe(false);
    // вторая строка заменена копией первой: длина та же, номера повторяются
    expect(batchAgrees({ ...base, lines: [base.lines[0]!, base.lines[0]!, ...base.lines.slice(2)] })).toBe(false);
    // остановленный «c» переписан в готовые в строках, а группа остановок осталась
    expect(batchAgrees({ ...base, lines: base.lines.map((l) => (l.productId === "1_c" ? { ...l, state: "ready" as const } : l)) })).toBe(false);
    // группа остановок с другой причиной, чем в строке товара
    expect(batchAgrees({ ...base, stops: base.stops.map((g) => ({ ...g, reason: "выдумана" })) })).toBe(false);
    // один номер в двух группах остановок
    expect(batchAgrees({ ...base, stops: [...base.stops, ...base.stops] })).toBe(false);
  });
  it("номер сравнивается точно: другой регистр — другой товар, пробелы — не номер; молча не чинится", () => {
    const r = summarizeBatch(spec(["1_A", "1_a", " 1_a", "1_a "]), byMid(1, rows));
    expect(r.lines.map((l) => [l.productId, l.state])).toEqual([["1_A", "not_in_snapshot"], ["1_a", "ready"], [" 1_a", "bad_id"], ["1_a ", "bad_id"]]);
    expect(r.unique).toBe(4);
    expect(batchAgrees(r)).toBe(true);
  });
  it("остановлен, но ни один этап не «не прошёл»: группа none, сортируется последней, причина берётся из товара", () => {
    const all = [row(1, "x", "ne_goden", OK5, { prichina: "причина товара" }), row(1, "y", "ne_goden", ["fail", "wait", "wait", "wait", "wait"], { stage: { vybor: "нет в наличии" } })];
    const r = summarizeBatch(spec(ids(1, "x", "y")), byMid(1, all));
    expect(r.stops.map((g) => [g.stage, g.reason])).toEqual([["vybor", "нет в наличии"], ["none", "причина товара"]]);
    expect(batchAgrees(r)).toBe(true);
  });
});

describe("причины остановок раскрываются", () => {
  it("причина: слово этапа, где встали → причина товара → итог ведомости → «не записана» (null)", () => {
    const base = ["fail", "wait", "wait", "wait", "wait"] as Z5;
    const all = [
      row(1, "s", "ne_goden", base, { stage: { vybor: "нет в наличии" }, prichina: "из товара", itog: "из ведомости" }),
      row(1, "p", "ne_goden", base, { prichina: "из товара", itog: "из ведомости" }),
      row(1, "v", "ne_goden", base, { itog: "из ведомости" }),
      row(1, "n", "ne_goden", base, { stage: { vybor: "   " }, prichina: "  " }),
    ];
    expect(all.map(stopReason)).toEqual(["нет в наличии", "из товара", "из ведомости", null]);
    const r = summarizeBatch(spec(ids(1, "s", "p", "v", "n")), byMid(1, all));
    expect(r.stops.map((g) => [g.stage, g.reason, g.productIds])).toEqual([
      ["vybor", null, ["1_n"]],
      ["vybor", "из ведомости", ["1_v"]],
      ["vybor", "из товара", ["1_p"]],
      ["vybor", "нет в наличии", ["1_s"]],
    ]);
  });
  it("слово берётся у ТОГО этапа, где встали, а не у первого этапа со словом", () => {
    const t = row(1, "m", "ne_goden", ["ok", "ok", "ok", "ok", "fail"], { stage: { vybor: "старое слово", model: "ждёт поворота +2" } });
    expect(stopReason(t)).toBe("ждёт поворота +2");
  });
  it("группы: этап + причина; больше товаров — выше; при равенстве — этап раньше в пути; номера группы открываются", () => {
    const f = (first: number): Z5 => ST.map((_, i) => (i < first ? "ok" : i === first ? "fail" : "wait")) as Z5;
    const all = [
      row(1, "m1", "ne_goden", f(4), { stage: { model: "ждёт поворота" } }),
      row(1, "g1", "ne_goden", f(2), { stage: { gabarity: "нет размеров" } }),
      row(1, "v1", "ne_goden", f(0), { stage: { vybor: "нет в наличии" } }),
      row(1, "v2", "ne_goden", f(0), { stage: { vybor: "нет в наличии" } }),
      row(1, "v3", "ne_goden", f(0), { stage: { vybor: "пропал из фида" } }),
    ];
    const r = summarizeBatch(spec(ids(1, "m1", "g1", "v1", "v2", "v3")), byMid(1, all));
    expect(r.stops.map((g) => [g.stage, g.reason, g.count])).toEqual([
      ["vybor", "нет в наличии", 2],
      ["vybor", "пропал из фида", 1],
      ["gabarity", "нет размеров", 1],
      ["model", "ждёт поворота", 1],
    ]);
    expect(openStopGroup(r, "vybor", "нет в наличии")).toEqual(["1_v1", "1_v2"]);
    expect(openStopGroup(r, "model", "не та причина")).toEqual([]);
    expect(r.stops.reduce((s, g) => s + g.count, 0)).toBe(r.counts.stopped);
    expect(r.lines.find((l) => l.productId === "1_m1")).toMatchObject({ state: "stopped", stage: "model", reason: "ждёт поворота" });
  });
  it("код ведомости сохраняется у остановленных; у готовых и ждущих причины нет", () => {
    const all = [
      row(1, "s", "ne_goden", ["fail", "wait", "wait", "wait", "wait"], { stage: { vybor: "нет в наличии" }, kod: "stock_out" }),
      row(1, "w", "goden_net_modeli", ["ok", "ok", "ok", "ok", "wip"], { stage: { model: "в очереди" }, kod: "model_queued" }),
    ];
    const r = summarizeBatch(spec(ids(1, "s", "w")), byMid(1, all));
    expect(r.lines[0]).toMatchObject({ code: "stock_out", reason: "нет в наличии" });
    expect(r.lines[1]).toMatchObject({ state: "waiting", stage: "model", code: null, reason: null });
  });
  it("этапы у ждущих, готовых и «без этапа»", () => {
    const all = [
      row(1, "r", "model_est", OK5),
      row(1, "ro", "model_est", ["fail", "wait", "wait", "wait", "ok"]),
      row(1, "w0", "goden_net_modeli", OK5),
      row(1, "n", "ne_nuzhna", ["ok", "ok", "ok", "ok", "na"]),
    ];
    const r = summarizeBatch(spec(ids(1, "r", "ro", "w0", "n")), byMid(1, all));
    expect(r.lines.map((l) => l.stage)).toEqual([null, "vybor", "none", null]);
  });
});

// ── настоящие файлы снимка: контрольная партия 1000 товаров ─────────────────

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const T0 = Date.parse("2026-12-29T16:07:14Z");
const HOUR = 3_600_000;
const HOFF = 900001;
let tmp: string;
let n = 0;
let template: Record<string, unknown>;
beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "pipeline-batch-"));
  const j = JSON.parse(await fs.readFile(path.join(FIX, tovaryFile(HOFF)), "utf8")) as { tovary: Record<string, unknown>[] };
  template = j.tovary[0]!;
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(() => resetSnapshotCache());

/** Строка полной схемы снимка из образца: состояние, знаки и слова этапов, причина, ведомость. */
function full(mid: number, eid: string, sostoyanie: SnimokTovar["sostoyanie"], znaks: Z5, words: Partial<Record<(typeof ST)[number], string>> = {}, kod = ""): Record<string, unknown> {
  const t = JSON.parse(JSON.stringify(template)) as Record<string, unknown>;
  t.mid = mid;
  t.eid = eid;
  t.model_id = `${mid}_${eid}`;
  t.sostoyanie = sostoyanie;
  t.stadii = Object.fromEntries(ST.map((s, i) => [s, { znak: znaks[i], prichina: words[s] ?? "", s: null }]));
  t.prichina = "";
  t.vedomost = { etap: null, itog: "", kod, ogrehi: [] };
  return t;
}

const CONTROL = 1000;
const f5 = (first: number): Z5 => ST.map((_, i) => (i < first ? "ok" : i === first ? "fail" : "wait")) as Z5;
/** Товар i контрольной партии: в каждой десятке 4 готовых, 2 ждущих, 3 остановленных, 1 «не нужна»; в каждой пятой десятке третий остановленный — «нет в наличии» вместо «ждёт поворота». */
function controlRow(i: number): Record<string, unknown> {
  const d = Math.floor(i / 10);
  const k = i % 10;
  const eid = `c${i}`;
  if (k <= 3) return full(HOFF, eid, "model_est", OK5);
  if (k <= 5) return full(HOFF, eid, "goden_net_modeli", ["ok", "ok", "ok", "ok", "wip"], { model: "в очереди на модель" });
  if (k === 6) return full(HOFF, eid, "ne_goden", f5(0), { vybor: "нет в наличии" }, "stock_out");
  if (k === 7) return full(HOFF, eid, "ne_goden", f5(2), { gabarity: "размеры не указаны" }, "dims_missing");
  if (k === 8) return d % 5 === 0 ? full(HOFF, eid, "ne_goden", f5(0), { vybor: "нет в наличии" }, "stock_out") : full(HOFF, eid, "ne_goden", f5(4), { model: "ждёт поворота +2" }, "turn_wait");
  return full(HOFF, eid, "ne_nuzhna", ["ok", "ok", "ok", "ok", "na"]);
}

async function dirWith(files: Record<number, { tovary: unknown[]; sdelano?: string } | "broken">): Promise<string> {
  const dir = path.join(tmp, `d${++n}`);
  await fs.mkdir(dir, { recursive: true });
  for (const [mid, v] of Object.entries(files)) {
    const file = path.join(dir, tovaryFile(Number(mid)));
    await fs.writeFile(file, v === "broken" ? "{" : JSON.stringify({ sdelano: v.sdelano ?? "2026-12-29T16:07:14+00:00", mid: Number(mid), magazin: `m${mid}`, tovary: v.tovary }));
  }
  return dir;
}

describe("readPipelineBatch: контрольная партия 1000 товаров из файла", () => {
  const all = Array.from({ length: CONTROL }, (_, i) => `${HOFF}_c${i}`);
  it("каждый учтён однократно; группы и причины сходятся с тем, как записан файл", async () => {
    const dir = await dirWith({ [HOFF]: { tovary: Array.from({ length: CONTROL }, (_, i) => controlRow(i)) } });
    const { report: r, stores, worst } = await readPipelineBatch(spec(all), { dir, now: T0 + HOUR });
    expect(r).toMatchObject({ listed: 1000, unique: 1000, extraCopies: 0, accounted: 1000, duplicates: [], ambiguousInSnapshot: [] });
    expect(r.counts).toEqual({ ready: 400, waiting: 200, stopped: 300, notNeeded: 100, notInSnapshot: 0, noData: 0, badId: 0 });
    expect(total(r.counts)).toBe(CONTROL);
    expect(batchAgrees(r)).toBe(true);
    expect(new Set(r.lines.map((l) => l.productId)).size).toBe(CONTROL);
    expect(r.stops.map((g) => [g.stage, g.reason, g.count])).toEqual([
      ["vybor", "нет в наличии", 120],
      ["gabarity", "размеры не указаны", 100],
      ["model", "ждёт поворота +2", 80],
    ]);
    expect(r.stops.reduce((s, g) => s + g.count, 0)).toBe(300);
    const open = openStopGroup(r, "model", "ждёт поворота +2");
    expect(open).toHaveLength(80);
    expect(open.every((id) => Number(id.slice(id.indexOf("_c") + 2)) % 10 === 8)).toBe(true);
    expect(stores).toEqual([{ mid: HOFF, status: "ok", ageMin: 60, badRows: 0 }]);
    expect(worst).toBe("ok");
  });
  it("точный состав: каждый товар — в своём состоянии и группе; повторы в списке партии не добавляют товаров", async () => {
    const dir = await dirWith({ [HOFF]: { tovary: Array.from({ length: CONTROL }, (_, i) => controlRow(i)) } });
    const withRepeats = [...all, ...all.slice(0, 20), ...all.slice(995)];
    const { report: r } = await readPipelineBatch(spec(withRepeats), { dir, now: T0 + HOUR });
    expect(r).toMatchObject({ listed: 1025, unique: 1000, extraCopies: 25, accounted: 1000 });
    expect(r.duplicates).toHaveLength(25);
    expect(batchAgrees(r)).toBe(true);
    const want = (i: number) => {
      const k = i % 10;
      if (k <= 3) return "ready";
      if (k <= 5) return "waiting";
      if (k <= 8) return "stopped";
      return "not_needed";
    };
    expect(r.lines.every((l, i) => l.productId === `${HOFF}_c${i}` && l.state === want(i))).toBe(true);
    const vybor = all.filter((_, i) => i % 10 === 6 || (i % 10 === 8 && Math.floor(i / 10) % 5 === 0));
    expect(openStopGroup(r, "vybor", "нет в наличии")).toEqual(vybor);
    expect(openStopGroup(r, "gabarity", "размеры не указаны")).toEqual(all.filter((_, i) => i % 10 === 7));
    expect(openStopGroup(r, "model", "ждёт поворота +2")).toEqual(all.filter((_, i) => i % 10 === 8 && Math.floor(i / 10) % 5 !== 0));
    expect(r.lines[6]).toMatchObject({ state: "stopped", stage: "vybor", reason: "нет в наличии", code: "stock_out" });
    expect(r.lines[7]).toMatchObject({ stage: "gabarity", reason: "размеры не указаны", code: "dims_missing" });
    expect(r.lines[4]).toMatchObject({ state: "waiting", stage: "model", reason: null });
  });
  it("строка файла не прошла схему: в снимок не попала — её номер not_in_snapshot, а в stores видно число битых строк", async () => {
    const broken = { ...controlRow(0), eid: 5 };
    const dir = await dirWith({ [HOFF]: { tovary: [controlRow(1), broken] } });
    const { report: r, stores } = await readPipelineBatch(spec([`${HOFF}_c1`, `${HOFF}_c0`]), { dir, now: T0 });
    expect(r.lines.map((l) => [l.productId, l.state])).toEqual([[`${HOFF}_c1`, "ready"], [`${HOFF}_c0`, "not_in_snapshot"]]);
    expect(stores[0]).toMatchObject({ mid: HOFF, status: "ok", badRows: 1 });
  });
  it("партия из части файла: берутся только её товары, остальные строки файла в неё не попадают", async () => {
    const dir = await dirWith({ [HOFF]: { tovary: Array.from({ length: CONTROL }, (_, i) => controlRow(i)) } });
    const part = all.slice(600, 700);
    const { report: r } = await readPipelineBatch(spec(part), { dir, now: T0 + HOUR });
    expect(r.unique).toBe(100);
    expect(r.counts).toEqual({ ready: 40, waiting: 20, stopped: 30, notNeeded: 10, notInSnapshot: 0, noData: 0, badId: 0 });
    expect(batchAgrees(r)).toBe(true);
  });
  it("партия из двух магазинов: файл читается по каждому, у одного нет файла — его товары no_data, а не потеряны", async () => {
    const dir = await dirWith({ [HOFF]: { tovary: [controlRow(0), controlRow(6)] } });
    const { report: r, stores, worst } = await readPipelineBatch(spec([`${HOFF}_c0`, `${HOFF}_c6`, "900002_q1", "900002_q2"]), { dir, now: T0 + HOUR });
    expect(r.counts).toMatchObject({ ready: 1, stopped: 1, noData: 2 });
    expect(r.accounted).toBe(4);
    expect(stores).toEqual([{ mid: HOFF, status: "ok", ageMin: 60, badRows: 0 }, { mid: 900002, status: "missing", ageMin: null, badRows: 0 }]);
    expect(worst).toBe("missing");
  });
  it("повреждённый файл — broken, товары no_data; старый файл — stale, данные отданы", async () => {
    const bad = await dirWith({ [HOFF]: "broken" });
    const b = await readPipelineBatch(spec([`${HOFF}_c0`]), { dir: bad, now: T0 });
    expect(b.report.counts.noData).toBe(1);
    expect(b.stores).toEqual([{ mid: HOFF, status: "broken", ageMin: null, badRows: 0 }]);
    expect(b.worst).toBe("broken");
    const old = await dirWith({ [HOFF]: { tovary: [controlRow(0)] } });
    const s = await readPipelineBatch(spec([`${HOFF}_c0`]), { dir: old, now: T0 + 30 * HOUR });
    expect(s.report.counts.ready).toBe(1);
    expect(s.stores[0]).toMatchObject({ status: "stale" });
    expect(s.worst).toBe("stale");
  });
  it("пустая партия и негодные номера не трогают файлы: магазинов нет, статус ok", async () => {
    const r = await readPipelineBatch(spec(["плохой", ""]), { dir: path.join(tmp, "нет-такой-папки"), now: T0 });
    expect(r.stores).toEqual([]);
    expect(r.worst).toBe("ok");
    expect(r.report.counts.badId).toBe(2);
    expect(batchAgrees(r.report)).toBe(true);
  });
});
