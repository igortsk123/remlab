import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { fromDemoVariant } from "@/lib/configurator/fromDemo";
import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";
import { frontDirection } from "@/lib/viewer3d/transform";

// Z183-n11: «кровать + тумбы» — в 3D-сцене тумбы стоят у ИЗГОЛОВЬЯ с обеих сторон, как на плане (тест от данных плана и от сцены).
// Изголовье модели — у задней стороны (−front, у кровати паспорт yaw 0: спинка на −Z, проверено по высоте меша m4 кровати Дарлайн).
// Правило общее: для любого поворота кровати и любого числа пар тумб; ни один id/товар не зашит.
const CTX = { apartmentId: "t", partnerId: "demo", currency: "RUB" as const, basePrice: 0, assetBase: "/demo/demo-data.json" };
type P = { x: number; y: number; rot: number };
const sku = (name: string, msid: string) => ({ name, price: 1000, msid });

// раскладка m4 (вариант opus-bedroom-1): изголовье у восточной стены, тумбы по бокам изголовья
const BED = { x: 239, y: 273, rot: 270, w: 160, d: 200 };
const TUMBS = [{ x: 316, y: 168, rot: 270, w: 45, d: 40 }, { x: 316, y: 378, rot: 270, w: 45, d: 40 }];

/** Поворот раскладки на k·90° вокруг центра кровати (план остаётся самосогласованным). */
function turned(k: number): { bed: typeof BED; tumbs: typeof TUMBS } {
  const a = (k * Math.PI) / 2, c = Math.round(Math.cos(a)), s = Math.round(Math.sin(a));
  const mv = <T extends P>(o: T): T => {
    const dx = o.x - BED.x, dy = o.y - BED.y;
    return { ...o, x: BED.x + dx * c - dy * s, y: BED.y + dx * s + dy * c, rot: (o.rot - k * 90 + 360) % 360 };
  };
  return { bed: mv(BED), tumbs: TUMBS.map(mv) };
}

function sceneOf(bed: typeof BED, tumbs: typeof TUMBS) {
  const items = [
    { role: "кровать", ...bed, h: 34, sku: sku("Кровать", "b_1") },
    { role: "тумба прикроватная", ...tumbs[0], h: 55, sku: sku("Тумба", "t_1") },
    { role: "тумба прикроватная 2", ...tumbs[1], h: 55, sku: sku("Тумба", "t_1") },
  ];
  const data = { room: { w: 1000, d: 1000, title: "Спальня", height_cm: 270, openings: [] }, variants: [{ id: "v", style: "сканди", items, decor: [] }] };
  const built = fromDemoVariant(data as never, "v", CTX)!;
  const sc = resolveScene(built.apartment, built.catalogue, defaultConfiguration(built.apartment, built.catalogue));
  const by = (r: string) => sc.items.find((i) => i.photoRole === r)!.placement;
  return { bed: by("кровать"), tumbs: [by("тумба прикроватная"), by("тумба прикроватная 2")] };
}

/** Тумба у изголовья: вдоль «назад» кровати — в крайней четверти длины, поперёк — снаружи борта (вплотную). */
function atHead(bed: P & { wCm: number; dCm: number }, t: P & { wCm: number; dCm: number }): { along: number; across: number } {
  const f = frontDirection(bed.rot);
  const dx = t.x - bed.x, dy = t.y - bed.y;
  return { along: -(dx * f.x + dy * f.y), across: dx * f.y - dy * f.x };
}

describe("кровать + тумбы: в 3D — у изголовья с обеих сторон", () => {
  for (const k of [0, 1, 2, 3]) {
    it(`раскладка повёрнута на ${k * 90}° — данные плана и сцена согласны`, () => {
      const { bed, tumbs } = turned(k);
      const sc = sceneOf(bed, tumbs);
      // сцена не меняет ни места, ни поворот предметов плана (центр и угол — как в данных)
      expect([sc.bed.x, sc.bed.y, sc.bed.rot]).toEqual([bed.x, bed.y, bed.rot % 360]);
      const sides: number[] = [];
      tumbs.forEach((t, i) => {
        const st = sc.tumbs[i]!;
        const p = atHead({ ...sc.bed, wCm: sc.bed.wCm, dCm: sc.bed.dCm }, { ...st, wCm: st.wCm, dCm: st.dCm } as P & { wCm: number; dCm: number });
        const q = atHead({ ...bed, wCm: BED.w, dCm: BED.d }, { ...t, wCm: t.w, dCm: t.d });
        // от сцены = от данных плана
        expect(p.along).toBeCloseTo(q.along, 3);
        expect(p.across).toBeCloseTo(q.across, 3);
        // у изголовья: центр тумбы в задней четверти длины кровати (не у ножной части и не посередине)
        expect(p.along).toBeGreaterThan((sc.bed.dCm / 2) - (sc.bed.dCm / 4));
        // сбоку от кровати, а не на её торце
        expect(Math.abs(p.across)).toBeGreaterThanOrEqual(sc.bed.wCm / 2);
        sides.push(Math.sign(p.across));
      });
      // по одной с каждой стороны
      expect(sides.sort()).toEqual([-1, 1]);
    });
  }

  it("m4 как есть: изголовье (−front) смотрит на восток, как на плане", () => {
    const f = frontDirection(BED.rot);
    expect(Math.round(f.x)).toBe(-1);   // лицо — на запад, изголовье — на восток (стена x=349)
    expect(Math.abs(f.y)).toBeLessThan(1e-9);
  });
});

describe.skipIf(!process.env.Z183N11_DATA)("m4: данные живого тура", () => {
  it("спальня opus-bedroom-1 из demo-data.json тура", () => {
    const data = JSON.parse(readFileSync(process.env.Z183N11_DATA!, "utf-8"));
    const v = data.variants.find((x: { id: string }) => x.id === "opus-bedroom-1");
    const bed = v.items.find((i: { role: string }) => i.role === "кровать");
    const tumbs = v.items.filter((i: { role: string }) => i.role.startsWith("тумба"));
    expect(tumbs).toHaveLength(2);
    for (const t of tumbs) {
      const p = atHead({ ...bed, wCm: bed.w, dCm: bed.d }, { ...t, wCm: t.w, dCm: t.d });
      expect(p.along).toBeGreaterThan(bed.d / 4);
      expect(Math.abs(p.across)).toBeGreaterThanOrEqual(bed.w / 2);
    }
  });
});
