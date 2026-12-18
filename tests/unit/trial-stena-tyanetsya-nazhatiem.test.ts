import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Владелец TG 7803/7839: нажал на стену — сразу тянется (крест уже под пальцем), без второго нажатия на ручку.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };

describe("нажатие на стену сразу тянет кусок", () => {
  const down = cut("function troDown(svg,e){", "// КУСОК СТЕНЫ");
  const now = cut("function troPieceGrabNow(e){", "\n}\n");

  it("troDown после выделения куска стены вызывает захват", () => {
    expect(down).toMatch(/if\(pick==='wall'\)\{troPieceSelect\(w,p\); troPieceGrabNow\(e\);\}/);
  });

  it("захват — тот же troWallGrab, что у ручки середины, по свежему svg", () => {
    expect(now).toContain("troWallGrab(s,e)");
    expect(now).toContain(".tr-op-wrap svg");
  });

  it("косой кусок, ошибка, занято, правки проёмов и комната без контура — только выделение", () => {
    for (const part of ["pc.slant", "TRO.err", "TRO.busy", "troTouched().length", "!d.contour"]) expect(now).toContain(part);
  });
});
