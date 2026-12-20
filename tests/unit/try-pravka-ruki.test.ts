import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Правка планировки руками в мастере /try «как на этажах» (T-20261216-plan-pravka-ruki; владелец TG 5945, 6036–6043, 6097):
// полоса «Удалить | + Окно | + Дверь | + Проём | + Стена | ↶ ↷ | Отмена | Сохранить (n)» под планом, метка «Стена · 1,5 м», история «Назад / Вперёд».
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => {
  const i = html.indexOf(from), j = html.indexOf(to, i + 1);
  return i >= 0 && j > i ? html.slice(i, j) : "";
};

describe("история «Назад / Вперёд» (настоящие функции страницы на заглушках)", () => {
  const src = cut("const troState=", "// полоса правки «как на этажах»");
  function env() {
    const calls: string[] = [];
    const TRO: Record<string, unknown> = { ops: { "p|a": { kind: "window", w: 90, t: 100, touched: false, removed: false } }, hist: [], redo: [], busy: false,
      sel: "p|a", pick: null, wall: null, ask: false, add: "", hover: null, err: "" };
    const TRG: { ov: unknown; cuts: unknown[] } = { ov: null, cuts: [] };
    const api = new Function("TRO", "TRG", "tcfReplan", "troInit", "flatPlan",
      `${src}\nreturn {troSnap, troUndo, troRedo, troState};`)(TRO, TRG, () => calls.push("replan"), () => { calls.push("init"); TRO.ops = { "p|a": { kind: "window", w: 90, t: 100, touched: false, removed: false } }; }, () => calls.push("plan"));
    return { TRO, TRG, calls, ...api } as { TRO: any; TRG: any; calls: string[]; troSnap: () => void; troUndo: () => void; troRedo: () => void };
  }
  it("источник функций найден", () => expect(src.length).toBeGreaterThan(400));
  it("правка → «Назад» возвращает прежнее, «Вперёд» — снова правку; новая правка «Вперёд» очищает", () => {
    const e = env();
    e.troSnap(); e.TRO.ops["p|a"].t = 250; e.TRO.ops["p|a"].touched = true;                 // потянули окно
    e.troSnap(); e.TRO.ops["p|a"].removed = true;                                             // удалили
    expect(e.TRO.hist).toHaveLength(2);
    e.troUndo(); expect(e.TRO.ops["p|a"].removed).toBe(false); expect(e.TRO.ops["p|a"].t).toBe(250);
    e.troUndo(); expect(e.TRO.ops["p|a"].t).toBe(100); expect(e.TRO.ops["p|a"].touched).toBe(false);
    expect(e.TRO.hist).toHaveLength(0); expect(e.TRO.redo).toHaveLength(2);
    e.troUndo(); expect(e.TRO.redo).toHaveLength(2);                                          // некуда — ничего не меняется
    e.troRedo(); expect(e.TRO.ops["p|a"].t).toBe(250);
    e.troRedo(); expect(e.TRO.ops["p|a"].removed).toBe(true);
    e.troUndo(); e.troSnap();                                                                 // новая правка после «Назад»
    expect(e.TRO.redo).toHaveLength(0);
  });
  it("сдвиг стены: «Назад» снимает контуры, план пересчитывается и проёмы берутся заново; без сдвига — пересчёта нет", () => {
    const e = env();
    e.troSnap(); e.TRG.ov = { rooms: { r1: { contour: [[0, 0]] } }, c: {} };                  // сдвинули стену
    e.troUndo(); expect(e.TRG.ov).toBeNull(); expect(e.calls).toEqual(expect.arrayContaining(["replan", "init"]));
    e.calls.length = 0; e.troRedo(); expect(e.TRG.ov).toEqual({ rooms: { r1: { contour: [[0, 0]] } }, c: {} }); expect(e.calls).toEqual(expect.arrayContaining(["replan", "init"]));
    e.calls.length = 0; e.troSnap(); e.TRO.ops["p|a"].t = 5; e.troUndo(); expect(e.calls).not.toContain("replan");
  });
  it("во время сохранения история не работает", () => {
    const e = env(); e.troSnap(); e.TRO.busy = true; e.troUndo(); expect(e.TRO.hist).toHaveLength(1);
  });
  it("снимок — перед каждой правкой: потянули, удалили, кусок стены, смена вида, сдвиг стены", () => {
    expect(cut("const mv=ev=>{const s=TRO_sAt(", "const up=()=>")).toContain("if(!moved)troSnap();");
    expect(cut("function troDel(){", "\n")).toContain("troSnap();");
    expect(cut("function troPieceDelete(){", "// ближайшая к точке")).toContain("troSnap();");
    expect(cut("function troKind(kind){", "// Р4. ТЯГА СТЕНЫ")).toMatch(/op\.kind!==kind\)\{troSnap\(\);[\s\S]*TRO\.pick\)\{troSnap\(\);/);
    expect(cut("function troWallCommit(base){", "function troWallReset")).toContain("troSnap();");
    expect(html).toContain("else if(a==='undo')troUndo(); else if(a==='redo')troRedo();");
  });
});

describe("полоса и метки «как на этажах»", () => {
  it("полоса — под планом и только в режиме правки; над планом в режиме её нет", () => {
    expect(html).toContain("if(TRIAL()&&TRO_ON&&trKakEtazhi())box.insertAdjacentHTML('beforeend',troBarHtml(true));");
    expect(html).toContain("if(TRO.on&&trKakEtazhi()&&!snizu)return '';");
    expect(cut("function troBarHtml(snizu){", "// концы и середина проёма")).toContain("if(trKakEtazhi())return troBarKak(n);");
  });
  it("кнопки: Удалить, + Окно / Дверь / Проём, ↶ ↷, Отмена, Сохранить (n)", () => {
    const bar = cut("function troBarKak(n){", "// полоса над планом");
    expect(bar).not.toContain('data-tr-op="del"');   // «Удалить» — плашкой под выбранным элементом (владелец TG 7937)
    for (const m of ["data-tr-add=\"${k}\"", 'data-tr-op="undo"', 'data-tr-op="redo"', 'data-tr-op="cancel"', 'data-tr-op="save"', "↶", "↷"]) expect(bar, m).toContain(m);
    // ↶ включена, если есть история ИЛИ висящая «+ Стена» (Z81, замечание 3): оба случая в одном правиле troCanUndo
    expect(bar).toContain("troCanUndo()?'':' disabled'");
    expect(bar).not.toContain("TRO.hist.length?'':' disabled'");
    expect(html).toContain("const troCanUndo=()=>!!(TRO.hist.length||troNwLoose());");
    expect(bar).toContain("TRO.redo.length?'':' disabled'");
    expect(html).toMatch(/\.tr-ob\{position:sticky;bottom:0;/);
    expect(html).toMatch(/\.tr-ob \.p\{[^}]*border-radius:999px/);                              // белые пилюли, как «Без мебели»
  });
  it("«Двигать стену» (владелец TG 6862/6965, была «+ Стена»): пятая кнопка полосы; щелчок по стене в этом режиме = «Двигать стену» (troKind wall → troWallStart), проёма не создаёт", () => {
    const bar = cut("function troBarKak(n){", "// полоса над планом");
    expect(bar).toContain("+add('window')+add('door')+add('opening')+add('wall')+");
    expect(bar).toContain("k==='wall'?T('Двигать стену','Move wall')");   // без «+»: это не добавление (владелец TG 6965)
    expect(bar).not.toContain("wall:T('Стена','Wall')");
    expect(bar).toContain("troAddHint(TRO.add,EN)");
    expect(html).toContain("wall:['стену','wall']");
    expect(cut("function troAddDown(", "function troGrab(")).toContain("if(kind==='wall'){TRO.pick=wall; return troKind('wall');}");
    expect(html).toContain("if(kind==='wall')return troWallStart();");
    expect(html).toContain("Щёлкните по стене, которую двигать.");
  });
  it("метка «Стена · 1,5 м» — только у выбранного куска без сдвига; плашка у выбранного гаснет после нажатия на план (popOff), пока не спросили «Вы уверены?»", () => {
    expect(html).toContain("const idle=trKakEtazhi()&&W.piece&&!W.delta;");
    expect(html).toContain("(EN?'Wall · ':'Стена · ')+len");
    expect(html).toContain("trFmt(W.piece.len/100,1)");
    expect(html).toContain("if(TRO.drag||(on&&TRO.popOff===troPopKey()&&!TRO.ask))return;");
  });
  it("покупатель (без ключа) правку не получает: вход — только через trCanEdit → trEditable → ключ k", () => {
    expect(html).toContain("const trEditable=()=>TRIAL()&&!!trKey()&&!!trJobId()&&window.__TOUR_VER!=null;");
    expect(html).toContain("function troEnter(){ if(!trCanEdit())return;");
    expect(html).toContain("const trKey=()=>TRIAL()&&!trBuyer()?");
    expect(html).toContain("const TRO_ON=TRIAL()&&TRO.on;");
  });
});
