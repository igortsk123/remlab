import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-20261212-24 (владелец TG 5339–5352): план /try — как на этажах: у комнаты имя и площадь, без строк «размер не подтверждён» и «не обставляется».
// Исход остаётся в данных и в окне комнаты; выключатель `plan_bez_isxodov` в `tools/scout/rules/tur-ekran.json` (false — прежние подписи).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const run = <T>(src: string, stubs: Record<string, unknown>): T =>
  new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

describe("план без строк исхода", () => {
  const src = `${cut("const vidOdin=", "\n")}\n${cut("const planBezIsh=", "\n")}\nreturn planBezIsh();`;
  const on = (trial: boolean, win: Record<string, unknown>) => run<boolean>(src, { TRIAL: () => trial, window: win });
  it("тур /try — да по умолчанию; /demo, встройка и выключатель false — нет", () => {
    expect(on(true, {})).toBe(true);
    expect(on(false, {})).toBe(false);
    expect(on(true, { __EMBED: 1 })).toBe(false);
    expect(on(true, { __TOUR_EKRAN: { plan_bez_isxodov: false } })).toBe(false);
    const rules = JSON.parse(readFileSync("tools/scout/rules/tur-ekran.json", "utf8")) as Record<string, unknown>;
    expect(rules.plan_bez_isxodov).toBe(true);
  });
  it("подписи плана: исход закрыт выключателем без кнопки и у «не обставляется»; у агента с ключом причина над «Обустроить как есть» остаётся", () => {
    const lab = cut("const aw=TRIAL()&&br&&roomOutcome(br.id)==='awaiting'", "for(let i=L.length-1;i>0;i--)");
    expect(lab).toContain("if(can)L.push({t:awaitShort()");
    expect(lab).not.toContain("can&&!planBezIsh()");
    expect(lab).toContain(":aw?(planBezIsh()?null:{t:awaitShort()");
    expect(lab).toContain("(o==='not_furnished'||o==='awaiting')&&planBezIsh()?null:{t:outcomeTxt(br.id,true)");
  });
  it("«~» на /try включён правилом (как на этажах)", () => {
    const r = JSON.parse(readFileSync("tools/scout/rules/ploshchadi-primernye.json", "utf8")) as Record<string, unknown>;
    expect(r.metka_v_itoge).toBe(true);
  });
});
