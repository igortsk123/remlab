import { describe, expect, it } from "vitest";

import { editsSig, fonSaveOn } from "@/lib/trial/fon-save";
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";

// Пересчёт по «Сохранить» (Z30 Ф8): выключатель и подпись правок (без БД; сценарии на Postgres — `_trial-fon-save-db.ts`).

const room = (srcId: string, wCm: number) => ({ panel: "p0", srcId, name: srcId, kind: "bedroom", wCm, dCm: 300, built: false, dimsOk: false, contour: null });

describe("fonSaveOn", () => {
  it("в файле включён (17.12); работает только при значении true И читателе etazhi", () => {
    expect(FON_TRY.pereschet_po_sohranit).toBe(true);   // включён 17.12 (владелец TG 6356 №50); откат — false в файле
    expect(fonSaveOn("etazhi", { pereschet_po_sohranit: false })).toBe(false);
    expect(fonSaveOn("etazhi", {})).toBe(false);
    expect(fonSaveOn("legacy", { pereschet_po_sohranit: true })).toBe(false);
    expect(fonSaveOn("etazhi", { pereschet_po_sohranit: "true" })).toBe(false);
    expect(fonSaveOn("etazhi", { pereschet_po_sohranit: true })).toBe(true);
  });
});

describe("editsSig", () => {
  const e = (rooms: ReturnType<typeof room>[]) => ({ rooms: rooms as never, openings: [] });
  it("не зависит от порядка комнат, 32 hex", () => {
    const a = editsSig(e([room("r1", 400), room("r2", 450)]));
    expect(a).toMatch(/^[0-9a-f]{32}$/);
    expect(editsSig(e([room("r2", 450), room("r1", 400)]))).toBe(a);
  });
  it("меняется от размера, комнаты и пустого набора", () => {
    const a = editsSig(e([room("r1", 400)]));
    expect(editsSig(e([room("r1", 401)]))).not.toBe(a);
    expect(editsSig(e([room("r2", 400)]))).not.toBe(a);
    expect(editsSig(e([]))).not.toBe(a);
  });
});
