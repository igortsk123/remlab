import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-try-E8 (29.11, живая проверка директора): у задания пути Этажей («только стены, мебели нет», `conveyor.walls_only`) комнаты в данных тура остаются `pending`,
// а подбора нет — страница держала «Подбираем мебель…» с крутилкой бесконечно. Теперь признак из данных (флаг результата `neural_plan_v1` в `D.trial.flags`, ни у одного
// варианта нет предметов) → исход комнаты `no_furniture` → тихая строка «Без мебели» / «No furniture», опрос версии стоит. Старый путь пробы и /demo — как было.
// Код страницы берём прямо из неё (блок NOFURN: TRIAL … varNoneShort).
type Room = { id: string; furniture_state?: string; furniture_outcome?: string };
type V = { id: string; room_id: string; items?: unknown[]; pending?: boolean; furniture_state?: string };
type Full = { trial?: { flags?: string[] }; apartment_rooms: Room[]; variants: V[] };
type Data = Full | null;
const vOf = (d: Full, i: number) => d.variants[i] as V;
type Api = {
  roomOutcome: (id: string) => string | undefined;
  varRefused: (v: V) => boolean;
  varPending: (v: V) => boolean;
  varNoneTxt: (v: V) => string;
  varNoneShort: (v: V) => string;
  outcomeTxt: (id: string, short: boolean) => string;
  trNoFurnPath: () => boolean;
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("// NOFURN START"), b = html.indexOf("// NOFURN END");
if (a < 0 || b < a) throw new Error("в странице нет блока NOFURN");
const block = html.slice(a, b);
const page = (D: Data, lang: "ru" | "en" = "ru", rebuilding: string[] = []) =>
  new Function("D", "LANG", "roomIdOf", "trRebuilding", `${block};return {roomOutcome,varRefused,varPending,varNoneTxt,varNoneShort,outcomeTxt,trNoFurnPath};`)(
    D, lang, (v: V) => String((v && v.room_id) || "living"), (id: string) => rebuilding.includes(id)) as Api;

const room = (id: string, st: string): Room => ({ id, furniture_state: st, furniture_outcome: st });
const walls = (flags: string[] | undefined, items = 0): Full => ({
  trial: flags ? { flags } : {},
  apartment_rooms: [room("living", "pending"), room("bedroom-1", "pending"), room("kitchen", "not_furnished")],
  variants: [{ id: "set1", room_id: "living", furniture_state: "pending", pending: true, items: Array(items).fill({}) }, { id: "b1", room_id: "bedroom-1", furniture_state: "pending", items: [] }],
});

describe("путь Этажей: «Без мебели» вместо вечного «Подбираем мебель…»", () => {
  it("флаг neural_plan_v1 + pending без предметов → no_furniture, отказ-карточка, не «подбирается»", () => {
    const p = page(walls(["neural_plan_v1"]));
    const D = walls(["neural_plan_v1"]);
    expect(p.trNoFurnPath()).toBe(true);
    expect(p.roomOutcome("living")).toBe("no_furniture");
    expect(p.roomOutcome("bedroom-1")).toBe("no_furniture");
    expect(p.varRefused(vOf(D, 0))).toBe(true);     // страница рисует карточку «без мебели», а не «подбирается»
    expect(p.varPending(vOf(D, 0))).toBe(false);    // крутилки нет, опрос версии (trPollGo: «есть pending») не запускается
    expect(p.varPending(vOf(D, 1))).toBe(false);
  });
  it("тексты: короткая и длинная — одна строка, на языке показа", () => {
    const v = vOf(walls(["neural_plan_v1"]), 0);
    expect(page(walls(["neural_plan_v1"]), "ru").varNoneTxt(v)).toBe("Без мебели");
    expect(page(walls(["neural_plan_v1"]), "ru").varNoneShort(v)).toBe("Без мебели");
    expect(page(walls(["neural_plan_v1"]), "en").varNoneTxt(v)).toBe("No furniture");
    expect(page(walls(["neural_plan_v1"]), "en").outcomeTxt("living", true)).toBe("No furniture");
  });
  it("(−) старый путь пробы: тот же pending, флага нет → «подбирается» как было", () => {
    const p = page(walls(undefined)), D = walls(undefined);
    expect(p.trNoFurnPath()).toBe(false);
    expect(p.roomOutcome("living")).toBe("pending");
    expect(p.varPending(vOf(D, 1))).toBe(true);
    expect(p.varRefused(vOf(D, 1))).toBe(false);
  });
  it("(−) флаг есть, но у варианта уже есть предметы (мебель пошла) → «подбирается», «Без мебели» не рисуем", () => {
    const p = page(walls(["neural_plan_v1"], 3));
    expect(p.trNoFurnPath()).toBe(false);
    expect(p.roomOutcome("bedroom-1")).toBe("pending");
  });
  it("(−) идёт «Обустроить» этой комнаты (trRebuilding) → честно «подбирается»; другая комната — по-прежнему без мебели", () => {
    const p = page(walls(["neural_plan_v1"]), "ru", ["bedroom-1"]);
    expect(p.roomOutcome("bedroom-1")).toBe("pending");
    expect(p.roomOutcome("living")).toBe("no_furniture");
  });
  it("(−) «не обставляется» (кухня) остаётся своим исходом, не «без мебели»", () => {
    expect(page(walls(["neural_plan_v1"])).roomOutcome("kitchen")).toBe("not_furnished");
  });
  it("код no_furniture из сборщика читается так же, без флага", () => {
    const D = walls(undefined);
    D.apartment_rooms[0] = { id: "living", furniture_outcome: "no_furniture", furniture_state: "refused" };
    expect(page(D).roomOutcome("living")).toBe("no_furniture");
  });
  it("(−) /demo: данных пробы нет — исхода нет, отказа и «подбирается» нет", () => {
    const p = page(null);
    expect(p.roomOutcome("living")).toBeUndefined();
    expect(p.varRefused({ id: "set1", room_id: "living", items: [] })).toBe(false);
    expect(p.varPending({ id: "set1", room_id: "living", items: [] })).toBe(false);
    expect(p.trNoFurnPath()).toBe(false);
  });
});
