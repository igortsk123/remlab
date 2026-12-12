import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";

// «Результат /try — ровно как страница этажей» (try-kak-etazhi-01, владелец TG 5343–5352): выключатель, что прячется и когда,
// и что панель «Исходный лист | Планировка» — та же сборка, что у листалки этажей. Настоящие функции страницы на заглушках узлов.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string, src = html): string => {
  const i = src.indexOf(from), j = src.indexOf(to, i + 1);
  return i >= 0 && j > i ? src.slice(i, j) : "";
};
const pager = html.slice(html.indexOf("ЛИСТАЛКА СОТНИ BEGIN"));
const gates = cut("const trKakEtazhi=", "const TRB_KEY=");

type Env = { trial?: boolean; job?: string; vkl?: unknown; embed?: boolean; furniture?: string; st?: string; drafts?: number; key?: boolean; url?: string; mode?: string; svg?: boolean; panel?: boolean };
function page(e: Env) {
  const calls: unknown[][] = [];
  let loads = 0;
  const win = { ...(e.embed ? { __EMBED: {} } : {}), __TOUR_EKRAN: { try_kak_etazhi: e.vkl ?? true }, ...(e.panel === false ? {} : { __pgPanel: (...a: unknown[]) => calls.push(a) }) };
  const api = new Function("window", "document", "TRIAL", "trJobId", "trEditable", "trSrcNow", "trSrcLoad", "trSrcNote", "TR_SRC", "TCF", "tcfCount", "D",
    `${gates}\nreturn {trKakEtazhi, trLishnee, trEtazhiPanel};`)(
    win, { querySelector: () => (e.svg === false ? null : {}) }, () => e.trial !== false, () => e.job ?? "j".repeat(22), () => e.key !== false,
    () => e.mode ?? "sheet", () => { loads++; }, () => "Показана первая страница из 3", { url: e.url ?? "", mode: e.url ? (e.mode ?? "sheet") : null },
    { st: e.st ?? "idle" }, () => e.drafts ?? 0, { trial: { furniture: e.furniture ?? "ready" } }) as { trKakEtazhi(): boolean; trLishnee(): boolean; trEtazhiPanel(): void };
  return { api, calls, loads: () => loads };
}

describe("выключатель try_kak_etazhi", () => {
  it("в правилах, выключен (включает директор), с объяснением", () => {
    const r = TUR_EKRAN as Record<string, unknown>;
    expect(r.try_kak_etazhi).toBe(false);
    expect(String(r._try_kak_etazhi_why).length).toBeGreaterThan(30);
  });
  it("действует только на /try: не на этажах (нет номера задания), не во встройке, не в /demo", () => {
    expect(page({}).api.trKakEtazhi()).toBe(true);
    expect(page({ job: "" }).api.trKakEtazhi()).toBe(false);
    expect(page({ embed: true }).api.trKakEtazhi()).toBe(false);
    expect(page({ trial: false }).api.trKakEtazhi()).toBe(false);
    expect(page({ vkl: false }).api.trKakEtazhi()).toBe(false);
    expect(page({ vkl: "true" }).api.trKakEtazhi()).toBe(false);
  });
});

describe("«Подтвердить», «Окна и двери», «Добавить…», заметки о размерах", () => {
  it("прячутся, когда выключатель включён и мебель уже расставлена", () => {
    expect(page({}).api.trLishnee()).toBe(false);
  });
  it("остаются: выключатель снят; мебели ещё нет или она не получилась (иначе её нечем получить); идёт пересчёт; есть несохранённые правки", () => {
    expect(page({ vkl: false }).api.trLishnee()).toBe(true);
    for (const furniture of ["awaiting_confirm", "pending", "failed"]) expect(page({ furniture }).api.trLishnee(), furniture).toBe(true);
    for (const st of ["run", "done", "fail"]) expect(page({ st }).api.trLishnee(), st).toBe(true);
    expect(page({ drafts: 1 }).api.trLishnee()).toBe(true);
  });
  it("план: всё перечисленное спрошено у одного условия, отказ расстановки виден всегда", () => {
    const plan = cut("function flatPlan(){", "\n// ЧЕРТЁЖ АГЕНТА");
    expect(plan).toContain("if(TRIAL()&&(trLishnee()||TRO.on||TRG.ov))box.insertAdjacentHTML('beforeend',troBarHtml());");
    expect(plan).toContain("if(!trLishnee())box.querySelectorAll('[data-tr-add-bar]').forEach(n=>n.remove());");
    expect(plan).toContain("if(TRIAL()){if(trLishnee()){trPlanNotes(box); trPlanFurnNote(box);} trPlanFurnFail(box); if(trLishnee()){trPlanPometki(box); trPlanInfo(box,R);}}");
  });
});

describe("цвет мебели, легенда, карандаш — как на этажах", () => {
  it("под выключателем значки бежевые и без легенды; карандаша у названия нет — название правится в окне площади", () => {
    expect(html).toContain("const pal=trKakEtazhi()?TRI_DEF:trIconPal(it.goods,trIconsOn());");
    expect(html).toContain("function trFurnLegend(){ if(trIconsOn()||trKakEtazhi())return ''; ");
    expect(html).toContain("if(TRIAL()&&br&&trCanEdit()&&!trKakEtazhi()&&!TRO_ON&&trPanelRoom(br.id))");
  });
});

describe("панель «Исходный лист | Планировка»", () => {
  it("прежней пары «2D | 3D-планировка» под выключателем нет — зовётся общая панель, после нижней полосы плана", () => {
    const plan = cut("function flatPlan(){", "\n// ЧЕРТЁЖ АГЕНТА");
    expect(plan).toContain("if(TRIAL()&&!trKakEtazhi())trSrcPlan(box,svg,TRO_ON);");
    expect(plan.indexOf("trEtazhiPanel();")).toBeGreaterThan(plan.indexOf("planFoot();"));
  });
  it("лист грузится → колонка есть, картинки пока нет; загрузился → картинка и подпись; без ключа → одна колонка, без запроса", () => {
    const zhdem = page({});
    zhdem.api.trEtazhiPanel();
    expect(zhdem.calls).toEqual([["", true, "Показана первая страница из 3"]]);
    expect(zhdem.loads()).toBe(1);
    const est = page({ url: "blob:x" });
    est.api.trEtazhiPanel();
    expect(est.calls[0]![0]).toBe("blob:x");
    const bez = page({ key: false });
    bez.api.trEtazhiPanel();
    expect(bez.calls).toEqual([["", false, ""]]);
    expect(bez.loads()).toBe(0);
  });
  it("выключатель снят, блока листалки нет или плана нет — ничего не делает", () => {
    for (const e of [{ vkl: false }, { panel: false }, { svg: false }] as Env[]) {
      const p = page(e);
      p.api.trEtazhiPanel();
      expect(p.calls, JSON.stringify(e)).toHaveLength(0);
      expect(p.loads()).toBe(0);
    }
  });
  it("на /try панель собирает тот же `mount`, что у этажей, один раз; дальше меняются только картинка и колонки", () => {
    const src = cut("window.__pgPanel=function", "if(typeof trEtazhiPanel", pager);
    let mounts = 0, furs = 0;
    const nodes: Record<string, unknown> = {};
    const cls = new Set<string>();
    const img = { src: "", getAttribute: () => img.src || null, parentNode: { parentNode: { appendChild: (p: { id: string }) => { nodes[p.id] = p; } } } };
    const two = { classList: { toggle: (c: string, on: boolean) => { if (on) cls.add(c); else cls.delete(c); } } };
    const win: { __pgPanel?: (u: string, has: boolean, note: string) => void } = {};
    const cur: { list?: string }[] = [];
    new Function("window", "$", "mount", "furInit", "furApply", "RU", "document", "seen", `let cur=null;\n${src.replace("mount(); }", "seen.push(cur); mount(); }")}`)(
      win, (id: string) => nodes[id] ?? null, () => { mounts++; nodes.pgTwo = two; nodes.pgImg = img; }, () => { furs++; }, () => {}, { sheet_beside: true },
      { createElement: () => ({}) }, cur);
    win.__pgPanel!("", true, "");
    expect([mounts, img.src, cls.has("nosrc"), cur[0]!.list]).toEqual([1, "", false, ""]);
    win.__pgPanel!("blob:x", true, "одна из трёх");
    expect([mounts, img.src, (nodes.pgNote as { textContent: string }).textContent, furs]).toEqual([1, "blob:x", "одна из трёх", 2]);
    win.__pgPanel!("", false, "");
    expect(cls.has("nosrc")).toBe(true);
  });
  it("без картинки листа `mount` не ставит пустой адрес; ⤢ не накрывает кнопки над планом; план мог отрисоваться раньше блока", () => {
    expect(pager).toContain("if(cur.list)im.src=new URL(cur.list,document.baseURI).href;");
    expect(pager).toContain(".pg-our #flatRooms>:first-child:not(svg){margin-right:40px}");
    expect(pager).toContain("if(typeof trEtazhiPanel==='function')trEtazhiPanel();");
  });
});
