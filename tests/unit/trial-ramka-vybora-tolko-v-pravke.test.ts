import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-20261218-udalenie-steny, фаза 3 (владелец TG 7633/7634/7636/7693, листы z47-009 и z47-017):
// оранжевый пунктир по комнате виден в просмотре без правки и без выбора. Это был `data-approx` («форма приблизительная»),
// а не рамка выбора: рамки выбора рисует только `troOverlay` в правке после нажатия.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};

describe("рамки выбора — только в правке и после нажатия", () => {
  it("плана без правки нет ни одного пунктира `data-approx` (остаётся «≈» и плашка)", () => {
    expect(html).not.toContain("'data-approx'");
    expect(html).toContain("roomApprox(r.id)||roomConsent(r.id)?'≈ '");
  });

  it("`troOverlay` и `troPaint` вызываются только при включённой правке", () => {
    expect(cut("if(TRO_ON){const wr=document.createElement('div')", "else box.appendChild(svg);")).toContain("troPaint(svg)");
    expect(html).not.toMatch(/\n\s*troOverlay\(/);
    expect((html.match(/troOverlay\(/g) || []).length).toBe(3);   // определение, перерисовка по сигнатуре внутри него, вызов из `troPaint`
  });

  it("выход из правки сбрасывает выбор комнаты, окна/двери и стены", () => {
    const exit = cut("function troExit(", "\n");
    for (const f of ["TRO.room=null", "TRO.sel=null", "TRO.wall=null", "TRO.pick=null", "TRO.on=false"]) expect(exit).toContain(f);
  });

  it("при входе в правку выбора нет (никто не ставит его сам)", () => {
    const init = cut("function troInit(", "\n  TRO.on");
    expect(init).toContain("TRO.sel=null");
    expect(init).toContain("TRO.room=null");
  });
});
