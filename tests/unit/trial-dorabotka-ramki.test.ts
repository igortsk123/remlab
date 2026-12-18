import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { trialDorabotkaIn } from "@/contracts/trial-dorabotka";
import DORABOTKA_CFG from "@/lib/trial/dorabotka.json";
import { dorabotkaLim } from "@/lib/trial/tour-page";

// Z44 К7: рамки, «Отправить на исправление» (комментария нет — TG 6550), ожидание. Тест гоняет настоящий блок `Z44 RAMKI` страницы на заглушках (как `TRED PURE`):
// чистая геометрия рамок, тело запроса по К0, тексты состояний. Живой путь — `e2e/trial-dorabotka.spec.ts`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const block = cut("/* Z44 RAMKI START */", "/* Z44 RAMKI END */");
const css = cut("/* Z44 RAMKI CSS START */", "/* Z44 RAMKI CSS END */");
const code = block.replace(/^\s*\/\/.*$/gm, "");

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
  z44rTxt: (k: string, en?: boolean, a?: Record<string, unknown>) => string;
  z44RamkiHtml: (en?: boolean) => string;
  z44RamkiInit: () => void;
  z44rNoteHtml: () => string;
  z44rNoteKind: () => string;
  z44rSend: () => Promise<void>;
  z44rTick: () => Promise<void>;
  z44rTake: (d: Dor) => void;
  z44rResume: (again?: boolean) => Promise<void>;
  z44rVis: () => void;
  z44rDecide: (delo: string) => Promise<void>;
  z44rVersii: (l: unknown) => Ver[];
  z44rVersView: (l: Ver[] | null) => { list: Ver[]; i: number; cur: Ver; prev: number; next: number } | null;
  z44rVName: (v: Ver, en?: boolean) => string;
  z44rNekorrShow: (s: Record<string, unknown> | null) => boolean;
  z44rBarParts: (en?: boolean) => { pre: string; mid: string; under: string; busy: boolean };
  z44rVybrat: (dir: number) => Promise<void>;
  z44rNekorrSend: () => Promise<void>;
  z44rDlgHtml: () => string;
  z44rClick: (e: unknown) => void;
  Z44R: Record<string, unknown>;
  listeners: string[];
  sim: Sim;
};
type Ver = { nomer: number; podpis: string; tekushchaya: boolean; ruchnaya: boolean };
type Dor = { ostalos: number; sostoyanie: string; versiya: number; versii?: Partial<Ver>[]; nekorrektna?: boolean };
type Sim = {
  timers: { ms: number }[]; reloads: number; exits: number; tabs: string[]; posts: Record<string, unknown>[]; urls: string[]; store: Record<string, string>; session: Record<string, string>;
  dor: Dor | null; hidden: boolean; reply: { status: number; body: unknown }[]; busy: boolean;
};
const LIM = { dorabotka_pravok: DORABOTKA_CFG.pravok_max, dorabotka_ramok: DORABOTKA_CFG.ramok_max, dorabotka_ozh_min: DORABOTKA_CFG.ozhidanie_min_min, dorabotka_ozh_max: DORABOTKA_CFG.ozhidanie_max_min };
const lim = { pravok: LIM.dorabotka_pravok, ramok: LIM.dorabotka_ramok };

// `ver` — версия тура в HTML страницы (`__TOUR_VER`); `tro` — режим правки включён; в `sim` — всё, что страница сделала снаружи (таймеры, перезагрузки, запросы)
function env(o: { on?: boolean; en?: boolean; ver?: number; tro?: boolean } = {}): Api {
  const listeners: string[] = [];
  const sim: Sim = { timers: [], reloads: 0, exits: 0, tabs: [], posts: [], urls: [], store: {}, session: {}, dor: null, hidden: false, reply: [], busy: false };
  const win: Record<string, unknown> = { __TOUR_VER: o.ver ?? 3, __TOUR_EKRAN: o.on === false ? {} : { dorabotka_try: true, ...LIM }, addEventListener: (t: string) => { listeners.push(`w:${t}`); } };
  const doc = { addEventListener: (t: string) => { listeners.push(t); }, getElementById: () => null, querySelector: () => null, body: { insertAdjacentHTML: () => {} }, get hidden() { return sim.hidden; } };
  const store = (m: Record<string, string>) => ({ getItem: (k: string) => (k in m ? m[k] : null), setItem: (k: string, v: string) => { m[k] = String(v); }, removeItem: (k: string) => { delete m[k]; } });
  const fetchSim = async (u: string, init: { body: string }) => {
    const body = JSON.parse(init.body) as Record<string, unknown>; sim.posts.push(body); sim.urls.push(u);
    const r = sim.reply.shift() ?? { status: 202, body: { ok: true, nomer: 1, dorabotka: { ostalos: 1, sostoyanie: "ochered", versiya: 3 } } };
    return { ok: r.status < 300, status: r.status, json: async () => r.body };
  };
  const TRO = { on: o.tro ?? true, busy: false };
  const api = new Function("window", "document", "TR_EN", "escHtml", "z44TabyOn", "z44Tab", "TRO", "D", "TRIAL", "trEditable", "trJobId", "trKey", "tcfGet", "trCanEdit", "troEnter", "troExit", "z44SetTab", "trPlanName", "trPlanLayout", "tcfPanels",
    "TRG", "tcfBusy", "tcfIn3D", "troToSend", "setTimeout", "clearTimeout", "fetch", "location", "localStorage", "sessionStorage",
    `${block}\nreturn {z44rNorm,z44rBox,z44rAdd,z44rDel,z44rDrag,z44rHit,z44rLevelOf,z44rToLevel,z44rBody,z44rCanSend,z44rTxt,z44RamkiHtml,z44RamkiInit,z44rNoteHtml,z44rNoteKind,z44rSend,z44rTick,z44rTake,z44rResume,z44rVis,z44rDecide,z44rVersii,z44rVersView,z44rVName,z44rNekorrShow,z44rBarParts,z44rVybrat,z44rNekorrSend,z44rDlgHtml,z44rClick,Z44R};`)(
    win, doc, () => !!o.en, (s: string) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`), () => true, () => "a", TRO, { plan: { rooms: [{ id: "r1", x: 1, y: 1, w: 4, d: 3 }], trTf: [] } },
    () => true, () => true, () => "job1", () => "A".repeat(22), async () => (sim.dor ? { dorabotka: sim.dor } : null), () => true, () => {}, () => { sim.exits++; TRO.on = false; }, (t: string) => { sim.tabs.push(t); }, () => "", () => ({}), () => [],
    { ov: null }, () => sim.busy, () => false, () => [], (_f: () => void, ms: number) => { sim.timers.push({ ms }); return sim.timers.length; }, () => {}, fetchSim,
    { reload: () => { sim.reloads++; } }, store(sim.store), store(sim.session));
  return { ...api, listeners, sim } as Api;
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
  it("за контур плана можно до 2 м (балкон, TG 7702): дальше — срезается; схема К0 пускает", () => {
    const b = e.z44rBody({ ...base, whole: false, frames: [{ n: 1, ...rect(-5, -5, 2, 2) }, { n: 2, ...rect(8, 6, 14, 12) }] });
    expect(b?.oblasti).toEqual([{ n: 1, uroven: "p1", oblast_m: { x1: -1, y1: 0, x2: 3, y2: 4 } }, { n: 2, uroven: "p1", oblast_m: { x1: 9, y1: 8, x2: 13, y2: 12 } }]);
    expect(okK0(b)).toBe(true);
  });
  it("рамка выходит за уровень (за 2 м) — срезается; несколько этажей — берётся тот, где рамка; id вне шаблона К0 → null-уровень", () => {
    const two: Level[] = [lv, { ...lv, id: "bad id!", ox: 12, x0: 0, y0: 0, x1: 12, x2: 22 }];
    const a = e.z44rBody({ ...base, whole: false, levels: two, frames: [{ n: 1, ...rect(8, 1, 11, 4) }] });
    expect(a?.oblasti).toEqual([{ n: 1, uroven: "p1", oblast_m: { x1: 9, y1: 3, x2: 12, y2: 6 } }]);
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
  it("пока правка идёт: «Выделить рамкой» и «Весь план» выключены, «Отправить» выключена, объяснение — и счётчик «Осталось 1 из 2» рядом", () => {
    const e = env();
    e.Z44R.sost = "idet"; e.Z44R.ost = 1;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain('data-z44r-err="busytab"');
    expect(h).toContain("Правка этого листа ещё идёт");
    expect(h).toMatch(/data-z44r="draw"[^>]*disabled/);
    expect(h).toMatch(/data-z44r="whole"[^>]*disabled/);
    expect(h).toMatch(/data-z44r="send"[^>]*disabled/);
    expect(h).toContain(`1 из ${DORABOTKA_CFG.pravok_max}`);
    expect(h).not.toMatch(/data-z44r="(ok|rev|again)"/);
    expect(h).not.toMatch(/Вернуть назад/);
    e.Z44R.sost = "net";
    expect(e.z44RamkiHtml(false)).not.toMatch(/data-z44r="draw"[^>]*disabled/);
  });
  it("pozzhe — не ошибка: «В очереди · …», без role=alert, правка не потрачена", () => {
    const e = env();
    e.Z44R.err = "pozzhe"; e.Z44R.whole = true;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain("В очереди ·");
    expect(h).toContain("Правка не потрачена");
    expect(h).toContain('class="z44r-err soft"');
    expect(h).not.toMatch(/data-z44r-err="pozzhe"[^>]*role="alert"|role="alert"[^>]*data-z44r-err="pozzhe"/);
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
    for (const sost of ["net", "ochered", "idet", "gotovo", "sboj"]) {
      e.Z44R.sost = sost; e.Z44R.ver = 4; e.Z44R.err = ""; e.Z44R.rid = RID; e.Z44R.ost = 1; e.Z44R.whole = false; e.Z44R.frames = [{ n: 1, ...rect(1, 1, 2, 2) }]; e.Z44R.baza = 3;
      expect(e.z44RamkiHtml(true), sost).not.toMatch(/[А-Яа-я]/);
      expect(e.z44rNoteHtml(), sost).not.toMatch(/[А-Яа-я]/);
    }
    for (const k of ["busy", "stale", "limit", "pozzhe", "zakryto", "net", "bad", "wait", "close", "queued", "updating", "label", "closeb", "stop", "sboj", "busytab", "orig", "origl", "v1", "v2", "mine", "vn", "prev", "next", "nekorr", "sure", "no", "yes", "thanks", "editwait", "uzhe", "ne_ischerpano", "idet_pravka"]) expect(e.z44rTxt(k, true, { n: 2, a: 3, b: 8 }), k).not.toMatch(/[А-Яа-я]/);
    expect(e.z44rTxt("label", true)).toBe("Corrected layout");
    expect(e.z44rTxt("label", false)).toBe("Скорректированная планировка");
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
    expect(css).toMatch(/@media\(max-width:760px\)\{.*\.z44r \.btn,\.z44r-note \.btn\{min-height:46px\}/);
    expect(css).toMatch(/\.z44r \.btn,\.z44r-note \.btn\{min-height:44px/);
    expect(css).toMatch(/\.z44r \.btn svg,\.z44r-note \.btn svg,/);
    // иконка часов на плашке без своего размера раздувалась в чёрный круг на всю ширину (кадр e2e 17.12)
    expect(css).toMatch(/\.z44r-note b svg\{width:18px;height:18px;[^}]*fill:none/);
    expect(css).toMatch(/\.z44r-lnk\{[^}]*min-height:32px/);
  });
});

describe("К7б · «не жду»: плашка, опрос, подмена плана, метка", () => {
  const sent = (e: Api) => { e.Z44R.whole = true; e.Z44R.ost = 2; return e.z44rSend(); };
  it("«Весь план» → 202: режим рисования выключен (troExit), рамки сняты, плашка и опрос раз в 5 с", async () => {
    const e = env({ ver: 3 });
    await sent(e);
    expect(e.sim.posts).toHaveLength(1);
    expect(e.sim.posts[0]).toMatchObject({ baza: 3, oblasti: [{ n: 1, oblast_m: "ves_plan" }] });
    expect(e.sim.exits).toBe(1);
    expect(e.Z44R.frames).toEqual([]); expect(e.Z44R.whole).toBe(false); expect(e.Z44R.busy).toBe(false);
    expect(e.Z44R.sost).toBe("ochered");
    const n = e.z44rNoteHtml();
    expect(n).toContain(`Исправляем · ${DORABOTKA_CFG.ozhidanie_min_min}–${DORABOTKA_CFG.ozhidanie_max_min} мин`);
    expect(n).toContain('data-z44r="stop"');
    expect(n).not.toContain("Страницу можно закрыть");
    expect(e.sim.timers.map((t) => t.ms)).toEqual([5000]);
    expect(JSON.parse(e.sim.store["z44r:job1"] ?? "{}").baza).toBe(3);
  });
  it("повтор (200) принимается так же, как 202", async () => {
    const e = env();
    e.sim.reply.push({ status: 200, body: { ok: true, nomer: 1, dorabotka: { ostalos: 1, sostoyanie: "idet", versiya: 3 } } });
    await sent(e);
    expect(e.Z44R.sost).toBe("idet"); expect(e.z44rNoteKind()).toBe("wait"); expect(e.sim.exits).toBe(1);
  });
  it("несохранённые ручные правки не теряются: вместо выхода — таб «Вручную»", async () => {
    const e = env();
    const src = block.replace("!troToSend().length", "false");
    expect(src).not.toBe(block);
    await sent(e);   // troToSend() пуст в заглушке → выход; ветка с правками проверяется по тексту блока
    expect(block).toMatch(/else if\(TRO\.on\)\{ try\{z44SetTab\('m'\)/);
  });
  it("отказы при отправке: busy/stale/limit/zakryto — своя фраза, плашки нет; pozzhe — «В очереди», не ошибка; режим рисования остаётся", async () => {
    for (const c of ["busy", "stale", "limit", "pozzhe", "zakryto"]) {
      const e = env();
      e.sim.reply.push({ status: c === "limit" ? 429 : 409, body: { ok: false, error: c } });
      await sent(e);
      expect(e.Z44R.err, c).toBe(c); expect(e.sim.exits).toBe(0); expect(e.z44rNoteKind()).toBe("");
      expect(e.z44RamkiHtml(false)).toContain(`data-z44r-err="${c}"`);
    }
  });
  it("опрос: 5 с, в скрытой вкладке 30 с; пока идёт — шлёт edits, готово → перезагрузка за новым планом", async () => {
    const e = env({ ver: 3 });
    await sent(e);
    e.sim.dor = { ostalos: 1, sostoyanie: "idet", versiya: 3 };
    e.sim.hidden = true; e.sim.timers.length = 0;
    await e.z44rTick();
    expect(e.sim.timers.map((t) => t.ms)).toEqual([30000]);
    e.sim.hidden = false; e.sim.timers.length = 0;
    await e.z44rTick();
    expect(e.sim.timers.map((t) => t.ms)).toEqual([5000]);
    expect(e.sim.reloads).toBe(0);
    e.sim.dor = { ostalos: 1, sostoyanie: "gotovo", versiya: 4 };
    e.sim.timers.length = 0;
    await e.z44rTick();
    expect(e.sim.reloads).toBe(1);          // версия тура в HTML — подмена только перезагрузкой
    expect(e.sim.timers).toEqual([]);       // опрос закончился
    expect(e.z44rNoteKind()).toBe("updating");
    expect(e.z44rNoteHtml()).toContain("Готово · обновляем план…");
  });
  it("перезагрузка откладывается, пока идёт пересборка / 3D; цикла перезагрузок нет (не больше 2 на версию)", async () => {
    const e = env({ ver: 3 });
    e.sim.busy = true;
    e.z44rTake({ ostalos: 1, sostoyanie: "gotovo", versiya: 4 });
    expect(e.sim.reloads).toBe(0);
    expect(e.sim.timers.map((t) => t.ms)).toEqual([2000]);
    const f = env({ ver: 3 });
    f.sim.session["z44r-rl:job1:4"] = "2";
    f.z44rTake({ ostalos: 1, sostoyanie: "gotovo", versiya: 4 });
    expect(f.sim.reloads).toBe(0);
  });
  it("после перезагрузки (версия страницы = версии сервера) при одной версии: метка «Скорректированная планировка» без листалки; ни «Вернуть назад», ни «Сравнить», ни «Принять»", async () => {
    const e = env({ ver: 4 });
    e.sim.store["z44r:job1"] = JSON.stringify({ rid: RID, nomer: 1, since: 1, baza: 3 });
    e.sim.dor = { ostalos: 1, sostoyanie: "gotovo", versiya: 4 };
    await e.z44rResume();
    expect(e.z44rNoteKind()).toBe("");
    expect(e.z44rNoteHtml()).toBe("");
    expect(code).not.toMatch(/Вернуть назад|Undo correction|data-z44r="(rev|cmp|closecmp)"|vernut|Сравнить|Было \| Стало/);
    expect(e.sim.reloads).toBe(0);
  });
  it("«Отменить» малой ссылкой в очереди: delo=otmenit, плашка уходит", async () => {
    const e = env();
    await sent(e);
    e.sim.reply.push({ status: 200, body: { ok: true, dorabotka: { ostalos: 2, sostoyanie: "net", versiya: 3 } } });
    await e.z44rDecide("otmenit");
    expect(e.sim.posts.at(-1)).toMatchObject({ delo: "otmenit" });
    expect(e.z44rNoteKind()).toBe("");
    expect(e.Z44R.ost).toBe(2);
  });
  it("сбой: «Не получилось — правка не потрачена. Можно попробовать ещё раз», рисование снова доступно; без записи этого устройства плашки нет", async () => {
    const e = env();
    await sent(e);
    e.sim.dor = { ostalos: 2, sostoyanie: "sboj", versiya: 3 };
    e.z44rTake(e.sim.dor);
    expect(e.z44rNoteKind()).toBe("sboj");
    expect(e.z44rNoteHtml()).toContain("Не получилось — правка не потрачена. Можно попробовать ещё раз");
    expect(e.z44RamkiHtml(false)).not.toMatch(/data-z44r="draw"[^>]*disabled/);
    const f = env();
    f.z44rTake({ ostalos: 2, sostoyanie: "sboj", versiya: 3 });
    expect(f.z44rNoteKind()).toBe("");
  });
  it("долгая очередь — «В очереди · дольше обычного, это не ошибка», без role=alert", async () => {
    const e = env();
    await sent(e);
    e.Z44R.since = Date.now() - DORABOTKA_CFG.ozhidanie_max_min * 2 * 60000 - 1000;
    expect(e.z44rNoteKind()).toBe("queued");
    const n = e.z44rNoteHtml();
    expect(n).toContain("В очереди · дольше обычного, это не ошибка");
    expect(n).not.toContain("alert");
  });
  it("после перезагрузки время начала правки читается целиком (не обрезается до 32 бит): плашка «Исправляем», не «дольше обычного»", async () => {
    const e = env({ ver: 3 });
    e.sim.store["z44r:job1"] = JSON.stringify({ rid: RID, nomer: 1, since: Date.now() - 5000, baza: 3 });
    e.sim.dor = { ostalos: 1, sostoyanie: "idet", versiya: 3 };
    await e.z44rResume();
    expect(Math.abs(Date.now() - Number(e.Z44R.since))).toBeLessThan(60000);
    expect(e.z44rNoteKind()).toBe("wait");
  });
  it("вернулись на вкладку: идёт — сразу опрос, а не через 30 с", async () => {
    const e = env();
    await sent(e);
    e.sim.dor = { ostalos: 1, sostoyanie: "idet", versiya: 3 };
    e.sim.timers.length = 0;
    e.z44rVis();
    await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
    expect(e.sim.timers.map((t) => t.ms)).toEqual([5000]);
  });
  it("выключатель ВЫКЛ — плашки нет вовсе", () => {
    const e = env({ on: false });
    e.Z44R.sost = "gotovo"; e.Z44R.ver = 3;
    expect(e.z44rNoteHtml()).toBe("");
  });
  it("в блоке нет «Принять», «нейросеть» и ожидания, блокирующего экран", () => {
    expect(block).not.toMatch(/data-z44r="ok"|'ok'|>Принять<|>Accept</);
    expect(block).not.toContain("z44r-wait");
    expect(css).not.toContain("z44r-viewing");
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

describe("К7в · листание версий, красная «Планировка некорректна», «Редактировать»", () => {
  const V = (cur: number, mine: number[] = [], n = 3): Ver[] =>
    [0, 1, 2].slice(0, n).map((i) => ({ nomer: i, podpis: ["iskhodnaya", "pervaya", "vtoraya"][i]!, tekushchaya: i === cur, ruchnaya: mine.includes(i) }));
  const withV = (cur: number, o: { en?: boolean; mine?: number[]; n?: number; ver?: number; tro?: boolean } = {}) => {
    const e = env({ en: o.en, ver: o.ver, tro: o.tro });
    e.Z44R.versii = e.z44rVersii(V(cur, o.mine, o.n)); e.Z44R.sost = "net"; e.Z44R.ost = 0;
    return e;
  };
  const click = (e: Api, act: string, self = true) => {
    const b: Record<string, unknown> = { getAttribute: () => act, disabled: false }; b.closest = (s: string) => (s === "[data-z44r]" ? b : null);
    const t = self ? b : { closest: (s: string) => (s === "[data-z44r]" ? b : null) };
    e.z44rClick({ target: t, preventDefault: () => {}, stopPropagation: () => {} });
  };
  const tick = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };

  it("версии с сервера: порядок по номеру, не больше трёх, повторы и чужое отброшены; подпись по номеру, если не пришла", () => {
    const e = env();
    const l = e.z44rVersii([{ nomer: 2, podpis: "vtoraya" }, { nomer: 0 }, { nomer: 1, tekushchaya: true, ruchnaya: true }, { nomer: 1 }, { nomer: 3 }, null, { nomer: "1" }]);
    expect(l.map((v) => v.nomer)).toEqual([0, 1, 2]);
    expect(l.map((v) => v.podpis)).toEqual(["iskhodnaya", "pervaya", "vtoraya"]);
    expect(l[1]).toMatchObject({ tekushchaya: true, ruchnaya: true });
    expect(e.z44rVersii("x")).toEqual([]);
  });
  it("листалка: меньше двух версий — блока нет; показанная — `tekushchaya`, без отметки — последняя; соседи -1 на краях", () => {
    const e = env();
    expect(e.z44rVersView(e.z44rVersii([]))).toBeNull();
    expect(e.z44rVersView(e.z44rVersii(V(0, [], 1)))).toBeNull();
    expect(e.z44rVersView(e.z44rVersii(V(0)))).toMatchObject({ i: 0, prev: -1, next: 1 });
    expect(e.z44rVersView(e.z44rVersii(V(1)))).toMatchObject({ i: 1, prev: 0, next: 2 });
    expect(e.z44rVersView(e.z44rVersii(V(2)))).toMatchObject({ i: 2, prev: 1, next: -1 });
    expect(e.z44rVersView(e.z44rVersii(V(-1)))).toMatchObject({ i: 2 });
  });
  it("подписи: «Исходная», «1-я исправленная», «2-я исправленная»; ручная правка — «· с вашими правками»; EN без кириллицы", () => {
    const e = env(), f = env({ en: true });
    const l = e.z44rVersii(V(0, [1]));
    expect(l.map((v) => e.z44rVName(v))).toEqual(["Исходная", "1-я исправленная · с вашими правками", "2-я исправленная"]);
    expect(l.map((v) => f.z44rVName(v, true)).join("|")).toBe("Original|1st correction · with your edits|2nd correction");
    expect(f.z44rVName(l[1]!, true)).not.toMatch(/[А-Яа-я]/);
  });
  it("плашка с листалкой: подпись, «версия N из M», три точки; на «Исходной» заголовок без галочки; на краях стрелка неактивна", () => {
    const e = withV(1);
    const n = e.z44rNoteHtml();
    expect(e.z44rNoteKind()).toBe("vers");
    expect(n).toContain("Скорректированная планировка");
    expect(n).toContain("1-я исправленная"); expect(n).toContain("версия 2 из 3");
    expect(n.match(/<s[ >]/g)).toHaveLength(3); expect(n.match(/<s class="on">/g)).toHaveLength(1);
    expect(n).not.toMatch(/data-z44r="(prev|next)"[^>]*disabled/);
    const o = withV(0).z44rNoteHtml();
    expect(o).toContain("Исходная планировка"); expect(o).toContain('data-z44r-vname="0"');
    expect(o).toMatch(/data-z44r="prev"[^>]*disabled/); expect(o).not.toMatch(/data-z44r="next"[^>]*disabled/);
    expect(withV(2).z44rNoteHtml()).toMatch(/data-z44r="next"[^>]*disabled/);
    expect(withV(1, { mine: [1] }).z44rNoteHtml()).toContain("1-я исправленная · с вашими правками");
  });
  it("одна версия — блока нет; идёт правка — вместо листалки «Исправляем»; EN — без кириллицы", () => {
    const e = withV(0, { n: 1 });
    expect(e.z44rNoteKind()).toBe(""); expect(e.z44rNoteHtml()).toBe("");
    const f = withV(1); f.Z44R.sost = "idet";
    expect(f.z44rNoteKind()).toBe("wait"); expect(f.z44rNoteHtml()).not.toContain("z44r-vr");
    const g = withV(2, { en: true, mine: [2] });
    expect(g.z44rNoteHtml()).not.toMatch(/[А-Яа-я]/);
    expect(g.z44rNoteHtml()).toContain("2nd correction · with your edits");
  });
  it("стрелки неактивны, пока идёт выбор версии", () => {
    const e = withV(1); e.Z44R.vpick = true;
    const n = e.z44rNoteHtml();
    expect(n).toMatch(/data-z44r="prev"[^>]*disabled/); expect(n).toMatch(/data-z44r="next"[^>]*disabled/);
  });
  it("кнопка «Планировка некорректна»: только при «Осталось 0», без правки в работе, до отправки и в туре агента", () => {
    const e = env();
    const ok = { taby: true, ost: 0, busy: false, nekorr: false };
    expect(e.z44rNekorrShow(ok)).toBe(true);
    for (const bad of [{ taby: false }, { ost: 1 }, { ost: null }, { busy: true }, { nekorr: true }]) expect(e.z44rNekorrShow({ ...ok, ...bad }), JSON.stringify(bad)).toBe(false);
    expect(e.z44rNekorrShow(null)).toBe(false);
  });
  it("полоса кнопок: при «Осталось 0» красная кнопка (RU/EN), «Осталось» остаётся; при 1 — только счётчик; при 2 — ничего; идёт правка — строка про «Редактировать»", () => {
    const e = env(); e.Z44R.sost = "net";
    e.Z44R.ost = 0; let p = e.z44rBarParts(false);
    expect(p.mid).toContain("Планировка некорректна"); expect(p.mid).toContain('data-z44r="nekorr"'); expect(p.pre).toContain("data-z44r-bmeter"); expect(p.pre).toContain(`0 из ${DORABOTKA_CFG.pravok_max}`);
    expect(e.z44rBarParts(true).mid).toContain("Layout is incorrect");
    e.Z44R.ost = 1; p = e.z44rBarParts(false);
    expect(p.mid).toBe(""); expect(p.pre).toContain(`1 из ${DORABOTKA_CFG.pravok_max}`);
    e.Z44R.ost = DORABOTKA_CFG.pravok_max; p = e.z44rBarParts(false);
    expect(p).toMatchObject({ pre: "", mid: "", under: "", busy: false });
    e.Z44R.ost = 1; e.Z44R.sost = "idet"; p = e.z44rBarParts(false);
    expect(p.busy).toBe(true); expect(p.mid).toBe("");
    expect(p.under).toContain("«Редактировать» станет доступна, когда исправление закончится");
    expect(e.z44rBarParts(true).under).toContain("“Edit” will be available when the fix is done");
    expect(e.z44rBarParts(true).under).not.toMatch(/[А-Яа-я]/);
  });
  it("после «Спасибо» кнопка не возвращается; ошибка — спокойный текст под кнопкой, без «нейросеть»", () => {
    const e = env(); e.Z44R.sost = "net"; e.Z44R.ost = 0; e.Z44R.nekorr = true;
    expect(e.z44rBarParts(false).mid).toBe("");
    e.Z44R.nekorr = false; e.Z44R.nerr = "ne_ischerpano";
    const p = e.z44rBarParts(false);
    expect(p.under).toContain('data-z44r-nerr="ne_ischerpano"'); expect(p.under).toContain("Правки рамкой ещё остались");
    expect(p.under).not.toMatch(/нейросет/i);
  });
  it("«Поправить рамкой» при «Осталось 0» неактивна с пометкой «Правки закончились»", () => {
    const e = env(); e.Z44R.st = "draw"; e.Z44R.whole = true; e.Z44R.ost = 0;
    const h = e.z44RamkiHtml(false);
    expect(h).toContain("Правки закончились"); expect(h).toMatch(/data-z44r="send"[^>]*disabled/);
  });
  it("окна: «Вы уверены…» — «Нет, вернуться» основная, «Да» обычная; «Спасибо…» + «Закрыть»; EN без кириллицы", () => {
    const e = env(); e.Z44R.dlg = "ask";
    const a = e.z44rDlgHtml();
    expect(a).toContain("Вы уверены, что ни один из вариантов планировки нельзя взять в работу?");
    expect(a).toMatch(/class="btn cta"[^>]*data-z44r="dno"[^>]*>Нет, вернуться</); expect(a).toMatch(/class="btn"[^>]*data-z44r="dyes"[^>]*>Да</);
    e.Z44R.dlg = "thanks";
    const t = e.z44rDlgHtml();
    expect(t).toContain("Спасибо, информация будет разобрана нашими специалистами."); expect(t).toContain(">Закрыть<");
    const f = env({ en: true }); f.Z44R.dlg = "ask"; expect(f.z44rDlgHtml()).not.toMatch(/[А-Яа-я]/);
    f.Z44R.dlg = "thanks"; expect(f.z44rDlgHtml()).not.toMatch(/[А-Яа-я]/);
    expect(env().z44rDlgHtml()).toBe("");
  });
  it("нажатия: красная кнопка открывает окно, «Нет» и подложка закрывают; при «Осталось 1» окно не открывается", () => {
    const e = env(); e.Z44R.sost = "net"; e.Z44R.ost = 1;
    click(e, "nekorr"); expect(e.Z44R.dlg).toBe("");
    e.Z44R.ost = 0; click(e, "nekorr"); expect(e.Z44R.dlg).toBe("ask");
    click(e, "dno"); expect(e.Z44R.dlg).toBe("");
    click(e, "nekorr"); click(e, "dback", false); expect(e.Z44R.dlg).toBe("ask");
    click(e, "dback", true); expect(e.Z44R.dlg).toBe("");
  });
  it("листание: «→» шлёт delo=vybrat с номером соседней версии и свежим request_id; версия тура другая — страница берёт тур заново", async () => {
    const e = withV(1, { ver: 3, tro: false }); e.Z44R.ost = 1;
    e.sim.reply.push({ status: 200, body: { ok: true, dorabotka: { ostalos: 1, sostoyanie: "net", versiya: 5, versii: V(2) } } });
    await e.z44rVybrat(1);
    expect(e.sim.posts[0]).toMatchObject({ k: K, delo: "vybrat", nomer_versii: 2 });
    expect(String(e.sim.posts[0]!.request_id)).toMatch(/^[A-Za-z0-9_-]{16,}$/);
    expect(e.sim.urls[0]).toMatch(/\/api\/trial\/job1\/dorabotka$/);
    expect((e.Z44R.versii as Ver[]).map((v) => v.tekushchaya)).toEqual([false, false, true]);
    expect(e.Z44R.ost).toBe(1);               // листание «Осталось» не двигает
    expect(e.sim.reloads).toBe(1);
    e.Z44R.updating = false;
    e.sim.reply.push({ status: 200, body: { ok: true, repeated: true } });
    await e.z44rVybrat(-1);
    expect(e.sim.posts[1]).toMatchObject({ delo: "vybrat", nomer_versii: 1 });
    expect(e.sim.posts[1]!.request_id).not.toBe(e.sim.posts[0]!.request_id);
  });
  it("ответ без `versii`: страница сама читает edits; листание 0→1→2→0 — номера запросов", async () => {
    const e = withV(0, { ver: 3, tro: false }); e.Z44R.ost = 1;
    const seq: number[] = [];
    for (const [dir, to] of [[1, 1], [1, 2], [-1, 1], [-1, 0]] as const) {
      e.Z44R.updating = false;
      const i = (e.Z44R.versii as Ver[]).findIndex((v) => v.tekushchaya);
      e.sim.dor = { ostalos: 1, sostoyanie: "net", versiya: 3, versii: V(to) };
      e.sim.reply.push({ status: 200, body: { ok: true } });
      await e.z44rVybrat(dir);
      seq.push(e.sim.posts.at(-1)!.nomer_versii as number);
      expect(i).toBe(to - dir);
      expect((e.Z44R.versii as Ver[]).findIndex((v) => v.tekushchaya)).toBe(to);
    }
    expect(seq).toEqual([1, 2, 1, 0]);
  });
  it("отказы листания: правка в работе (idet_pravka) и уже подтверждено (uzhe_podtverzhdeno) — спокойный текст под листалкой, страница не перезагружается", async () => {
    for (const [code, key] of [["idet_pravka", "idet_pravka"], ["uzhe_podtverzhdeno", "uzhe"]] as const) {
      const e = withV(1, { tro: false });
      e.sim.dor = { ostalos: 1, sostoyanie: "net", versiya: 3, versii: V(1) };
      e.sim.reply.push({ status: 409, body: { ok: false, error: code } });
      await e.z44rVybrat(1);
      expect(e.Z44R.verr).toBe(key); expect(e.sim.reloads).toBe(0);
      const n = e.z44rNoteHtml();
      expect(n).toContain(`data-z44r-verr="${key}"`); expect(n).not.toMatch(/нейросет/i);
    }
    const f = withV(1, { tro: false });
    f.sim.reply.push({ status: 500, body: null });
    await f.z44rVybrat(-1);
    expect(f.Z44R.verr).toBe("_"); expect(f.Z44R.vpick).toBe(false);
  });
  it("листание не идёт на краях, при идущей правке и повторно, пока запрос не вернулся", async () => {
    const e = withV(0); await e.z44rVybrat(-1); expect(e.sim.posts).toHaveLength(0);
    const f = withV(1); f.Z44R.sost = "idet"; await f.z44rVybrat(1); expect(f.sim.posts).toHaveLength(0);
    const g = withV(1); g.Z44R.vpick = true; await g.z44rVybrat(1); expect(g.sim.posts).toHaveLength(0);
  });
  it("«Да» → POST …/nekorrektna с k и request_id, «Спасибо», кнопка пропадает; повтор «Да» тем же request_id", async () => {
    const e = env(); e.Z44R.sost = "net"; e.Z44R.ost = 0; e.Z44R.dlg = "ask";
    e.sim.reply.push({ status: 202, body: { ok: true, repeated: false, nekorrektna: true } });
    await e.z44rNekorrSend();
    expect(e.sim.urls[0]).toMatch(/\/api\/trial\/job1\/nekorrektna$/);
    expect(Object.keys(e.sim.posts[0]!).sort()).toEqual(["k", "request_id"]);
    expect(e.sim.posts[0]!.k).toBe(K);
    expect(e.Z44R.dlg).toBe("thanks"); expect(e.Z44R.nekorr).toBe(true);
    expect(e.z44rBarParts(false).mid).toBe("");
    e.Z44R.nekorr = false; e.Z44R.dlg = "ask";
    e.sim.reply.push({ status: 200, body: { ok: true, repeated: true, nekorrektna: true } });
    await e.z44rNekorrSend();
    expect(e.sim.posts[1]!.request_id).toBe(e.sim.posts[0]!.request_id);
  });
  it("«Да» → 409 ne_ischerpano / idet_pravka / uzhe_podtverzhdeno: окно закрыто, под кнопкой спокойный текст, «нейросеть» нет", async () => {
    for (const [code, key] of [["ne_ischerpano", "ne_ischerpano"], ["idet_pravka", "idet_pravka"], ["uzhe_podtverzhdeno", "uzhe"]] as const) {
      const e = env(); e.Z44R.sost = "net"; e.Z44R.ost = 0; e.Z44R.dlg = "ask";
      e.sim.dor = { ostalos: 1, sostoyanie: "net", versiya: 3 };
      e.sim.reply.push({ status: 409, body: { ok: false, error: code } });
      await e.z44rNekorrSend();
      expect(e.Z44R.dlg).toBe(""); expect(e.Z44R.nekorr).toBe(false); expect(e.Z44R.nerr).toBe(key);
      const u = e.z44rBarParts(false).under;
      expect(u).toContain(`data-z44r-nerr="${key}"`); expect(u).not.toMatch(/нейросет/i);
      if (code === "ne_ischerpano") expect(e.Z44R.ost).toBe(1);   // статус обновлён с сервера — кнопка уходит сама
    }
  });
  it("после перезагрузки сервер говорит `nekorrektna:true` — кнопки нет; сеть упала — окно закрыто, ошибка «net»", async () => {
    const e = env({ ver: 3 });
    e.sim.dor = { ostalos: 0, sostoyanie: "net", versiya: 3, nekorrektna: true, versii: V(2) };
    await e.z44rResume();
    expect(e.Z44R.nekorr).toBe(true); expect(e.z44rBarParts(false).mid).toBe("");
    const f = env(); f.Z44R.sost = "net"; f.Z44R.ost = 0; f.Z44R.dlg = "ask";
    f.sim.reply.push({ status: 0, body: null });
    await f.z44rNekorrSend(); await tick();
    expect(f.Z44R.dlg).toBe(""); expect(f.Z44R.nerr).toBeTruthy();
  });
  it("в блоке нет «Вернуть назад», «Сравнить», «Было | Стало», «Принять», зашитых путей без `k` и слова «нейросеть»", () => {
    expect(code + css.replace(/\/\*[\s\S]*?\*\//g, "")).not.toMatch(/Вернуть назад|Undo correction|Сравнить|Было \| Стало|>Принять<|нейросет/);
    expect(block).toContain("'nekorrektna'");
  });
});
