import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { trialDorabotkaIn } from "@/contracts/trial-dorabotka";
import DORABOTKA_CFG from "@/lib/trial/dorabotka.json";
import { dorabotkaLim } from "@/lib/trial/tour-page";

// Z44 К7: рамки, «Отправить на исправление» (комментария нет — TG 6550), ожидание, «Было | Стало». Тест гоняет настоящий блок `Z44 RAMKI` страницы на заглушках (как `TRED PURE`):
// чистая геометрия рамок, тело запроса по К0, тексты состояний. Живой путь — `e2e/trial-dorabotka.spec.ts`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const block = cut("/* Z44 RAMKI START */", "/* Z44 RAMKI END */");
const css = cut("/* Z44 RAMKI CSS START */", "/* Z44 RAMKI CSS END */");

type Rect = { x1: number; y1: number; x2: number; y2: number };
type Frame = Rect & { n: number };
type Level = { id: string; ox: number; top: number; x0: number; y0: number; x1: number; y1: number; x2: number; y2: number };
type Api = {
  z44rNorm: (a: number[], b: number[], box: Rect, min: number) => Rect | null;
  z44rBox: (rooms: unknown[], pad: number) => Rect | null;
  z44rAdd: (list: Frame[], rect: Rect | null, max: number) => Frame[];
  z44rDel: (list: Frame[], n: number) => Frame[];
  z44rDrag: (r: Rect, how: string, dx: number, dy: number, box: Rect, min: number) => Rect;
  z44rHit: (f: Frame[], p: number[], px: number, k?: number) => { kind: string; n: number; how?: string } | null;
  z44rLevelOf: (r: Rect, l: Level[]) => Level | null;
  z44rToLevel: (r: Rect, l: Level | null) => Rect | null;
  z44rBody: (o: Record<string, unknown>) => Record<string, unknown> | null;
  z44rCanSend: (R: Record<string, unknown>, lim: Record<string, number>) => boolean;
  z44rPlanSvg: (plan: unknown, frames: Frame[], kind: string, names?: Record<string, string>) => string;
  z44rTxt: (k: string, en?: boolean, a?: Record<string, unknown>) => string;
  z44RamkiHtml: (en?: boolean) => string;
  z44RamkiInit: () => void;
  Z44R: Record<string, unknown>;
  listeners: string[];
};
const LIM = { dorabotka_pravok: DORABOTKA_CFG.pravok_max, dorabotka_ramok: DORABOTKA_CFG.ramok_max, dorabotka_ozh_min: DORABOTKA_CFG.ozhidanie_min_min, dorabotka_ozh_max: DORABOTKA_CFG.ozhidanie_max_min };
const lim = { pravok: LIM.dorabotka_pravok, ramok: LIM.dorabotka_ramok };

function env(o: { on?: boolean; en?: boolean } = {}): Api {
  const listeners: string[] = [];
  const win: Record<string, unknown> = { __TOUR_EKRAN: o.on === false ? {} : { dorabotka_try: true, ...LIM }, addEventListener: (t: string) => { listeners.push(`w:${t}`); } };
  const doc = { addEventListener: (t: string) => { listeners.push(t); }, getElementById: () => null, querySelector: () => null };
  const api = new Function("window", "document", "TR_EN", "escHtml", "z44TabyOn", "z44Tab", "TRO", "D", "TRIAL", "trEditable", "trJobId", "trKey", "tcfGet", "trCanEdit", "troEnter", "troExit", "z44SetTab", "trPlanName", "trPlanLayout", "tcfPanels",
    `${block}\nreturn {z44rNorm,z44rBox,z44rAdd,z44rDel,z44rDrag,z44rHit,z44rLevelOf,z44rToLevel,z44rBody,z44rCanSend,z44rPlanSvg,z44rTxt,z44RamkiHtml,z44RamkiInit,Z44R};`)(
    win, doc, () => !!o.en, (s: string) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`), () => true, () => "a", { on: true }, { plan: { rooms: [] } },
    () => true, () => false, () => "", () => "", async () => null, () => true, () => {}, () => {}, () => {}, () => "", () => ({}), () => []);
  return { ...api, listeners } as Api;
}
const box: Rect = { x1: 0, y1: 0, x2: 10, y2: 8 };
const rect = (x1: number, y1: number, x2: number, y2: number): Rect => ({ x1, y1, x2, y2 });
const RID = "abcdefgh12345678";
// К0 в основе ещё требует `tekst` (его убирает К4, TG 6550): страница текста не шлёт, поэтому годится тело и «как есть», и с пустым `tekst`
const okK0 = (b: unknown): boolean => trialDorabotkaIn.safeParse(b).success || trialDorabotkaIn.safeParse({ ...(b as object), tekst: "" }).success;
const K = "A".repeat(22);

describe("К7 · блок Z44 RAMKI на странице", () => {
  it("блок и CSS найдены, маркеры на месте", () => {
    expect(block.length).toBeGreaterThan(3000);
    expect(css.length).toBeGreaterThan(800);
  });
  it("чужие блоки не тронуты: К6 и К8 на месте", () => {
    for (const m of ["/* Z44 TABY START */", "/* Z44 TABY END */", "/* Z44 TABY CSS START */", "/* Z44 TABY CSS END */", "// TRED PURE START"]) expect(html).toContain(m);
  });
  it("слова «нейросеть» в блоке нет — «система»", () => { expect(block + css).not.toMatch(/нейросет/i); });
});

describe("К7 · геометрия рамки: границы", () => {
  const e = env();
  it("две точки → рамка; обратный порядок углов — та же рамка", () => {
    expect(e.z44rNorm([2, 3], [5, 6], box, 0.2)).toEqual(rect(2, 3, 5, 6));
    expect(e.z44rNorm([5, 6], [2, 3], box, 0.2)).toEqual(rect(2, 3, 5, 6));
  });
  it("за границей плана — срезается по краю", () => {
    expect(e.z44rNorm([-3, -3], [4, 4], box, 0.2)).toEqual(rect(0, 0, 4, 4));
    expect(e.z44rNorm([8, 6], [30, 30], box, 0.2)).toEqual(rect(8, 6, 10, 8));
  });
  it("случайный тап и узкая полоска — null; ровно минимум — рамка", () => {
    expect(e.z44rNorm([2, 2], [2, 2], box, 0.2)).toBeNull();
    expect(e.z44rNorm([2, 2], [2.1, 5], box, 0.2)).toBeNull();
    expect(e.z44rNorm([2, 2], [2.2, 2.2], box, 0.2)).toEqual(rect(2, 2, 2.2, 2.2));
    expect(e.z44rNorm([20, 20], [30, 30], box, 0.2)).toBeNull();
  });
  it("границы плана: комнаты (контур или рамка) плюс поле; пусто — null", () => {
    expect(e.z44rBox([{ x: 1, y: 1, w: 4, d: 3 }, { poly: [[5, 1], [9, 1], [9, 7]], x: 5, y: 1, w: 4, d: 6 }], 0.5)).toEqual(rect(0.5, 0.5, 9.5, 7.5));
    expect(e.z44rBox([], 0.5)).toBeNull();
  });
  it("перенос не выходит за план и сохраняет размер", () => {
    expect(e.z44rDrag(rect(2, 2, 5, 4), "move", 100, 100, box, 0.3)).toEqual(rect(7, 6, 10, 8));
    expect(e.z44rDrag(rect(2, 2, 5, 4), "move", -100, -100, box, 0.3)).toEqual(rect(0, 0, 3, 2));
  });
  it("угол тянется, но рамка не меньше минимума и не за планом", () => {
    expect(e.z44rDrag(rect(2, 2, 5, 4), "se", 1, 1, box, 0.3)).toEqual(rect(2, 2, 6, 5));
    expect(e.z44rDrag(rect(2, 2, 5, 4), "se", -100, -100, box, 0.3)).toEqual(rect(2, 2, 2.3, 2.3));
    expect(e.z44rDrag(rect(2, 2, 5, 4), "nw", 100, 100, box, 0.3)).toEqual(rect(4.7, 3.7, 5, 4));
    expect(e.z44rDrag(rect(2, 2, 5, 4), "se", 100, 100, box, 0.3)).toEqual(rect(2, 2, 10, 8));
  });
});

describe("К7 · не больше 5 рамок, номера, ×", () => {
  const e = env();
  it("шестую рамку не принимает; каждая — со своим номером 1…5", () => {
    let l: Frame[] = [];
    for (let i = 0; i < 7; i++) l = e.z44rAdd(l, rect(i, i, i + 1, i + 1), lim.ramok);
    expect(l.map((f) => f.n)).toEqual([1, 2, 3, 4, 5]);
    expect(l).toHaveLength(DORABOTKA_CFG.ramok_max);
  });
  it("× убирает рамку, остальные номера держатся; новая берёт наименьший свободный", () => {
    let l: Frame[] = [];
    for (let i = 0; i < 3; i++) l = e.z44rAdd(l, rect(i, i, i + 1, i + 1), lim.ramok);
    l = e.z44rDel(l, 2);
    expect(l.map((f) => f.n)).toEqual([1, 3]);
    l = e.z44rAdd(l, rect(6, 6, 7, 7), lim.ramok);
    expect(l.map((f) => f.n)).toEqual([1, 2, 3]);
  });
  it("пустая рамка (null) не добавляется", () => { expect(e.z44rAdd([], null, 5)).toEqual([]); });
  it("нажатие: × важнее угла, угол важнее тела рамки, мимо — null; палец берёт шире", () => {
    const f: Frame[] = [{ n: 1, ...rect(2, 2, 6, 5) }];
    const px = 0.02;
    expect(e.z44rHit(f, [6 - 15 * px, 2 + 15 * px], px)).toEqual({ kind: "x", n: 1 });
    expect(e.z44rHit(f, [2, 5], px)).toEqual({ kind: "h", n: 1, how: "sw" });
    expect(e.z44rHit(f, [4, 3.5], px)).toEqual({ kind: "in", n: 1 });
    expect(e.z44rHit(f, [9, 7], px)).toBeNull();
    expect(e.z44rHit(f, [2 - 16 * px, 5], px)).toBeNull();
    expect(e.z44rHit(f, [2 - 16 * px, 5], px, 1.7)).toEqual({ kind: "h", n: 1, how: "sw" });
  });
});

describe("К7 · тело запроса по К0", () => {
  const e = env();
  const lv: Level = { id: "p1", ox: 0, top: 0, x0: 100, y0: 200, x1: 0, y1: 0, x2: 10, y2: 8 };
  const base = { k: K, baza: 3, rid: RID, levels: [lv], lim };
  it("одна рамка: метры уровня = страница − смещение + начало листа; проходит схему К0", () => {
    const b = e.z44rBody({ ...base, whole: false, frames: [{ n: 1, ...rect(2, 1, 5, 4) }] });
    expect(b).toEqual({ k: K, baza: 3, oblasti: [{ n: 1, uroven: "p1", oblast_m: { x1: 3, y1: 3, x2: 6, y2: 6 } }], request_id: RID });
    expect(okK0(b)).toBe(true);
  });
  it("«Весь план»: одна область ves_plan без уровня, рамки отброшены", () => {
    const b = e.z44rBody({ ...base, whole: true, frames: [{ n: 1, ...rect(2, 1, 5, 4) }] });
    expect(b?.oblasti).toEqual([{ n: 1, uroven: null, oblast_m: "ves_plan" }]);
    expect(okK0(b)).toBe(true);
  });
  it("пять рамок проходят, больше пяти — обрезаются до пяти; номера как у рамок", () => {
    const fr = (n: number): Frame => ({ n, ...rect(n, n, n + 0.5, n + 0.5) });
    const five = e.z44rBody({ ...base, whole: false, frames: [1, 2, 3, 4, 5].map(fr) });
    expect((five?.oblasti as unknown[]).length).toBe(5);
    expect(okK0(five)).toBe(true);
    const six = e.z44rBody({ ...base, whole: false, frames: [1, 2, 3, 4, 5, 6].map(fr) });
    expect((six?.oblasti as unknown[]).length).toBe(DORABOTKA_CFG.ramok_max);
  });
  it("текста человека в запросе нет совсем (TG 6550), даже если подсунуть; рамок нет — null", () => {
    const b = e.z44rBody({ ...base, text: "окно ближе к стене", tekst: "и это", whole: false, frames: [{ n: 1, ...rect(2, 1, 5, 4) }] });
    expect(Object.keys(b ?? {}).sort()).toEqual(["baza", "k", "oblasti", "request_id"]);
    expect(e.z44rBody({ ...base, whole: false, frames: [] })).toBeNull();
  });
  it("рамка выходит за уровень — срезается; несколько этажей — берётся тот, где рамка; id вне шаблона К0 → null-уровень", () => {
    const two: Level[] = [lv, { ...lv, id: "bad id!", ox: 12, x0: 0, y0: 0, x1: 12, x2: 22 }];
    const a = e.z44rBody({ ...base, whole: false, levels: two, frames: [{ n: 1, ...rect(8, 1, 11, 4) }] });
    expect(a?.oblasti).toEqual([{ n: 1, uroven: "p1", oblast_m: { x1: 9, y1: 3, x2: 11, y2: 6 } }]);
    const b = e.z44rBody({ ...base, whole: false, levels: two, frames: [{ n: 1, ...rect(14, 1, 16, 4) }] });
    expect((b?.oblasti as Array<{ uroven: unknown }>)[0]?.uroven).toBeNull();
  });
  it("уровней нет — координаты как есть, уровень не указан", () => {
    const b = e.z44rBody({ ...base, levels: [], whole: false, frames: [{ n: 1, ...rect(2, 1, 5, 4) }] });
    expect(b?.oblasti).toEqual([{ n: 1, uroven: null, oblast_m: { x1: 2, y1: 1, x2: 5, y2: 4 } }]);
  });
  it("отправить можно только с рамкой или «Весь план» и при остатке правок", () => {
    expect(e.z44rCanSend({ whole: false, frames: [], ost: 2 }, lim)).toBe(false);
    expect(e.z44rCanSend({ whole: true, frames: [], ost: 2 }, lim)).toBe(true);
    expect(e.z44rCanSend({ whole: false, frames: [{ n: 1 }], ost: null }, lim)).toBe(true);
    expect(e.z44rCanSend({ whole: false, frames: [{ n: 1 }], ost: 0 }, lim)).toBe(false);
  });
});

describe("К7 · экраны и тексты", () => {
  it("рисование: «Выделить рамкой», «Весь план», «Отмена», счётчик и «Отправить на исправление» (пока нет рамок — выключена); поля ввода нет", () => {
    const h = env().z44RamkiHtml(false);
    expect(h).toContain("Выделить рамкой");
    expect(h).toContain("Весь план");
    expect(h).toContain("Отмена");
    expect(h).toContain("Осталось");
    expect(h).toContain(`2 из ${DORABOTKA_CFG.pravok_max}`);
    expect(h).toContain("Отправить на исправление");
    expect(h).toMatch(/data-z44r="send"[^>]*disabled/);
    expect(h).toContain("Рамок можно до 5");
    expect(h).not.toMatch(/<textarea|<input|Что не так/);
  });
  it("рамки: плашка с номером и ×, «+ Рамка»; на пятой «+ Рамка» выключена", () => {
    const e = env();
    e.Z44R.frames = [1, 2].map((n) => ({ n, ...rect(n, n, n + 1, n + 1) }));
    let h = e.z44RamkiHtml(false);
    expect(h).toContain('data-z44r-chip="1"');
    expect(h).toContain('data-z44r="del" data-n="2"');
    expect(h).not.toMatch(/data-z44r="draw"[^>]*disabled/);
    expect(h).not.toMatch(/data-z44r="send"[^>]*disabled/);
    e.Z44R.frames = [1, 2, 3, 4, 5].map((n) => ({ n, ...rect(n, n, n + 1, n + 1) }));
    h = e.z44RamkiHtml(false);
    expect(h).toMatch(/data-z44r="draw"[^>]*disabled/);
  });
  it("«Весь план»: кнопка отправки включена, счётчик «Осталось 2 из 2»", () => {
    const e = env();
    e.Z44R.whole = true;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain('data-z44r-chip="all"');
    expect(h).not.toMatch(/data-z44r="send"[^>]*disabled/);
    expect(h).toContain(`2 из ${DORABOTKA_CFG.pravok_max}`);
  });
  it("ожидание: «Исправляем · 3–8 мин» и «Страницу можно закрыть»; никаких вопросов человеку (кнопок решения нет)", () => {
    const e = env();
    e.Z44R.st = "wait"; e.Z44R.ost = 1;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain(`Исправляем · ${DORABOTKA_CFG.ozhidanie_min_min}–${DORABOTKA_CFG.ozhidanie_max_min} мин`);
    expect(h).toContain("Страницу можно закрыть");
    expect(h).toContain(`1 из ${DORABOTKA_CFG.pravok_max}`);
    expect(h).not.toMatch(/<button/);
  });
  it("«Было | Стало»: «Принять» и «Вернуть» (без ключа заявки — выключены)", () => {
    const e = env();
    e.Z44R.st = "view"; e.Z44R.rid = RID; e.Z44R.was = {};
    const h = e.z44RamkiHtml(false);
    expect(h).toContain("Принять");
    expect(h).toContain("Вернуть");
    expect(h).not.toMatch(/data-z44r="ok"[^>]*disabled/);
    e.Z44R.rid = "";
    expect(e.z44RamkiHtml(false)).toMatch(/data-z44r="ok"[^>]*disabled/);
  });
  it("сбой: понятная причина по-русски и «Выделить заново»; лимит исчерпан — кнопка выключена", () => {
    const e = env();
    e.Z44R.st = "fail"; e.Z44R.ost = 1;
    expect(e.z44RamkiHtml(false)).toContain("Не получилось исправить: план остался прежним.");
    expect(e.z44RamkiHtml(false)).not.toMatch(/data-z44r="again"[^>]*disabled/);
    e.Z44R.ost = 0;
    expect(e.z44RamkiHtml(false)).toMatch(/data-z44r="again"[^>]*disabled/);
  });
  it("отказы К4: каждый код — своя понятная фраза без служебных слов", () => {
    const e = env();
    for (const c of ["busy", "stale", "limit", "pozzhe", "zakryto", "net", "bad"]) {
      e.Z44R.st = "draw"; e.Z44R.err = c; e.Z44R.whole = true;
      const h = e.z44RamkiHtml(false);
      expect(h).toContain(`data-z44r-err="${c}"`);
      expect(h).toMatch(/[А-Яа-я]{4,}/);
      expect(h).not.toMatch(/\b(busy|stale|pozzhe|zakryto)\b[^"]*</);
    }
    e.Z44R.err = "limit";
    expect(e.z44RamkiHtml(false)).toContain(`использованы все ${DORABOTKA_CFG.pravok_max}`);
    e.Z44R.err = "stale";
    expect(e.z44RamkiHtml(false)).toContain('data-z44r="reload"');
  });
  it("лимит исчерпан (остаток 0) — сообщение видно сразу, «На доработку» выключена", () => {
    const e = env();
    e.Z44R.st = "draw"; e.Z44R.whole = true; e.Z44R.ost = 0;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain('data-z44r-err="limit"');
    expect(h).toMatch(/data-z44r="send"[^>]*disabled/);
  });
  it("EN: у каждого состояния английский текст без кириллицы", () => {
    const e = env({ en: true });
    for (const st of ["draw", "wait", "view", "fail"]) {
      e.Z44R.st = st; e.Z44R.err = ""; e.Z44R.rid = RID; e.Z44R.ost = 1; e.Z44R.whole = false; e.Z44R.frames = [{ n: 1, ...rect(1, 1, 2, 2) }]; e.Z44R.was = {};
      expect(e.z44RamkiHtml(true), st).not.toMatch(/[А-Яа-я]/);
    }
    for (const k of ["busy", "stale", "limit", "pozzhe", "zakryto", "net", "bad", "failed", "slow", "nowas", "norid"]) expect(e.z44rTxt(k, true, { n: 2 }), k).not.toMatch(/[А-Яа-я]/);
  });
});

describe("К7 · «Было | Стало»: схема плана", () => {
  const e = env();
  const plan = { rooms: [{ id: "r1", x: 1, y: 1, w: 4, d: 3, poly: null, outdoor: false }, { id: "r2", x: 5, y: 1, w: 2, d: 3, poly: null, outdoor: true }], walls: [{ win: false, rings: [[[1, 1], [5, 1], [5, 1.2], [1, 1.2]]] }], labels: [] };
  it("рисует комнаты, стены и подпись; рамки — бледные у «было», зелёные у «стало»", () => {
    const was = e.z44rPlanSvg(plan, [{ n: 1, ...rect(1, 1, 3, 3) }], "was", { r1: "Спальня" });
    const now = e.z44rPlanSvg(plan, [{ n: 1, ...rect(1, 1, 3, 3) }], "now", { r1: "Спальня" });
    expect(was).toContain("<svg");
    expect(was).toContain("Спальня");
    expect(was).toContain('opacity=".5"');
    expect(now).toContain("#2d7a52");
  });
  it("нет комнат — пусто; чужой текст в подписи экранируется", () => {
    expect(e.z44rPlanSvg({ rooms: [] }, [], "now")).toBe("");
    expect(e.z44rPlanSvg(plan, [], "now", { r1: "<b>x</b>" })).not.toContain("<b>x</b>");
  });
});

describe("К7 · выключатель и размеры на телефоне", () => {
  it("выключатель ВЫКЛ — Init не вешает слушателей и не просит данных", () => {
    const e = env({ on: false });
    e.z44RamkiInit();
    expect(e.listeners).toEqual([]);
  });
  it("выключатель ВКЛ — слушатели рамок вешаются один раз", () => {
    const e = env();
    e.z44RamkiInit(); e.z44RamkiInit();
    expect(e.listeners.filter((t) => t === "pointerdown")).toHaveLength(1);
    expect(e.listeners).toEqual(expect.arrayContaining(["pointermove", "pointerup", "click"]));
  });
  it("375 px: схема на 12 м даёт ~28 px на метр, минимальная рамка 30 px ≈ 1,1 м — палец рисует и тянет; кнопки ≥ 44 px", () => {
    const e = env();
    const px = 12 / 335; // метров в пикселе: план 12 м на ширину 375 − 2×20
    const min = 30 * px;
    expect(e.z44rNorm([2, 2], [2 + min * 0.9, 5], box, min)).toBeNull();
    expect(e.z44rNorm([2, 2], [2 + min * 1.01, 2 + min * 1.01], box, min)).not.toBeNull();
    expect(css).toMatch(/@media\(max-width:760px\)\{.*\.z44r \.btn\{min-height:46px\}/);
    expect(css).toMatch(/\.z44r \.btn\{min-height:44px/);
    // иконка часов на экране ожидания без своего размера раздувалась в чёрный круг на всю ширину (кадр e2e 17.12)
    expect(css).toMatch(/\.z44r-wait b svg\{width:20px;height:20px;[^}]*fill:none/);
    expect(css).toMatch(/\.z44r-view\{grid-template-columns:1fr;/);
  });
});

describe("К7 · числа страницы — из dorabotka.json", () => {
  it("dorabotkaLim: при включённом — числа из json; при выключенном — пусто", () => {
    expect(dorabotkaLim(true)).toEqual({ dorabotka_pravok: 2, dorabotka_ramok: 5, dorabotka_ozh_min: 3, dorabotka_ozh_max: 8 });
    expect(dorabotkaLim(false)).toEqual({});
  });
  it("в блоке страницы нет зашитых чисел 5 и 2 как предел — только `__TOUR_EKRAN`", () => {
    expect(block).not.toMatch(/ramok\s*[<>=]=?\s*5\b|pravok\s*[<>=]=?\s*2\b/);
    expect(block).toContain("dorabotka_ramok");
  });
});
