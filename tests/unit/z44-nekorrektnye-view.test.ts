import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { NekorrektnaRecord } from "@/contracts/trial-nekorrektna";
import {
  bezNejroseti, londonStamp, parsePlan, planSvgs, ramkaText, ramkiOf, ramkiVersii, sostoyanieRu, versiiCards, zhurnalKratko,
} from "@/lib/trial/nekorrektnye-view";

// Служебная страница «Некорректные планировки» (Z44 К14): чистые функции показа — рамки по версиям, три карточки, SVG плана, журнал правки.

const F = (n: string) => readFileSync(new URL(`../fixtures/z44-nekorrektnye/${n}`, import.meta.url), "utf8");
const PLAN = F("plan-do.json");
const box = (n: number, x1 = 5, y1 = 8, x2 = 7.7, y2 = 11.5, uroven: string | null = "L0") => ({ n, uroven, oblast_m: { x1, y1, x2, y2 } });

const rec = (over: Partial<NekorrektnaRecord> = {}, vers: (0 | 1 | 2)[] = [0, 1, 2]): NekorrektnaRecord => ({
  id: "11111111-1111-4111-8111-111111111111", job_id: "J".repeat(22), created_at: "2026-12-17T13:55:00.000Z", status: "novaya", note: null, razobrana_at: null, vybrano_nomer: 2,
  snimok: {
    versii: vers.map((nomer) => ({ nomer, podpis: (["iskhodnaya", "pervaya", "vtoraya"] as const)[nomer], version: nomer + 1, plan_path: `nekorrektna/versiya-${nomer}.json` })),
    dorabotki: [
      { nomer: 1, oblasti: [box(1), box(2, 1, 1, 2, 2)], sostoyanie: "gotovo", result_version: 2, zhurnal_dir: "nekorrektna/dorabotka-1" },
      { nomer: 2, oblasti: [{ n: 1, uroven: null, oblast_m: "ves_plan" }], sostoyanie: "gotovo", result_version: 3, zhurnal_dir: null },
    ],
    foto: { path: "x".repeat(22) + ".jpg" }, vybrano_nomer: 2,
  },
  ...over,
});

describe("londonStamp", () => {
  it("зима: Лондон = UTC, день недели и пометка", () => {
    expect(londonStamp("2026-12-17T13:55:00.000Z")).toMatch(/чт.*17 декабря 2026.*13:55 \(Лондон\)/);
  });
  it("лето: UTC+1", () => {
    expect(londonStamp("2026-07-01T12:00:00Z")).toMatch(/13:00 \(Лондон\)/);
  });
  it("мусор и пусто — тире", () => {
    expect(londonStamp(null)).toBe("—");
    expect(londonStamp("не дата")).toBe("—");
  });
});

describe("рамки", () => {
  it("ramkiOf: годные берёт (в т.ч. ключ oblast журнала), мусор и перевёрнутые отбрасывает", () => {
    const got = ramkiOf([box(1), { oblast: { x1: 1, y1: 1, x2: 2, y2: 2 }, uroven: "L1" }, { oblast_m: { x1: 3, y1: 3, x2: 1, y2: 1 } }, "x", null, { oblast_m: "ves_plan", n: 5 }]);
    expect(got.map((r) => r.n)).toEqual([1, 2, 5]);
    expect(got[1]!.uroven).toBe("L1");
    expect(ramkiOf("не список")).toEqual([]);
  });
  it("ramkiVersii: исходная — без рамок; 1-я и 2-я — рамки своей правки", () => {
    const r = rec();
    expect(ramkiVersii(r, 0)).toEqual([]);
    expect(ramkiVersii(r, 1)).toHaveLength(2);
    expect(ramkiVersii(r, 2)[0]!.oblast_m).toBe("ves_plan");
  });
  it("ramkaText: размеры по-русски и весь план", () => {
    expect(ramkaText({ n: 1, uroven: null, oblast_m: "ves_plan" })).toBe("№1 · весь план");
    expect(ramkaText(box(2, 1, 1, 3.3, 2.8))).toBe("№2 · 2,3×1,8 м · от (1; 1) · этаж L0");
  });
});

describe("versiiCards", () => {
  it("всегда три карточки, «держал» — по vybrano_nomer", () => {
    const c = versiiCards(rec());
    expect(c.map((x) => x.podpis)).toEqual(["Исходная", "1-я исправленная", "2-я исправленная"]);
    expect(c.map((x) => x.derzhal)).toEqual([false, false, true]);
  });
  it("нет версии — заглушка (plan_path null, не «держал»)", () => {
    const c = versiiCards(rec({ vybrano_nomer: 2 }, [0, 1]));
    expect(c[2]).toMatchObject({ plan_path: null, derzhal: false, ramki: [] });
    expect(c[0]!.plan_path).toBe("nekorrektna/versiya-0.json");
  });
  it("версия без байтов (plan_path null) — тоже заглушка; из журнала — помечена", () => {
    const r = rec();
    r.snimok.versii[1] = { ...r.snimok.versii[1]!, plan_path: null };
    r.snimok.versii[2] = { ...r.snimok.versii[2]!, istochnik: "zhurnal" };
    const c = versiiCards(r);
    expect(c[1]!.plan_path).toBeNull();
    expect(c[2]!.izZhurnala).toBe(true);
    expect(c[0]!.izZhurnala).toBe(false);
  });
  it("vybrano_nomer null — никто не «держал»", () => {
    const r = rec({ vybrano_nomer: null });
    r.snimok.vybrano_nomer = null;
    expect(versiiCards(r).some((x) => x.derzhal)).toBe(false);
  });
});

describe("planSvgs — настоящий план из журнала К3", () => {
  it("рисует этаж: комнаты, стены, мебель, подписи", () => {
    const got = planSvgs(PLAN, [], "Исходная")!;
    expect(got).toHaveLength(1);
    const svg = got[0]!.svg;
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).toContain('aria-label="Исходная"');
    expect(svg).toContain("Прихожая");
    expect((svg.match(/<polygon/g) ?? []).length).toBeGreaterThanOrEqual(7);
    expect(svg).not.toMatch(/NaN|undefined|Infinity/);
  });
  it("рамки добавляются поверх, с номером; рамка другого этажа не попадает", () => {
    const base = planSvgs(PLAN, [], "x")![0]!.svg;
    const withR = planSvgs(PLAN, ramkiOf([box(1), box(2, 1, 1, 2, 2, "L9")]), "x")![0]!.svg;
    expect(withR.length).toBeGreaterThan(base.length);
    expect(withR).toContain("data-ramka=\"1\"");
    expect(withR).not.toContain("data-ramka=\"2\"");
  });
  it("рамка без этажа — на первом; весь план — рамка по габаритам", () => {
    const svg = planSvgs(PLAN, ramkiOf([{ n: 1, uroven: null, oblast_m: "ves_plan" }, box(2, 5, 8, 7, 11, null as unknown as string)]), "x")![0]!.svg;
    expect(svg).toContain("data-ramka=\"1\"");
    expect(svg).toContain("data-ramka=\"2\"");
  });
  it("не план — null (мусор, пакет страницы, пусто)", () => {
    expect(planSvgs(null, [], "x")).toBeNull();
    expect(planSvgs("{не json", [], "x")).toBeNull();
    expect(planSvgs("{}", [], "x")).toBeNull();
    expect(planSvgs(JSON.stringify({ levels: [] }), [], "x")).toBeNull();
    expect(parsePlan(JSON.stringify({ levels: "нет" }))).toBeNull();
  });
  it("текст из плана экранируется (имя комнаты не ломает разметку)", () => {
    const p = JSON.parse(PLAN) as { levels: { rooms: { name: string }[] }[] };
    p.levels[0]!.rooms[0]!.name = '<img src=x onerror="a()">';
    const svg = planSvgs(JSON.stringify(p), [], 'q"><b>')![0]!.svg;
    expect(svg).not.toContain("<img");
    expect(svg).not.toContain("<b>");
    expect(svg).toContain("&lt;img");
  });
});

describe("журнал правки", () => {
  it("реальная форма К3: отчёт — список, в meta итога может не быть", () => {
    const z = zhurnalKratko({ zadanie: { id: "x" }, prompt_sha256: "a" }, JSON.parse(F("07-otchet-sliyaniya.json")));
    expect(z.itog).toBeNull();
    expect(z.izmeneno).toBe(1);
    expect(z.stroki[0]).toBe("proem — izmeneno");
  });
  it("итог и причина из meta; «нейросеть» → «система»", () => {
    const z = zhurnalKratko({ itog: "prinyato" }, []);
    expect(z.itog).toBe("принято: правка слита в план");
    const o = zhurnalKratko({ itog: "sboj", prichina: "Нейросеть не ответила; нейро-сеть упала" }, null);
    expect(o.prichina).toBe("система не ответила; система упала");
    expect(o.itog).not.toMatch(/нейро/i);
  });
  it("отчёт-словарь К11: числа и списки", () => {
    const z = zhurnalKratko({}, { izmeneno: 3, otbrosheno: ["a", "b"], ok: true });
    expect(z.izmeneno).toBe(3);
    expect(z.stroki).toContain("otbrosheno: 2");
  });
  it("мусор не ломает", () => {
    expect(zhurnalKratko(null, "строка")).toEqual({ itog: null, prichina: null, izmeneno: null, stroki: [] });
  });
  it("слова: состояния и «нейросети» нет", () => {
    expect(sostoyanieRu("gotovo")).toBe("готово");
    expect(sostoyanieRu("что-то новое")).toBe("что-то новое");
    expect(bezNejroseti("в ответе нейросети")).toBe("в ответе система");
  });
});
