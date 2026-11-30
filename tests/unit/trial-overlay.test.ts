import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { TRIAL_MARK_COMMENT_MAX, trialMarkIn, type TrialOwnerPanel } from "@/contracts/trial";
import { OVERLAY_NA, OVERLAY_PREFIX, OVERLAY_TEXT_MAX, openingSegment, overlayComment, overlayState } from "@/lib/trial/overlay";
import { deviationLine, scaleSentence, sizeNote } from "@/lib/trial/owner-check";

// Вид «Наложение» страницы проверки и строка «погрешность планировки» (T-20261130-nalozhenie-sluzh; владелец TG 2363 и 2505).
const SHEET = { x0: 100, y0: 50, pxPerCm: 2 };
const panel = (over: Partial<TrialOwnerPanel> = {}): TrialOwnerPanel => ({
  id: "p0", title: null, sheet: SHEET,
  rooms: [{ id: "p0-r0", srcId: "a", name: "Кухня", contour: [[0, 0], [400, 0], [400, 300], [0, 300]], areaM2: 12 }],
  walls: [{ a: [0, 0], b: [400, 0], t: 15, exterior: false }, { a: [0, 300], b: [400, 300], t: 40, exterior: true }],
  openings: [], ...over,
});
const SIZE = { w: 1000, h: 800 };

describe("наложение: показывать ли", () => {
  it("рамка и лист той же формы → ok; картинки ещё нет → wait", () => {
    expect(overlayState(panel(), SIZE, { w: 2000, h: 1600 })).toBe("ok");
    expect(overlayState(panel(), SIZE, null)).toBe("wait");
  });
  it("нет рамки, нет размера листа, нет стен/комнат, лист другой формы (PDF-превью, повёрнутый) → na", () => {
    expect(overlayState(panel({ sheet: null }), SIZE, { w: 2000, h: 1600 })).toBe("na");
    expect(overlayState(panel(), null, { w: 2000, h: 1600 })).toBe("na");
    expect(overlayState(null, SIZE, { w: 2000, h: 1600 })).toBe("na");
    expect(overlayState(panel({ walls: [] }), SIZE, { w: 2000, h: 1600 })).toBe("na");
    expect(overlayState(panel({ rooms: [] }), SIZE, { w: 2000, h: 1600 })).toBe("na");
    expect(overlayState(panel(), SIZE, { w: 800, h: 1000 })).toBe("na");
    expect(overlayState(panel({ sheet: null }), SIZE, null)).toBe("na");          // нет рамки — не ждём картинку
    expect(OVERLAY_NA).toMatch(/Наложение недоступно: масштаб примерный/);
  });
});

describe("комментарий к наложению", () => {
  it("«Наложение: …», пусто — нечего слать, длиннее предела — обрезается; контракт `learn` принимает", () => {
    expect(overlayComment("   ")).toBeNull();
    expect(overlayComment("  стена кухни сдвинута ")).toBe(`${OVERLAY_PREFIX}стена кухни сдвинута`);
    expect(overlayComment("я".repeat(5000))!.length).toBe(TRIAL_MARK_COMMENT_MAX);
    expect(OVERLAY_TEXT_MAX).toBe(TRIAL_MARK_COMMENT_MAX - OVERLAY_PREFIX.length);
    expect(trialMarkIn.safeParse({ mark: "learn", comment: overlayComment("наложение съехало")! }).success).toBe(true);   // без новой таблицы и миграции
  });
  it("проём — отрезок вдоль ближайшей стены, по ширине проёма; стен нет — null", () => {
    const p = panel();
    const g = openingSegment(p, { key: "o1", kind: "door", c: [200, 4], widthCm: 90, exterior: false })!;
    expect(g.a).toEqual([155, 4]);
    expect(g.b).toEqual([245, 4]);
    expect(g.t).toBe(15);                                                          // ближайшая — верхняя перегородка 15, а не наружная 40
    expect(openingSegment(panel({ walls: [] }), { key: "o2", kind: "window", c: [0, 0], widthCm: 100, exterior: true })).toBeNull();
  });
  it("код: вид только при рамке; отметка — learn с началом «Наложение: »; без новой таблицы", () => {
    const card = readFileSync("components/trial/OverlayCard.tsx", "utf8");
    expect(card).toContain('overlayState(panel, size, nat)');
    expect(card).toContain('st === "na"');
    expect(card).toContain('mark: "learn"');
    expect(card).toContain("overlayComment(text)");
    const page = readFileSync("components/trial/OwnerCheck.tsx", "utf8");
    expect(page).toContain("editable && panel && vb ? <OverlayCard");
  });
});

describe("погрешность планировки: строка всегда с числом", () => {
  const base = { ppm: null, inliers: 0, n: 0 };
  it("не сошлось: «на N % больше/меньше», с начерченным", () => {
    expect(sizeNote({ ...base, status: "not_verified", areaM2: 41.8, devPct: 10, drawnM2: 45.9 }))
      .toBe("Размер не сходится с вашими цифрами: общая площадь 41,8 м², начерчено 45,9 м² — на 10 % больше.");
    expect(sizeNote({ ...base, status: "not_verified", areaM2: 41.8, devPct: -17, drawnM2: 34.7 })).toMatch(/— на 17 % меньше\.$/);
    expect(sizeNote({ ...base, status: "not_verified", areaM2: 61 })).toMatch(/^Размер не сходится с вашими цифрами: общая площадь 61 м² не сошлась с начерченным\.$/);   // старое задание — как было
    expect(sizeNote({ ...base, status: "area", areaM2: 41.8, devPct: 3, drawnM2: 43, tier: "confirmed" })).toBeNull();
  });
  it("строка «Погрешность планировки»: число, знак словами, откуда опора", () => {
    expect(deviationLine({ ...base, status: "area", areaM2: 55.9, areaSrc: "text", devPct: -4, drawnM2: 53.9, tier: "confirmed" }))
      .toBe("Погрешность планировки: 4 % меньше (начерчено 53,9 м², в объявлении 55,9 м²).");
    expect(deviationLine({ ...base, status: "not_verified", areaM2: 41.8, areaSrc: "sheet", devPct: 10, drawnM2: 45.9, tier: "off" }))
      .toBe("Погрешность планировки: 10 % больше (начерчено 45,9 м², на листе 41,8 м²).");
    expect(deviationLine({ ...base, status: "area", areaM2: 40, areaSrc: "person", devPct: 0, drawnM2: 40, tier: "confirmed" })).toBe("Погрешность планировки: 0 % (начерчено 40 м², по вашим цифрам 40 м²).");
    expect(deviationLine({ ...base, status: "area", areaM2: 40 })).toBeNull();                       // старое задание — чисел нет
    expect(deviationLine({ ...base, status: "not_verified", devPct: 5, drawnM2: 40 })).toBeNull();   // нет опоры
  });
  it("«подтверждён» — только ≤ 5 %; 5–15 % — «примерный» с числом", () => {
    const ok = scaleSentence({ ...base, status: "area", areaM2: 55.9, areaSrc: "text", devPct: -4, drawnM2: 53.9, tier: "confirmed" });
    expect(ok.ok && ok.text).toMatch(/^Масштаб подтверждён по общей площади 55,9 м²/);
    const ap = scaleSentence({ ...base, status: "area", areaM2: 55.9, areaSrc: "text", devPct: 8, drawnM2: 60.4, tier: "approx" });
    expect(ap.ok).toBe(true);
    expect(ap.text).toMatch(/^Масштаб примерный по общей площади 55,9 м²/);
    expect(ap.text).toContain("погрешность планировки 8 %");
    expect(ap.text).not.toContain("подтверждён");
  });
});
