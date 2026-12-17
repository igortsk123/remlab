import { existsSync, readFileSync } from "node:fs";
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

type Env = { trial?: boolean; job?: string; vkl?: unknown; embed?: boolean; furniture?: string; st?: string; drafts?: number; key?: boolean; url?: string; mode?: string; svg?: boolean; panel?: boolean;
  wait?: string[]; canFurnish?: boolean; rebuilding?: string; en?: boolean };
function page(e: Env) {
  const calls: unknown[][] = [], body: string[] = [], added: string[] = [];
  let loads = 0;
  const win = { ...(e.embed ? { __EMBED: {} } : {}), __TOUR_EKRAN: { try_kak_etazhi: e.vkl ?? true }, ...(e.panel === false ? {} : { __pgPanel: (...a: unknown[]) => calls.push(a) }) };
  const api = new Function("window", "document", "TRIAL", "trJobId", "trEditable", "trSrcNow", "trSrcLoad", "trSrcNote", "TR_SRC", "TCF", "tcfCount", "D",
    "trAwaiting", "trCanFurnish", "trRebuilding", "TR_EN", "trRoom", "escHtml", "trFullLoad", "trSheetUrl",
    `${gates}\nreturn {trKakEtazhi, trPodtverdit, trObustroit, trEtazhiPanel};`)(
    win, { querySelector: () => (e.svg === false ? null : {}), body: { classList: { add: (c: string) => body.push(c) } } },
    () => e.trial !== false, () => e.job ?? "j".repeat(22), () => e.key !== false,
    () => e.mode ?? "sheet", () => { loads++; }, () => "Показана первая страница из 3", { url: e.url ?? "", mode: e.url ? (e.mode ?? "sheet") : null },
    { st: e.st ?? "idle" }, () => e.drafts ?? 0, { trial: { furniture: e.furniture ?? "ready" } },
    () => e.wait ?? [], () => e.canFurnish !== false, (id: string) => id === e.rebuilding, () => e.en === true,
    (id: string) => ({ titleRu: id === "r1" ? "Спальня <1>" : "Гостиная", titleEn: "Bedroom" }), (x: string) => x.replace(/</g, "&lt;").replace(/>/g, "&gt;"), () => {}, () => e.url ?? "") as {
      trKakEtazhi(): boolean; trPodtverdit(): boolean; trObustroit(box: unknown): void; trEtazhiPanel(): void };
  const box = { insertAdjacentHTML: (_: string, h: string) => added.push(h) };
  return { api, calls, body, added, box, loads: () => loads };
}

describe("выключатель try_kak_etazhi", () => {
  it("в правилах есть (значение меняет директор), с объяснением", () => {
    const r = TUR_EKRAN as Record<string, unknown>;
    expect(typeof r.try_kak_etazhi).toBe("boolean");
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

describe("лишнее под «Планировкой» убрано, «Подтвердить» и «Обустроить» — пока есть что расставить", () => {
  it("«Подтвердить» прячется, только когда мебель расставлена целиком", () => {
    expect(page({}).api.trPodtverdit()).toBe(false);
  });
  it("«Подтвердить» остаётся: часть комнат без мебели; выключатель снят; мебели нет или не получилась; идёт пересчёт; есть правки", () => {
    expect(page({ wait: ["r1"] }).api.trPodtverdit()).toBe(true);
    expect(page({ vkl: false }).api.trPodtverdit()).toBe(true);
    for (const furniture of ["awaiting_confirm", "pending", "failed"]) expect(page({ furniture }).api.trPodtverdit(), furniture).toBe(true);
    for (const st of ["run", "done", "fail"]) expect(page({ st }).api.trPodtverdit(), st).toBe(true);
    expect(page({ drafts: 1 }).api.trPodtverdit()).toBe(true);
  });
  it("при частичной обстановке кнопка «Обустроить» есть — одной комнате с именем, нескольким «всё», без строк про размеры", () => {
    const odna = page({ wait: ["r1"] });
    odna.api.trObustroit(odna.box);
    expect(odna.added).toHaveLength(1);
    expect(odna.added[0]).toContain('data-tr-furnish="r1">Обустроить: Спальня &lt;1&gt;</button>');
    expect(odna.added[0]).not.toContain("подтвержд");
    const dve = page({ wait: ["r1", "r2"] });
    dve.api.trObustroit(dve.box);
    expect(dve.added[0]).toContain('data-tr-furnish="*">Обустроить всё</button>');
    const en = page({ wait: ["r2"], en: true });
    en.api.trObustroit(en.box);
    expect(en.added[0]).toContain(">Furnish: Bedroom</button>");
  });
  it("кнопки «Обустроить» нет: ждать нечего, комната уже пересобирается, или «Обустроить» на сайте выключена", () => {
    for (const e of [{ wait: [] }, { wait: ["r1"], rebuilding: "r1" }, { wait: ["r1"], canFurnish: false }] as Env[]) {
      const p = page(e);
      p.api.trObustroit(p.box);
      expect(p.added, JSON.stringify(e)).toHaveLength(0);
    }
  });
  it("кнопки и подписи, которых нет у этажей, скрыты стилями — по тем же меткам, что ставит сама страница; «Подтвердить» не скрыта", () => {
    const rule = cut("body.tr-kak-etazhi :is(", "{display:none!important}");
    for (const sel of ["[data-tr-walk]", "[data-tcf-walk-row]", "[data-tr-add-bar]", "#trPlan2d", "#trHead .tr-scale", "#planFoot .ar-hint"]) expect(rule).toContain(sel);
    // «Отредактировать планировку» (владелец TG 5787, позже TG 5350 «всё лишнее убрать») — кнопка правки на плане СТОИТ, стилем не прячется
    expect(rule).not.toContain('[data-tr-op="open"]');
    for (const mark of ['data-tr-op="open"', 'data-tr-walk="1"', 'data-tr-walk="soft"', 'data-tcf-walk-row="1"', "data-tr-add-bar", "box.id='trPlan2d'", "scaleNoteHtml(['p','tr-scale'])", 'class="ar-hint"'])
      expect(html).toContain(mark);
    expect(rule).not.toMatch(/tcf-go|data-tcf-act|data-tr-furnish|ar-note|plan3d/);
    const p = page({});
    p.api.trEtazhiPanel();
    expect(p.body).toEqual(["tr-kak-etazhi"]);
    const vykl = page({ vkl: false });
    vykl.api.trEtazhiPanel();
    expect(vykl.body).toHaveLength(0);
  });
  it("план: под выключателем не строится ни одна заметка — ни о размерах, ни «Мебель не получилось расставить»", () => {
    const plan = cut("function flatPlan(){", "\n// ЧЕРТЁЖ АГЕНТА");
    expect(plan).toContain("if(TRIAL()&&(trPodtverdit()||TRO.on||TRG.ov||(trKakEtazhi()&&trEditable())))box.insertAdjacentHTML('beforeend',troBarHtml());");
    // подтверждать нечего — в полосе одна кнопка «Отредактировать планировку», без «Подтвердить планировку»
    expect(cut("function troBarHtml(snizu){", "// концы и середина проёма")).toContain("if(trKakEtazhi()&&!trPodtverdit()&&TCF.st==='idle'&&open)return");
    expect(plan).toContain("if(TRIAL()){const kak=trKakEtazhi(); if(kak)trObustroit(box); else{trPlanNotes(box); trPlanFurnNote(box); trPlanFurnFail(box); trPlanPometki(box); trPlanInfo(box,R);}}");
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
  it("«Исходный лист» — ЦЕЛЫЙ файл (`source/file`), не вырез по этажу; вырез — только когда файл не открыть (PDF, ошибка) (владелец TG 6822–6827)", () => {
    const src = cut("const TR_FULL=", "function trSrcLoad(){");
    expect(src).toContain("trSrcUrl(true)");
    expect(src).toContain("if(!S||TR_FULL.url||TR_FULL.busy||TR_FULL.fail)return;");
    expect(src).toContain("trPdfPage1(b)");
    expect(html).not.toContain("cdn.jsdelivr.net");
    expect(src).toContain("const TR_PDFJS='/vendor/pdfjs-4.10.38/';");
    for (const f of ["pdf.min.mjs", "pdf.worker.min.mjs", "LICENSE"]) expect(existsSync(`public/vendor/pdfjs-4.10.38/${f}`)).toBe(true);
    const run =(S: { pdf?: boolean }, full: { url: string | null; fail: boolean }, crop: { url: string | null; mode: string | null }) => {
      const o = new Function("D", "TR_SRC", "trSrcUrl", "trKey", "flatPlan", "fetch", "Image", "URL", `${src}\nreturn {f: trSheetUrl, F: TR_FULL};`)(
        { trial: { source: S } }, crop, () => "file-url", () => "k", () => {}, () => new Promise(() => {}), class {}, {}) as { f: (m: string) => string; F: { url: string | null; fail: boolean } };
      Object.assign(o.F, full); return o.f;
    };
    // картинка: целый файл есть → он; ещё грузится → пусто (заглушка), а НЕ вырез
    expect(run({}, { url: "blob:full", fail: false }, { url: "blob:crop", mode: "crop" })("crop")).toBe("blob:full");
    expect(run({}, { url: null, fail: false }, { url: "blob:crop", mode: "crop" })("crop")).toBe("");
    // целый файл не открылся через fetch — картинке всё равно отдаём файл, а не вырез
    expect(run({}, { url: null, fail: true }, { url: "blob:crop", mode: "crop" })("crop")).toBe("file-url");
    // PDF: первая страница целиком (pdf.js в браузере) → она; ещё рисуется → пусто; не нарисовалась → запасное превью
    expect(run({ pdf: true }, { url: "blob:page1", fail: false }, { url: "blob:crop", mode: "crop" })("crop")).toBe("blob:page1");
    expect(run({ pdf: true }, { url: null, fail: false }, { url: "blob:crop", mode: "crop" })("crop")).toBe("");
    expect(run({ pdf: true }, { url: null, fail: true }, { url: "blob:crop", mode: "crop" })("crop")).toBe("blob:crop");
    expect(run({ pdf: true }, { url: null, fail: true }, { url: null, mode: null })("crop")).toBe("");
    expect(html).toContain("if(m!=='none')trSrcLoad(); if(show)trFullLoad();");
    expect(html).toContain("window.__pgPanel(show?trSheetUrl():'', show, show?trSrcNote():'');");
    // PDF без вырезов — колонка всё равно есть (слева всегда исходник)
    expect(html).toContain("show=m!=='none'||(ed&&!!((D.trial||{}).source||{}).pdf)");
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
    cls.add("pg-ok");
    const img = { src: "", classList: { remove: (c: string) => { cls.delete(c); } }, getAttribute: () => img.src || null, parentNode: { parentNode: { appendChild: (p: { id: string }) => { nodes[p.id] = p; } } } };
    const two = { classList: { toggle: (c: string, on: boolean) => { if (on) cls.add(c); else cls.delete(c); } } };
    const win: { __pgPanel?: (u: string, has: boolean, note: string) => void } = {};
    const cur: { list?: string }[] = [];
    new Function("window", "$", "mount", "furInit", "furApply", "fsApply", "RU", "document", "seen", `let cur=null;\n${src.replace("mount(); }", "seen.push(cur); mount(); }")}`)(
      win, (id: string) => nodes[id] ?? null, () => { mounts++; nodes.pgTwo = two; nodes.pgImg = img; }, () => { furs++; }, () => {}, () => {}, { sheet_beside: true },
      { createElement: () => ({}) }, cur);
    win.__pgPanel!("", true, "");
    expect([mounts, img.src, cls.has("nosrc"), cur[0]!.list]).toEqual([1, "", false, ""]);
    win.__pgPanel!("blob:x", true, "одна из трёх");
    expect([mounts, img.src, (nodes.pgNote as { textContent: string }).textContent, furs]).toEqual([1, "blob:x", "одна из трёх", 2]);
    expect(cls.has("pg-ok")).toBe(false);   // новая картинка: прежняя отметка «загружена» снята — до `load` стоит заглушка
    win.__pgPanel!("", false, "");
    expect(cls.has("nosrc")).toBe(true);
  });
  it("без картинки листа `mount` не ставит пустой адрес; ⤢ не накрывает кнопки над планом; план мог отрисоваться раньше блока", () => {
    expect(pager).toContain("if(cur.list)im.src=new URL(cur.list,document.baseURI).href;");
    expect(pager).toContain(".pg-our #flatRooms>:first-child:not(svg){margin-right:40px}");
    expect(pager).toContain("if(typeof trEtazhiPanel==='function')trEtazhiPanel();");
  });
});
