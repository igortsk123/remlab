import type { FloorplanResult } from "@/contracts/trial";

// Результат /try для тестов чертежа партнёра (П3): двухкомнатный этаж с осями стен, дверью со стороной открывания, окном и балконом,
// плюс служебные поля конвейера, которые наружу уйти НЕ должны (флаги, время шагов, деньги, лист, мебель, вердикт этажей).

export const SLED = ["gemini", "claude", "opus", "prompt", "confidence", "trace", "timings", "costUsd", "verdict", "flags", "src_id", "sheet",
  "furniture", "zadaniya", "area_from_label", "pxPerCm", "korobki", "диван", "readAt", "sheetSha", "uluchsh", "effort"];

export function vectorFixture(): FloorplanResult {
  const r = {
    version: 1, units: "cm",
    source: { mime: "image/png", pages: 1, usedPages: 1, imageW: 1200, imageH: 900 },
    scale: { status: "verified", ppm: 1.5, inliers: 4, n: 5 },
    panels: [{
      id: "p0", title: "Квартира",
      rooms: [
        { id: "living", src_id: "p0-r0", name: "Гостиная", kind: "living", areaM2: 17.96, contour: [[20.4, 10], [420, 10], [420, 460], [20.4, 460]],
          bbox: { x: 20.4, y: 10, w: 399.6, d: 450 }, flags: ["area_from_label", "gemini_ok"] },
        { id: "bed", src_id: "p0-r1", name: "Спальня <b>&", kind: "bedroom", areaM2: 12.04, contour: [[420, 10], [720, 10], [720, 460], [420, 460]],
          bbox: { x: 420, y: 10, w: 300, d: 450 }, flags: [], area_approx: true, area_by: "нейросеть" },
        { id: "balk", src_id: "p0-r2", name: "Балкон", kind: "other", areaM2: 3, contour: [[720, 10], [820, 10], [820, 310], [720, 310]],
          bbox: { x: 720, y: 10, w: 100, d: 300 }, flags: ["outdoor", "outdoor_outline"] },
      ],
      walls: [{ z0: 0, z1: 260, polys: [{ outer: [[0, 0], [10, 0], [10, 10]], holes: [] }] }],
      openings: [
        { kind: "door", c: [420, 235], widthCm: 80, exterior: false, swing: { n: [3, 0], h: [420, 195] } },
        { kind: "window", c: [220, 460], widthCm: 150, exterior: true },
        { kind: "door", c: [720, 160], widthCm: 75, exterior: true, leaves: 2 },
        { kind: "opening", c: [2000, 2000], widthCm: 90, exterior: false },
      ],
      wallAxes: [
        { a: [20.4, 10], b: [820, 10], ext: true, t: 24.6 },
        { a: [20.4, 460], b: [720, 460], ext: true, t: 25, tp: 27, ok: true, fa: true },
        { a: [420, 10], b: [420, 460], ext: false, t: 12 },
        { a: [720, 10], b: [720, 460], ext: true },
        { a: [20.4, 10], b: [20.4, 460], ext: true, t: 25 },
      ],
      sheet: { x0: 100, y0: 80, pxPerCm: 1.5 },
      furniture: [{ type: "диван", ru: "диван", en: "sofa", c: [200, 200], w: 200, d: 90, h: 80, rot: 0, goods: true }],
    }],
    flags: ["prompt_v7", "gemini_two_pass"],
    timings: { gemini_s: 12.5, claude_s: 40 },
    costUsd: 0.42,
  };
  return r as unknown as FloorplanResult;
}
