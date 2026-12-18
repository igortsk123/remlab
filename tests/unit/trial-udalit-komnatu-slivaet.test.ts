import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-20261218-udalenie-steny, фаза 2 (владелец TG 7631): «Удалить комнату» у внутренней комнаты отдаёт её площадь соседу
// с самой длинной общей стеной (как «Слить с соседней»); балкон/лоджия и комната без соседа удаляются целиком (Z69).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};

describe("2: удалить внутреннюю комнату — слияние с соседом по самой длинной общей стене", () => {
  it("`troRoomDel`: сперва ищет слияние, балкон и комната без соседа идут прежним путём одной правкой", () => {
    const del = cut("function troRoomDel(", "\n}");
    expect(del).toContain("const dm=troDelMrg(rm); if(dm){TRO.mrg=null; return troMergeDo(dm.M);}");
    expect(del.indexOf("troDelMrg(rm)")).toBeLessThan(del.indexOf("TRO.gone[rm.id]={panel:pn.id}"));
    expect(del).toContain("troSnap();");
  });

  it("сосед выбирается по сумме длин общих стен, выживает именно он, балкон слияния не имеет", () => {
    const f = cut("function troDelMrg(", "\nfunction troMergeDo");
    expect(f).toContain("rm.outdoor||trOutdoor(rm.id)");
    expect(f).toContain("troMergePlan(rm.id,n.id,n.id)");
    expect(f).toContain("M.gone!==rm.id");
    expect(f).toContain("M.geom.walls.reduce((t,w)=>t+(w.hi-w.lo),0)");
    expect(f).toContain("len>best.len");
    expect(cut("function troMergePlan(", "\n}")).toContain("into?(into===a.id?a:b)");
  });

  it("слияние и удаление — одна общая правка: один снимок для Ctrl+Z, проёмы общей стены уходят, комната уходит `into`", () => {
    const d = cut("function troMergeDo(", "\n}");
    expect((d.match(/troSnap\(\)/g) || []).length).toBe(1);
    expect(d).toContain("op.removed=true");
    expect(d).toContain("TRO.gone[M.gone]={panel:M.pn.id, into:M.keep");
    expect(cut("function troMerge(", "\n}")).toContain("troMergeDo(m.M)");
  });

  it("вопрос и подпись говорят, куда уйдёт площадь; на плане — слияние (стена уйдёт), не красная комната", () => {
    expect(cut("function troRoomInfo(", "\n}")).toContain("её площадь перейдёт к");
    expect(html).toContain("Площадь перейдёт к «");
    expect(html).toContain("else if(dmg){troMergeOverlay(svg,mk,px,{rm:rmo,pick:{id:dmg.M.keep},M:dmg.M});}");
  });

  it("поведение: две комнаты — удалённая отдаёт площадь соседу, общая стена и дверь на ней уходят, откат одним шагом", () => {
    const rect = (x0: number, y0: number, x1: number, y1: number) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    const TRO: any = { hist: [] as string[], gone: {}, ops: { d1: { panel: "p", removed: false, c: [300, 100] } }, mseq: 0 };
    const M = { keep: "b", gone: "a", pn: { id: "p" }, geom: { contour: rect(0, 0, 700, 300) }, ops: [TRO.ops.d1] };
    const src = cut("function troMergeDo(", "\n}") + "\n}\nreturn troMergeDo;";
    const calls: string[] = [];
    const run = new Function("TRO", "troSnap", "tcfReplan", "flatPlan", src)(
      TRO, () => TRO.hist.push(JSON.stringify({ gone: TRO.gone, removed: TRO.ops.d1.removed })), () => calls.push("replan"), () => calls.push("plan"),
    ) as (m: unknown) => void;
    run(M);
    expect(TRO.gone.a).toMatchObject({ panel: "p", into: "b", n: 1 });
    expect(TRO.ops.d1.removed).toBe(true);
    expect(TRO.hist).toHaveLength(1);
    const before = JSON.parse(TRO.hist[0]);
    expect(before.gone).toEqual({});
    expect(before.removed).toBe(false);
    expect(calls).toEqual(["replan", "plan"]);
  });
});
