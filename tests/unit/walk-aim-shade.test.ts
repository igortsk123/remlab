import { describe, expect, it } from "vitest";

import { chooseAim, isShadeOverlay } from "@/lib/viewer3d/walk-aim";

// T-20261209-04 п.4: тень стыка (`rooms.ts:shade`) лежит вровень с полом и раньше первой попадала под луч — тап по полу тура этажей молчал
describe("тень стыка при выборе цели в прогулке", () => {
  it("накладки теней узнаются по имени; пол, стены и комнаты — нет", () => {
    for (const n of ["joint-floor:living", "joint-ceiling:hall-1", "joint", "joint:x"]) expect(isShadeOverlay(n)).toBe(true);
    for (const n of ["floor:living", "wall:living:south", "joints:living:north", "jointed", "", "ceiling:living"]) expect(isShadeOverlay(n)).toBe(false);
  });

  it("без накладки луч у пола — шаг; одна «преграда» без пола (накладка, принятая за стену) давала «ничего» — так и осталось для настоящей стены", () => {
    expect(chooseAim({ floor: 1.9 })).toBe("floor");
    expect(chooseAim({ block: 1.9 })).toBe("none");                                // только «стена» на луче — цели нет
    expect(chooseAim({ floor: 1.9, block: 1.9 - 0.001 })).toBe("floor");           // вровень в допуске — пол
    expect(chooseAim({ floor: 1.9, block: 1.5 })).toBe("none");                    // настоящая стена ближе пола — по-прежнему «ничего»
  });
});
