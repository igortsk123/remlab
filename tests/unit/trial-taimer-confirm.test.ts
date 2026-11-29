import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { confirmStepText, ETAZHI_TITLES } from "@/lib/trial/steps";
import { injectTour } from "@/lib/trial/tour-page";

// ШАГИ ПОСЛЕ «ПОДТВЕРДИТЬ ПЛАНИРОВКУ» НА СТРАНИЦЕ ТУРА (T-try-taimer-2 ч.2; владелец TG 2361/2362, директор router 29.11, советы 101 и 104).
// Путь Этажей: «3D-план строится → Расставляем мебель: N из M комнат → Готово» с минутами от «Подтвердить». Тексты «3D-план строится» и «Готово» — один источник `steps.ts`
// (страница получает их подстановкой `injectTour` → `window.__TOUR_STEPS`); ход мебели — ТОЛЬКО на странице (`trFurnTxt`), в `steps.ts` его нет (совет 104).
// Мебель не встала нигде — строка «Мебель не получилось расставить: … — комнаты показаны без мебели» по `furniture_outcome` комнат (по фикстуре: форму поля сервера ждём).
// Тест гоняет настоящий код `index.html` (функции вырезаны) на заглушках. КОНТРОЛЬ «минус»: `TAIMER2B_PAGE=<index.html из 6f7dcf846>` — тесты страницы красные.
const html = readFileSync(process.env.TAIMER2B_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const MISSING: string[] = [];
const at = (from: string, to: string) => { const i = html.indexOf(from); if (i < 0) { MISSING.push(from); return ""; } return html.slice(i, html.indexOf(to, i)); };
const nofurn = at("// NOFURN START", "// NOFURN END");   // TRIAL, TR_EN, роли исходов, тексты, trNoInterior, trPlanFurnNote
const pure = html.slice(html.indexOf("// TCF PURE START"), html.indexOf("// TCF PURE END"));
const stepsSrc = at("function trEtazhiPath(){", "// полоса над планом: кнопка");
const barSrc = at("function tcfBarHtml(ob){", "\n}\n") + "\n}";

const texts = { ru: confirmStepText("ru"), en: confirmStepText("en") };

describe("steps.ts и подстановка текстов", () => {
  it("тексты шагов страницы = ETAZHI_TITLES; хода мебели в steps.ts нет", () => {
    expect(texts.ru).toEqual({ build: ETAZHI_TITLES.build.ru, ready: ETAZHI_TITLES.ready.ru });
    expect(texts.en).toEqual({ build: "Building the 3D plan", ready: "Ready" });
    expect("furnish" in ETAZHI_TITLES).toBe(false);
  });
  it("injectTour кладёт window.__TOUR_STEPS из steps.ts", () => {
    const out = injectTour("<html><head></head><body></body></html>", "a".repeat(22), 1);
    const m = /window\.__TOUR_STEPS=(\{.*\});/.exec(out);
    expect(m).not.toBeNull();
    expect(JSON.parse(m![1]!)).toEqual(texts);
  });
});

type Model = { st: string; queued?: boolean; done?: number; total?: number; rooms?: Record<string, { st: string }> };
type Room = { id: string; furniture_outcome?: string; furniture_state?: string };
function world(o: { flags?: string[]; en?: boolean; steps?: boolean; st: "idle" | "run" | "done" | "fail"; m?: Record<string, unknown>; mk?: Record<string, unknown> | null;
  confirmed?: boolean; rooms?: Room[]; items?: boolean }) {
  const store = new Map<string, string>();
  const D = { trial: { flags: o.flags ?? ["neural_plan_v1"] }, variants: [{ id: "v1", room_id: "living", items: o.items ? [{}] : [] }],
    apartment_rooms: o.rooms ?? [{ id: "living", furniture_state: "pending", furniture_outcome: "pending" }] };
  const stubs = {
    D, LANG: o.en ? "en" : "ru", roomIdOf: (v: { room_id?: string }) => String((v && v.room_id) || "living"), trRebuilding: () => false,
    window: o.steps === false ? {} : { __TOUR_STEPS: texts },
    sessionStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
    TCF: { st: o.st, m: o.m ?? null, mk: o.mk ?? null, ed: { confirmedAt: o.confirmed ? "2026-11-29T18:00:00Z" : null, drafts: 0 } },
    escHtml: (s: string) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"),
    trEditable: () => true, tcfCount: () => 0, trWalkHtml: () => "", tcfLeftOf: () => null,
  };
  const names = Object.keys(stubs);
  const code = `${nofurn}\n${pure}\nconst tcfT=(ru,en)=>TR_EN()?en:ru;\n${stepsSrc}\n${barSrc}\nreturn {tcfBarHtml,trMarks,trStepsOn,trFurnTxt,trPlanFurnNote,trPlanFurnFail,tcfModel};`;
  const api = new Function(...names, code)(...names.map((n) => (stubs as Record<string, unknown>)[n])) as {
    tcfBarHtml: (ob: string) => string; trMarks: (j: unknown, m: Model) => void; trStepsOn: () => boolean; trFurnTxt: (d: number, t: number, en: boolean) => string;
    tcfModel: (j: unknown, v: number, was: boolean) => Model;
    trPlanFurnNote: (box: Box) => void; trPlanFurnFail: (box: Box) => void;
  };
  return { api, stubs, store };
}
type Box = { html: string; insertAdjacentHTML: (p: string, h: string) => void };
const mkBox = (): Box => ({ html: "", insertAdjacentHTML(_p: string, x: string) { this.html += x; } });
const lines = (h: string) => [...h.matchAll(/<li class="tcf-s tcf-s-(\w+)" data-tcf-step="(\w+)"[^>]*>.*?<span class="tcf-stt">([^<]*)<\/span>(?:<span class="tcf-stm">([^<]*)<\/span>)?<\/li>/g)]
  .map((m) => `${m[2]}:${m[1]}:${m[3]}${m[4] ? " " + m[4] : ""}`);
const GO = "<button>Подтвердить планировку</button>";

describe("страница: «Расставляем мебель: N из M комнат»", () => {
  it("функции есть в странице", () => expect(MISSING).toEqual([]));
  it("текст RU / EN, число в пределах 0…M, «комната / комнат», «room / rooms»", () => {
    const { api } = world({ st: "idle" });
    expect(api.trFurnTxt(3, 7, false)).toBe("Расставляем мебель: 3 из 7 комнат");
    expect(api.trFurnTxt(3, 7, true)).toBe("Placing furniture: 3 of 7 rooms");
    expect(api.trFurnTxt(1, 1, false)).toBe("Расставляем мебель: 1 из 1 комнаты");
    expect(api.trFurnTxt(1, 1, true)).toBe("Placing furniture: 1 of 1 room");
    expect(api.trFurnTxt(9, 7, false)).toBe("Расставляем мебель: 7 из 7 комнат");
    expect(api.trFurnTxt(-2, 7.9, true)).toBe("Placing furniture: 0 of 7 rooms");
  });
  it("запасная полоса (нет подстановки текстов шагов), путь Этажей: тот же текст «Расставляем мебель: N из M комнат»", () => {
    const m = { st: "run", queued: false, done: 1, total: 2, rooms: {}, eta: null, el: 0 };
    expect(world({ st: "run", m, steps: false }).api.tcfBarHtml("")).toContain("Расставляем мебель: 1 из 2 комнат");
    expect(world({ st: "run", m, steps: false, en: true }).api.tcfBarHtml("")).toContain("Placing furniture: 1 of 2 rooms");
  });
  it("старый путь (флага нет): «Пересчитываем: N из M комнат» как было, шагов нет", () => {
    const m = { st: "run", queued: false, done: 1, total: 2, rooms: {}, eta: null, el: 0 };
    const h = world({ st: "run", m, flags: [] }).api.tcfBarHtml("");
    expect(h).toContain("Пересчитываем: 1 из 2 комнат");
    expect(h).not.toContain("Расставляем мебель");
    expect(h).not.toContain("data-tcf-step");
    expect(world({ st: "run", m, flags: [], en: true }).api.tcfBarHtml("")).toContain("Recalculating: 1 of 2 rooms");
  });
});

describe("страница: список шагов после «Подтвердить» (путь Этажей)", () => {
  it("до «Подтвердить»: шагов нет — кнопка как была, строка «Мебель расставим после подтверждения планировки» на месте, строки «не получилось» нет", () => {
    const w = world({ st: "idle" });
    const h = w.api.tcfBarHtml("");
    expect(h).toContain("Подтвердить планировку");
    expect(h).not.toContain("data-tcf-step");
    const box = mkBox(); w.api.trPlanFurnNote(box); w.api.trPlanFurnFail(box);
    expect(box.html).toContain("Мебель расставим после подтверждения планировки");
    expect(box.html).toContain('data-tr-nofurn="1"');
    expect(box.html).not.toContain("data-tr-furnfail");
  });
  it("мебель 3 из 7: «3D-план строится 0:42», «Расставляем мебель: 3 из 7 комнат» крутится, «Готово» серое (RU)", () => {
    const w = world({ st: "run", m: { st: "run", queued: false, done: 3, total: 7, rooms: {} }, mk: { rid: "r", started: 1, build: 42 } });
    const h = w.api.tcfBarHtml(GO);
    expect(lines(h)).toEqual(["build:done:3D-план строится 0:42", "furnish:run:Расставляем мебель: 3 из 7 комнат", "ready:next:Готово"]);
    expect(h).toContain('data-tcf="run"');
    expect(h).not.toContain("Пересчитываем");
    expect(h).not.toContain("tcf-bar-p");
  });
  it("EN: «Building the 3D plan 0:42», «Placing furniture: 3 of 7 rooms», «Ready»", () => {
    const w = world({ en: true, st: "run", m: { st: "run", done: 3, total: 7, rooms: {} }, mk: { rid: "r", started: 1, build: 42 } });
    expect(lines(w.api.tcfBarHtml(GO))).toEqual(["build:done:Building the 3D plan 0:42", "furnish:run:Placing furniture: 3 of 7 rooms", "ready:next:Ready"]);
  });
  it("поставлено, комнат в работе ещё нет: «3D-план строится» идёт, без минут; в очереди — не крутится", () => {
    const at0 = (queued: boolean) => lines(world({ st: "run", m: { st: "run", queued, done: 0, total: 7, rooms: {} }, mk: { rid: "r" } }).api.tcfBarHtml(""));
    expect(at0(false)).toEqual(["build:run:3D-план строится", "furnish:next:Расставляем мебель: 0 из 7 комнат", "ready:next:Готово"]);
    expect(at0(true)[0]).toBe("build:next:3D-план строится");
  });
  it("все 7 из 7, пересборка ещё идёт: мебель закрыта (с минутами), «Готово» крутится", () => {
    const w = world({ st: "run", m: { st: "run", done: 7, total: 7, rooms: {} }, mk: { rid: "r", started: 1, build: 42, furn: 95 } });
    expect(lines(w.api.tcfBarHtml(""))).toEqual(["build:done:3D-план строится 0:42", "furnish:done:Расставляем мебель: 7 из 7 комнат 1:35", "ready:run:Готово"]);
  });
  it("готово: все шаги с галочкой и минутами, «Готово 1:41», кнопка «Обновить»; мебель — из последнего хода (total в метке)", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", started: 1, total: 7, build: 42, furn: 95, fin: 101 } });
    const h = w.api.tcfBarHtml("");
    expect(lines(h)).toEqual(["build:done:3D-план строится 0:42", "furnish:done:Расставляем мебель: 7 из 7 комнат 1:35", "ready:done:Готово 1:41"]);
    expect(h).toContain('data-tcf="done"');
    expect(h).toContain('data-tcf-act="reload"');
  });
  it("без мебели (total 0): «3D-план строится» → «Готово», шага мебели нет", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 0, fin: 58 } });
    expect(lines(w.api.tcfBarHtml(""))).toEqual(["build:done:3D-план строится 0:58", "ready:done:Готово 0:58"]);
  });
  it("нет меток (страницу открыли посреди пересборки): минут нет, а не выдуманные", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 7, fin: 101 } });
    expect(lines(w.api.tcfBarHtml(""))).toEqual(["build:done:3D-план строится", "furnish:done:Расставляем мебель: 7 из 7 комнат", "ready:done:Готово 1:41"]);
  });
  it("«Ответ проверяется» на странице тура не показывается: стадий проверки страница не видит", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 3, build: 5, furn: 9, fin: 10 } });
    expect(lines(w.api.tcfBarHtml("")).map((l) => l.split(":")[0])).toEqual(["build", "furnish", "ready"]);
  });
  it("нет подстановки текстов шагов — запасная полоса, шагов нет", () => {
    const h = world({ st: "run", m: { st: "run", done: 1, total: 2, rooms: {} }, steps: false }).api.tcfBarHtml("");
    expect(h).not.toContain("data-tcf-step");
  });
  it("«не получилось» (fail) — как было, шагов нет", () => {
    const h = world({ st: "fail", m: { st: "fail", err: "edit_failed" } }).api.tcfBarHtml("");
    expect(h).toContain("Не получилось пересчитать");
    expect(h).not.toContain("data-tcf-step");
  });
});

describe("страница: мебель не встала нигде — строка с причиной (по furniture_outcome; фикстура)", () => {
  const rooms = (...o: string[]): Room[] => o.map((x, i) => ({ id: `r${i}`, furniture_outcome: x, furniture_state: x }));
  const note = (w: ReturnType<typeof world>) => { const b = mkBox(); w.api.trPlanFurnFail(b); return b.html; };
  it("подтверждено, мебели нет, комнаты «нет товаров»: «Мебель не получилось расставить: нет товаров — комнаты показаны без мебели»", () => {
    const h = note(world({ st: "idle", confirmed: true, rooms: rooms("no_products", "no_products") }));
    expect(h).toContain('data-tr-furnfail="1"');
    expect(h).toContain("Мебель не получилось расставить: нет товаров — комнаты показаны без мебели");
  });
  it("EN и несколько причин: каждая один раз", () => {
    const h = note(world({ st: "idle", en: true, confirmed: true, rooms: rooms("no_products", "no_space", "no_products") }));
    expect(h).toContain("We couldn’t place the furniture: no products, no space — the rooms are shown without furniture");
  });
  it("до подтверждения — строки нет (там строка rab-10); исход не отказ (pending / не обставляем) — строки нет", () => {
    expect(note(world({ st: "idle", confirmed: false, rooms: rooms("no_products") }))).toBe("");
    expect(note(world({ st: "idle", confirmed: true, rooms: rooms("pending", "not_furnished") }))).toBe("");
  });
  it("мебель где-то встала (есть предметы) — строки нет; старый путь (флага нет) — строки нет", () => {
    expect(note(world({ st: "idle", confirmed: true, items: true, rooms: rooms("no_products") }))).toBe("");
    expect(note(world({ st: "idle", confirmed: true, flags: [], rooms: rooms("no_products") }))).toBe("");
  });
});

describe("страница: метки хода (минуты шагов) по опросам rebuild-status", () => {
  const poll = (w: ReturnType<typeof world>, rebuild: Record<string, unknown>) => {
    const j = { ok: true, version: 5, rebuild: { id: "rb1", kind: "edit", error: null, etaS: null, roomEtaS: {}, ...rebuild } };
    const m = w.api.tcfModel(j, 5, true);
    w.api.trMarks(j, m);
    return m;
  };
  it("конец «3D-план строится» — первый опрос с комнатой в работе; конец мебели — когда N = M; конец — elapsedS готовой", () => {
    const w = world({ st: "run" });
    const mk = () => w.stubs.TCF.mk as Record<string, unknown>;
    poll(w, { status: "running", elapsedS: 10, rooms: { a: "queued", b: "queued" }, done: 0, total: 2 });
    expect(mk().build).toBeUndefined();
    poll(w, { status: "running", elapsedS: 41, rooms: { a: "building", b: "queued" }, done: 0, total: 2 });
    expect(mk().build).toBe(41); expect(mk().started).toBe(1);
    poll(w, { status: "running", elapsedS: 50, rooms: { a: "ready", b: "building" }, done: 1, total: 2 });
    expect(mk().build).toBe(41);                           // метка ставится один раз
    poll(w, { status: "running", elapsedS: 80, rooms: { a: "ready", b: "ready" }, done: 2, total: 2 });
    expect(mk().furn).toBe(80);
    poll(w, { status: "done", elapsedS: 90, rooms: {}, done: 2, total: 2 });
    expect(mk().fin).toBe(90); expect(mk().total).toBe(2);
    expect(w.store.get("tr-confirm-mk")).toContain('"fin":90');
  });
  it("перезагрузка посреди пересборки: метки возвращаются из sessionStorage (тот же rebuild id), чужой id — чистые", () => {
    const w = world({ st: "run" });
    poll(w, { status: "running", elapsedS: 41, rooms: { a: "building" }, done: 0, total: 1 });
    const saved = w.store.get("tr-confirm-mk")!;
    const w2 = world({ st: "run" }); w2.store.set("tr-confirm-mk", saved);
    poll(w2, { status: "running", elapsedS: 60, rooms: { a: "building" }, done: 0, total: 1 });
    expect((w2.stubs.TCF.mk as Record<string, unknown>).build).toBe(41);
    const w3 = world({ st: "run" }); w3.store.set("tr-confirm-mk", saved.replace("rb1", "old"));
    poll(w3, { status: "running", elapsedS: 5, rooms: { a: "queued" }, done: 0, total: 1 });
    expect((w3.stubs.TCF.mk as Record<string, unknown>).build).toBeUndefined();
  });
});
