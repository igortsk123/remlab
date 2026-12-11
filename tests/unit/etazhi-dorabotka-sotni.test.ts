// «Доработать» на листе сотни (T-20261210-p-dorabotka): текст ≥3 букв, рамка плана → рамка на фото, переходник листалки сотни,
// рисунок версии вместо iframe, «Было — ваш лист | Стало» с переключателем «Прежний план». Среда vitest — node: DOM подменён малой заглушкой.

import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DORABOTKA_TEKST_MIN, dorabotkaIn } from "@/contracts/etazhi-dorabotka";
import { narisovatPervuyu, planVersiiIz, sdelatPervuyuSotni, zagruzitPlanVersii1 } from "@/lib/etazhi/stranica/dorabotka-sotni-versiya1";
import { ramkaNaFoto } from "@/lib/etazhi/stranica/dorabotka-foto";
import { ekranSravnenieFoto, type OpciiFoto } from "@/lib/etazhi/stranica/dorabotka-sravnenie-foto";
import { adresLista, idIzAdresa, listyIz, sdelatListalkuSotni, type Pager, type Sreda } from "@/lib/etazhi/stranica/dorabotka-sotni";
import { oblastSvg, podmenitKolonku } from "@/lib/etazhi/stranica/dorabotka-sotni-risunok";
import { podskazkaTeksta, schyotchik, tekstGodnyj, TEKST_MAX, TEKST_MIN, znakov } from "@/lib/etazhi/stranica/dorabotka-tekst";
import { VES, type Dolya } from "@/lib/etazhi/stranica/geom";
import type { Stsena, Vybor } from "@/lib/etazhi/stranica/stsena";

import { ITOG } from "../../e2e/etazhi-dorabotka/listy";

// ── заглушка DOM: ровно то, что трогают el/knopka и проверяемые функции ──────────────────────────────────────────────────────────
class FEl {
  attrs: Record<string, string> = {};
  children: FEl[] = [];
  text = "";
  hidden = false;
  parent: FEl | null = null;
  dataset: Record<string, string> = {};
  listeners: Record<string, (() => void)[]> = {};
  risovat = vi.fn();
  constructor(public tag: string) {}
  setAttribute(k: string, v: string) { this.attrs[k] = v; }
  getAttribute(k: string) { return this.attrs[k] ?? null; }
  addEventListener(t: string, f: () => void) { (this.listeners[t] ??= []).push(f); }
  click() { (this.listeners.click ?? []).forEach((f) => f()); }
  append(...x: (FEl | string)[]) {
    for (const k of x) {
      if (typeof k === "string") this.text += k;
      else { k.parent = this; this.children.push(k); }
    }
  }
  replaceChildren() { this.children = []; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }
  set textContent(v: string) { this.text = v; }
  get textContent() { return this.text; }
  deep(): FEl[] { return this.children.flatMap((c) => [c, ...c.deep()]); }
  knopki(t: string): FEl[] { return this.deep().filter((e) => e.tag === "button" && e.text === t); }
}
beforeEach(() => { vi.stubGlobal("document", { createElement: (t: string) => new FEl(t) }); });
afterEach(() => { vi.unstubAllGlobals(); });

// ── текст (ж) ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
describe("текст «что исправить»", () => {
  it("меньше трёх букв или одни знаки — нельзя; три буквы — можно", () => {
    for (const t of ["", "  ", "..", "а б", "!!!", " ? "]) expect(tekstGodnyj(t), JSON.stringify(t)).toBe(false);
    for (const t of ["дом", "  стена тут ", "12 м"]) expect(tekstGodnyj(t), t).toBe(true);
    expect(znakov("а, б. в")).toBe(3);
  });
  it("предел из общего json: длиннее — нельзя, подсказка называет предел", () => {
    expect(tekstGodnyj("я".repeat(TEKST_MAX))).toBe(true);
    expect(tekstGodnyj("я".repeat(TEKST_MAX + 1))).toBe(false);
    expect(podskazkaTeksta("я".repeat(TEKST_MAX + 1))).toContain(String(TEKST_MAX));
    expect(podskazkaTeksta("ок")).toContain("3");
    expect(podskazkaTeksta("стена")).toBe("");
    expect(schyotchik("абв")).toBe(`3 / ${TEKST_MAX}`);
  });
});

describe("текст: сервер и кнопка согласованы", () => {
  const body = (tekst: string) => ({ stranica: "s", list: "l", oblast: "ves_plan", tekst, request_id: "12345678" });
  it("ручка не принимает короче трёх знаков и принимает от трёх; число то же, что у кнопки", () => {
    expect(TEKST_MIN).toBe(DORABOTKA_TEKST_MIN);
    for (const t of ["", "  ", "да", "  ну "]) expect(dorabotkaIn.safeParse(body(t)).success, JSON.stringify(t)).toBe(false);
    for (const t of ["дом", "  дом  "]) expect(dorabotkaIn.safeParse(body(t)).success, t).toBe(true);
    expect(dorabotkaIn.safeParse(body("я".repeat(TEKST_MAX + 1))).success).toBe(false);
  });
  it("всё, что пропускает кнопка, пропускает и сервер", () => {
    for (const t of ["дом", "стена тут", "12 м", "а, б. в"]) {
      expect(tekstGodnyj(t)).toBe(true);
      expect(dorabotkaIn.safeParse(body(t)).success, t).toBe(true);
    }
  });
});

// ── рамка на фото ─────────────────────────────────────────────────────────────────────────────────────────────────────────
// px = 100·x + 50, 80·y + 20; лист 1000×800
const stena = (a: [number, number], b: [number, number]) => ({
  from: a, to: b, px_from: [100 * a[0] + 50, 80 * a[1] + 20], px_to: [100 * b[0] + 50, 80 * b[1] + 20],
});
const PLAN = {
  image_px: [1000, 800],
  levels: [
    { id: "L0", walls: [stena([0, 0], [6, 0]), stena([6, 0], [6, 5]), stena([6, 5], [0, 5]), stena([0, 5], [0, 0])] },
    { id: "L1", walls: [stena([0, 0], [4, 0])] },
  ],
};

describe("рамка плана → рамка на фото листа (как ramka_px воркера)", () => {
  it("аффинная привязка по концам стен: метры → доли фото", () => {
    const d = ramkaNaFoto(PLAN, { x1: 1, y1: 1, x2: 3, y2: 2 }, "L0")!;
    expect(d.x).toBeCloseTo(0.15, 6);   // 150 px из 1000
    expect(d.w).toBeCloseTo(0.2, 6);    // 150…350
    expect(d.y).toBeCloseTo(0.125, 6);  // 100 px из 800
    expect(d.h).toBeCloseTo(0.1, 6);    // 100…180
  });
  it("весь план — вся фото; без уровня берётся первый этаж", () => {
    expect(ramkaNaFoto(PLAN, "ves_plan", null)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
    expect(ramkaNaFoto(PLAN, { x1: 1, y1: 1, x2: 3, y2: 2 }, null)).toEqual(ramkaNaFoto(PLAN, { x1: 1, y1: 1, x2: 3, y2: 2 }, "L0"));
  });
  it("рамка за краем листа зажимается, целиком за листом — null", () => {
    const d = ramkaNaFoto(PLAN, { x1: 5, y1: 4, x2: 20, y2: 30 }, "L0")!;
    expect(d.x + d.w).toBeCloseTo(1, 6);
    expect(d.y + d.h).toBeCloseTo(1, 6);
    expect(ramkaNaFoto(PLAN, { x1: 50, y1: 50, x2: 60, y2: 60 }, "L0")).toBeNull();
  });
  it("привязать нельзя — null, а не выдумка: точек меньше трёх, точки на прямой, нет этажа, нет размера листа", () => {
    const o = { x1: 0, y1: 0, x2: 1, y2: 1 };
    expect(ramkaNaFoto(PLAN, o, "L1")).toBeNull();                                  // две точки
    expect(ramkaNaFoto(PLAN, o, "L9")).toBeNull();
    expect(ramkaNaFoto({ ...PLAN, image_px: null }, o, "L0")).toBeNull();
    const pryamaya = { image_px: [100, 100], levels: [{ id: "L0", walls: [stena([0, 0], [1, 0]), stena([1, 0], [2, 0]), stena([2, 0], [3, 0])] }] };
    expect(ramkaNaFoto(pryamaya, o, "L0")).toBeNull();
    expect(ramkaNaFoto(null, o, null)).toBeNull();
  });
});

// ── переходник листалки сотни (а) ─────────────────────────────────────────────────────────────────────────────────────────
const SHEETS = { sheets: [{ id: "e001-aa", list: "../img/e001-aa-list.jpg" }, { id: "e002-bb" }, { id: "BAD ID" }, { id: 5 }, null], index: "../" };

function sreda(search: string, pager?: Pager) {
  const assign = vi.fn();
  const s: Sreda = {
    location: { search, hash: "#x", pathname: "/test/sotnya/t/" }, baseURI: "https://remont-lab.online/test/sotnya/t/index.html",
    pager: () => pager, json: async (u) => (u.endsWith("/t/sheets.json") ? SHEETS : null), assign,
  };
  return { s, assign };
}

describe("листалка сотни: адрес и список", () => {
  it("?p= чистится как на странице; адрес соседа держит запрос и якорь", () => {
    expect(idIzAdresa("?o=k&p=E001-aa<x>")).toBe("001-aax");           // как `replace(/[^a-z0-9-]/g,'')` страницы: заглавные и знаки вон
    expect(idIzAdresa("?p=" + "a".repeat(60))).toHaveLength(40);
    expect(idIzAdresa("")).toBe("");
    expect(adresLista("?o=k&p=e001-aa", "#plan", "e002-bb")).toBe("?o=k&p=e002-bb#plan");
  });
  it("sheets.json: мусорные записи пропускаются, адрес фото — от страницы", () => {
    const l = listyIz(SHEETS, "https://remont-lab.online/test/sotnya/t/index.html");
    expect(l.map((x) => x.name)).toEqual(["e001-aa", "e002-bb"]);
    expect(l[0]!.sheet).toBe("https://remont-lab.online/test/sotnya/img/e001-aa-list.jpg");
    expect(l[1]!.sheet).toBeNull();
    expect(listyIz(null, "https://x/")).toEqual([]);
    expect(listyIz({ sheets: "нет" }, "https://x/")).toEqual([]);
  });
  it("текущий лист, соседи, открыть лист; листа страницы нет в списке — загрузка false", async () => {
    const { s, assign } = sreda("?o=k&p=e002-bb");
    const l = sdelatListalkuSotni(s);
    expect(l.zagruzheno()).toBe(false);
    expect(await l.zagruzit()).toBe(true);
    expect(l.tekushij().name).toBe("e002-bb");
    expect(l.sosedi().mesto).toBe(1);
    expect(l.naiti("e001-aa")?.j).toBe(0);
    expect(l.naiti("net")).toBeNull();
    l.otkrytList(0, 0);
    expect(assign).toHaveBeenCalledWith("/test/sotnya/t/?o=k&p=e001-aa#x");
    l.otkrytList(0, 9);
    expect(assign).toHaveBeenCalledTimes(1);
    expect(await sdelatListalkuSotni(sreda("?p=zzz").s).zagruzit()).toBe(false);
  });
  it("запрет листания: guard и обёртка go; пока нельзя — не листаем и не сбрасываем", () => {
    const go = vi.fn();
    const pager: Pager = { go, state: () => ({ id: "e001-aa", n: 2, i: 1 }) };
    let mozhno = false;
    const priSmene = vi.fn();
    sdelatListalkuSotni(sreda("?p=e001-aa", pager).s).obernut({ mozhnoListat: () => mozhno, priSmene });
    pager.go(1);
    expect(go).not.toHaveBeenCalled();
    expect(pager.guard!()).toBe(false);
    expect(priSmene).not.toHaveBeenCalled();
    mozhno = true;
    pager.go(1);
    expect(go).toHaveBeenCalledWith(1);
    expect(pager.guard!()).toBe(true);
    expect(priSmene).toHaveBeenCalledTimes(2);
  });
  it("страница без __pager — обёртка ничего не делает и не падает", () => {
    expect(() => sdelatListalkuSotni(sreda("?p=e001-aa").s).obernut({ mozhnoListat: () => true, priSmene: () => {} })).not.toThrow();
  });
});

// ── рисунок версии вместо iframe (б) ──────────────────────────────────────────────────────────────────────────────────────
const SVG = `<svg width="890" height="690" viewBox="-45 -45 890 690"><text x="200" y="300">Кухня</text></svg>`;
const bezStseny = (calls: unknown[][]) => ((...a: unknown[]) => { calls.push(a); const s = new FEl("div"); return s as unknown as Stsena; }) as never;

describe("рамка на SVG версии, не на iframe тура", () => {
  it("доли картинки → метры от viewBox этого SVG; весь план — «ves_plan»; нет рамки — null", () => {
    expect(oblastSvg({ ramka: { x: 0.1, y: 0.2, w: 0.5, h: 0.4 }, ves: false }, SVG)).toEqual({ x1: 0.44, y1: 0.93, x2: 4.89, y2: 3.69 });
    expect(oblastSvg({ ramka: { ...VES }, ves: true }, SVG)).toBe("ves_plan");
    expect(oblastSvg({ ramka: null, ves: false }, SVG)).toBeNull();
    expect(oblastSvg({ ramka: { x: 0, y: 0, w: 1, h: 1 }, ves: false }, "<svg></svg>")).toBeNull();
  });
  it("колонка: прежнее скрывается, рисунок встаёт, «вернуть» возвращает всё как было (и только раз)", () => {
    const kol = new FEl("div"), cap = new FEl("span"), fr = new FEl("iframe"), uzheSkryt = new FEl("em");
    uzheSkryt.hidden = true;
    kol.append(cap, fr, uzheSkryt);
    const calls: unknown[][] = [];
    const v: Vybor = { ramka: null, ves: false };
    const p = podmenitKolonku(kol as unknown as HTMLElement, SVG, v, { alt: "лист", pravit: true, sdelat: bezStseny(calls) });
    expect([cap.hidden, fr.hidden, uzheSkryt.hidden]).toEqual([true, true, true]);
    expect(kol.children).toHaveLength(4);
    expect(String(calls[0]![0])).toMatch(/^data:image\/svg\+xml/);
    expect(calls[0]![2]).toBe(v);                                       // та же рамка черновика
    p.vernut();
    p.vernut();
    expect([cap.hidden, fr.hidden, uzheSkryt.hidden]).toEqual([false, false, true]);
    expect(kol.children).toEqual([cap, fr, uzheSkryt]);
  });
});

// ── план версии 1 из plan.json ────────────────────────────────────────────────────────────────────────────────────────────
describe("версия 1 сотни рисуется из plan.json тем же кодом, что версии 2+", () => {
  beforeEach(() => { vi.stubGlobal("React", React); });   // vitest собирает .tsx классическим JSX — React нужен глобально (общий afterEach сбрасывает заглушки)
  const bylo = ITOG.bylo!;                              // plan + result листа «до правки»

  it("форма ответа: нужны этажи и панели, иначе null", () => {
    expect(planVersiiIz({ plan: bylo.plan, result: bylo.result })).not.toBeNull();
    for (const j of [null, {}, { plan: {}, result: {} }, { plan: { levels: [] }, result: { panels: [{}] } }, { plan: { levels: [{}] }, result: { panels: [] } }, "x", []]) {
      expect(planVersiiIz(j), JSON.stringify(j)).toBeNull();
    }
  });
  it("рисунок есть, у этажа тот же id, что в плане; 3D и итог не заданы", () => {
    const p = planVersiiIz({ plan: bylo.plan, result: bylo.result });
    const v = narisovatPervuyu(p, "");
    expect(v.urovni.length).toBeGreaterThan(0);
    expect(v.urovni[0]!.svg).toContain("Спальня");
    expect(v.urovni[0]!.url).toMatch(/^data:image\/svg\+xml/);
    expect(v.itog).toBeNull();
    expect(v.walk3d).toBeNull();
  });
  it("загрузчик: адрес ручки с plan=1 и ключом; не 200 и обрыв — null", async () => {
    const vyzov = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => ({ ok: true, plan: 1 }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({}) }).mockRejectedValueOnce(new Error("сеть"));
    const z = zagruzitPlanVersii1("str", "kluch", vyzov as unknown as typeof fetch);
    expect(await z("e001")).toEqual({ ok: true, plan: 1 });
    expect(vyzov.mock.calls[0]![0]).toBe("/api/etazhi/dorabotka?o=kluch&stranica=str&list=e001&plan=1");
    expect(vyzov.mock.calls[0]![1]).toMatchObject({ cache: "no-store", referrerPolicy: "origin" });
    expect(await z("e002")).toBeNull();
    expect(await z("e003")).toBeNull();
  });
  it("нет плана — ошибка, а не пустой рисунок; загрузка запоминается, неудача — нет", async () => {
    expect(() => narisovatPervuyu(null, "")).toThrow(/версии 1/);
    const zagruzit = vi.fn().mockResolvedValueOnce(null).mockResolvedValue({ plan: bylo.plan, result: bylo.result });
    const pervaya = sdelatPervuyuSotni(zagruzit, "");
    await expect(pervaya("e001")).rejects.toThrow();
    const a = pervaya("e001");
    expect(pervaya("e001")).toBe(a);
    expect((await a).urovni.length).toBeGreaterThan(0);
    expect(zagruzit).toHaveBeenCalledTimes(2);
  });
});

// ── «Было — ваш лист | Стало» (д) ─────────────────────────────────────────────────────────────────────────────────────────
const urov = (id: string, name: string, vb = "-45 -45 890 690"): { id: string; name: string; svg: string; url: string } =>
  ({ id, name, svg: `<svg width="890" height="690" viewBox="${vb}"></svg>`, url: "u" });

function ekran(over: Partial<OpciiFoto> = {}) {
  const box = new FEl("div"), calls: { src: string; alt: string; v: Vybor; o?: { kolca?: Dolya[] } }[] = [];
  const sdelat = ((src: string, alt: string, v: Vybor, o?: { kolca?: Dolya[] }) => { calls.push({ src, alt, v, o }); return new FEl("div"); }) as never;
  const o: OpciiFoto = {
    box: box as unknown as HTMLElement, alt: "e001", foto: "https://x/img/e001-list.jpg", naFoto: { x: 0.1, y: 0.2, w: 0.3, h: 0.4 },
    bylo: [urov("L0", "План")], stalo: [urov("L0", "План")], oblast: { x1: 1, y1: 1, x2: 3, y2: 2 }, uroven: "L0",
    izmeneniya: [{ uroven: "L0", vid: "stena", chto: "izmeneno", v_ramke: true, bylo: [[1, 1], [2, 1]], stalo: [[1, 1.5], [2, 1.5]] }],
    zametka: null, ostavit: vi.fn(), otmenit: vi.fn(), eshche: vi.fn(), sdelat, ...over,
  };
  ekranSravnenieFoto(o);
  return { box, calls, o };
}

describe("«Было — ваш лист» | «Стало — план после правки»", () => {
  it("слева ФОТО листа с рамкой на фото, справа вектор «Стало» и вектор «Прежний план»; подписи по слову владельца", () => {
    const { box, calls } = ekran();
    expect(calls.map((c) => c.alt)).toEqual(["e001: ваш лист", "e001: стало", "e001: прежний план"]);
    expect(calls[0]!.src).toBe("https://x/img/e001-list.jpg");
    expect(calls[0]!.v.ramka).toEqual({ x: 0.1, y: 0.2, w: 0.3, h: 0.4 });
    expect(calls[1]!.src).toMatch(/^data:image\/svg\+xml/);
    expect(calls[1]!.v.ramka).not.toBeNull();
    const spans = box.deep().filter((e) => e.tag === "span").map((e) => e.text);
    expect(spans).toContain("Было — ваш лист");
    expect(spans).toContain("Стало — план после правки");
  });
  it("«Весь план» — рамка на всю фото и на оба плана, даже если привязки к фото нет", () => {
    const { calls } = ekran({ oblast: "ves_plan", naFoto: null });
    for (const c of calls) expect(c.v).toEqual({ ramka: VES, ves: true });
  });
  it("рамку на фото привязать нельзя — на фото рамки нет, на планах есть", () => {
    const { calls } = ekran({ naFoto: null });
    expect(calls[0]!.v.ramka).toBeNull();
    expect(calls[1]!.v.ramka).not.toBeNull();
  });
  it("«Прежний план» показывает прежний вектор, «Стало» возвращает новый; подпись меняется", () => {
    const { box } = ekran();
    const stages = box.deep().filter((e) => e.tag === "div" && e.attrs.class === "pol stalo")[0]!.children;   // [подпись, стало, прежний]
    const [podpis, stalo, staryj] = stages as [FEl, FEl, FEl];
    expect([stalo.hidden, staryj.hidden]).toEqual([false, true]);
    box.knopki("Прежний план")[0]!.click();
    expect([stalo.hidden, staryj.hidden, podpis.text]).toEqual([true, false, "Прежний план"]);
    expect(box.knopki("Прежний план")[0]!.attrs["aria-pressed"]).toBe("true");
    box.knopki("Стало").find((b) => b.parent?.attrs["aria-label"] === "Стало или прежний план")!.click();
    expect([stalo.hidden, staryj.hidden, podpis.text]).toEqual([false, true, "Стало — план после правки"]);
  });
  it("кнопки решения работают; «Доработать ещё» при лимите — с пометкой", () => {
    const { box, o } = ekran({ zametka: "На сегодня доработок больше нет" });
    box.knopki("Оставить")[0]!.click();
    box.knopki("Отменить")[0]!.click();
    expect(o.ostavit).toHaveBeenCalledTimes(1);
    expect(o.otmenit).toHaveBeenCalledTimes(1);
    expect(box.knopki("Доработать ещё")[0]!.attrs.disabled).toBeDefined();
    expect(box.deep().some((e) => e.text === "На сегодня доработок больше нет")).toBe(true);
  });
  it("ничего не изменено: нет «Оставить», «Отменить» и «Стало | Прежний план»; есть «Доработать ещё» и «Закрыть» (закрыть = отменить задание)", () => {
    const { box, o } = ekran({ izmeneniya: [] });
    for (const t of ["Оставить", "Отменить", "Прежний план"]) expect(box.knopki(t)).toHaveLength(0);
    expect(box.knopki("Стало").filter((b) => b.parent?.attrs["aria-label"] === "Стало или прежний план")).toHaveLength(0);
    expect(box.knopki("Доработать ещё")).toHaveLength(1);
    box.knopki("Закрыть")[0]!.click();
    expect(o.otmenit).toHaveBeenCalledTimes(1);
    expect(box.deep().some((e) => e.text.startsWith("Ничего не изменено"))).toBe(true);
  });
  it("изменено вне рамки — кнопка с числом из списка сервера; пустой список — кнопки нет", () => {
    expect(ekran().box.deep().some((e) => e.text.startsWith("Изменено вне рамки"))).toBe(false);
    const izm = [{ uroven: "L0", vid: "stena", chto: "izmeneno", v_ramke: false, bylo: [[1, 1], [2, 1]], stalo: [[1, 2], [2, 2]] }] as never;
    const { box, calls } = ekran({ izmeneniya: izm });
    expect(box.deep().some((e) => e.text === "Изменено вне рамки: 1 · показать")).toBe(true);
    expect(calls[1]!.o?.kolca).toHaveLength(1);
  });
});
