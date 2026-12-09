import { describe, expect, it } from "vitest";

import CASES from "@/tools/scout/tests/flat_orient_cases.json";
import RULES from "@/tools/scout/rules/flat-orient.json";
import { flatOrientApplies, orientFlat, orientedFlat } from "@/lib/configurator/flat-orient";
import { fromDemoVariant } from "@/lib/configurator/fromDemo";

// T-20261209-a1-noch: Ш и В плоского (зеркало, картина) — по фото, если карточка и фото спорят. Одно правило с питоном:
// порог/роли/выключатель — `tools/scout/rules/flat-orient.json`, случаи — общий `tools/scout/tests/flat_orient_cases.json`
// (его же гоняет `flat_orient.py --selftest`).
const CTX = { apartmentId: "t", partnerId: "demo", currency: "RUB" as const, basePrice: 0, assetBase: "/demo/demo-data.json" };
const SOFA = { role: "диван", x: 200, y: 305, rot: 180, w: 200, d: 90, h: 80, sku: { name: "Диван", price: 50000, msid: "s_1" } };
const room = { w: 400, d: 350, title: "Комната", height_cm: 270, openings: [] };
const mirror = (w: number, h: number, aspect?: number, elev = 130) => ({ role: "зеркало", strategy: "procedural_plane", x: 200, y: 4, rot: 0, w, d: 3, h, elev,
  sku: { name: "Зеркало", price: 9000, img: "img/m.jpg", ...(aspect ? { img_aspect: aspect } : {}) } });
const slotOf = (items: object[], decor: object[] = []) => {
  const built = fromDemoVariant({ room, variants: [{ id: "v", style: "сканди", items: [SOFA, ...items], decor }] }, "v", CTX)!;
  return built.apartment.slots.find((s) => s.photoRole === "зеркало" || s.photoRole === "картина")!;
};

describe("ориентация плоских — те же случаи, что у питона", () => {
  for (const c of CASES.cases) {
    it(c.name, () => {
      const r = orientedFlat(c.role, c.w, c.h, c.aspect);
      expect([r.w, r.h, r.swapped]).toEqual(c.expect);
    });
  }
  it("правило включено, роли — зеркало и картина", () => {
    expect(RULES.enabled).toBe(true);
    expect(flatOrientApplies("зеркало")).toBe(true);
    expect(flatOrientApplies("Картина 2")).toBe(true);
    expect(flatOrientApplies("диван")).toBe(false);
  });
  it("выключатель и порог берутся из правил, не из кода", () => {
    expect(orientFlat(101, 51, 0.5, { ...RULES, enabled: false }).swapped).toBe(false);
    expect(orientFlat(101, 51, 0.5, { ...RULES, porog: 3 }).swapped).toBe(false);
  });
});

describe("сцена: плоский предмет получает Ш×В по фото", () => {
  it("Verda: карточка 101×51, фото вертикальное → 51×101, середина на месте", () => {
    const p = slotOf([mirror(101, 51, 0.43, 130)]).placement!;
    expect(p).toMatchObject({ wCm: 51, hCm: 101 });
    expect(p.elevCm).toBeCloseTo(130 + (51 - 101) / 2);   // центр был на 130+25,5 → остаётся
  });
  it("контроль Онежец 80×170: фото совпало с карточкой → как в карточке", () => {
    expect(slotOf([mirror(80, 170, 0.47)]).placement).toMatchObject({ wCm: 80, hCm: 170, elevCm: 130 });
  });
  it("контроль без пропорции фото → как в карточке", () => {
    expect(slotOf([mirror(101, 51)]).placement).toMatchObject({ wCm: 101, hCm: 51, elevCm: 130 });
  });
  it("низ предмета не уходит под пол", () => {
    expect(slotOf([mirror(151, 51, 0.5, 10)]).placement!.elevCm).toBe(0);
  });
  it("картина из декора: Ш и В по фото, подпись «Ш×В см» — по ним же", () => {
    const art = { role: "картина", strategy: "procedural_plane", sku: { name: "Картина", price: 3000, w: 50, h: 70, img: "img/a.jpg", img_aspect: 1.4 } };
    const s = slotOf([], [art]);
    expect(s.placement).toMatchObject({ wCm: 70, hCm: 50 });
  });
  it("картина 60×80, фото 0,75 — совпало, не трогаем", () => {
    const art = { role: "картина", strategy: "procedural_plane", sku: { name: "Картина", price: 3000, w: 60, h: 80, img: "img/a.jpg", img_aspect: 0.75 } };
    expect(slotOf([], [art]).placement).toMatchObject({ wCm: 60, hCm: 80 });
  });
});
