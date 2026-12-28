import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { confirmStepText, ETAZHI_TITLES, TOUR_BUILD_TITLE } from "@/lib/trial/steps";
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
  it("тексты шагов страницы тура = TOUR_BUILD_TITLE и ETAZHI_TITLES.ready (там 3D собирается на самом деле); хода мебели в steps.ts нет", () => {
    expect(texts.ru).toEqual({ build: TOUR_BUILD_TITLE.ru, ready: ETAZHI_TITLES.ready.ru });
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
type Room = { id: string; kind?: string; furniture_outcome?: string; furniture_code?: string; furniture_state?: string };
type FurnOutcome = { state: string; total?: number; ready?: number; pending?: number; refused?: { room: string; kind: string; outcome?: string | null; code?: string | null }[] };
function world(o: { flags?: string[]; en?: boolean; steps?: boolean; st: "idle" | "run" | "done" | "fail"; m?: Record<string, unknown>; mk?: Record<string, unknown> | null;
  confirmed?: boolean; rooms?: Room[]; items?: boolean; fo?: FurnOutcome; walk?: string }) {
  const store = new Map<string, string>();
  const D = { trial: { flags: o.flags ?? ["neural_plan_v1"], ...(o.fo ? { furniture_outcome: o.fo } : {}) }, variants: [{ id: "v1", room_id: "living", items: o.items ? [{}] : [] }],
    apartment_rooms: o.rooms ?? [{ id: "living", furniture_state: "pending", furniture_outcome: "pending" }] };
  const stubs = {
    D, LANG: o.en ? "en" : "ru", roomIdOf: (v: { room_id?: string }) => String((v && v.room_id) || "living"), trRebuilding: () => false,
    window: o.steps === false ? {} : { __TOUR_STEPS: texts },
    sessionStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
    TCF: { st: o.st, m: o.m ?? null, mk: o.mk ?? null, ed: { confirmedAt: o.confirmed ? "2026-11-29T18:00:00Z" : null, drafts: 0 } },
    escHtml: (s: string) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"),
    trEditable: () => true, tcfCount: () => 0, trWalkHtml: () => o.walk ?? "", tcfLeftOf: () => null,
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
  it("готово: все шаги с галочкой и минутами, «Готово 1:41», кнопка «Далее» (страница ещё без мебели); мебель — из последнего хода (total в метке)", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", started: 1, total: 7, build: 42, furn: 95, fin: 101 } });
    const h = w.api.tcfBarHtml("");
    expect(lines(h)).toEqual(["build:done:3D-план строится 0:42", "furnish:done:Расставляем мебель: 7 из 7 комнат 1:35", "ready:done:Готово 1:41"]);
    expect(h).toContain('data-tcf="done"');
    expect(h).toContain('data-tcf-act="next"');
  });
  it("без мебели (total 0): «3D-план строится» → «Готово», шага мебели нет", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 0, fin: 58 } });
    expect(lines(w.api.tcfBarHtml(""))).toEqual(["build:done:3D-план строится 0:58", "ready:done:Готово 0:58"]);
  });
  it("нет меток (страницу открыли посреди пересборки): минут нет, а не выдуманные", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 7, fin: 101 } });
    expect(lines(w.api.tcfBarHtml(""))).toEqual(["build:done:3D-план строится", "furnish:done:Расставляем мебель: 7 из 7 комнат", "ready:done:Готово 1:41"]);
  });
  it("«3D-план сверяется с фото» на странице тура не показывается: стадий проверки страница не видит", () => {
    const w = world({ st: "done", m: { st: "done" }, mk: { rid: "r", total: 3, build: 5, furn: 9, fin: 10 } });
    expect(lines(w.api.tcfBarHtml("")).map((l) => l.split(":")[0])).toEqual(["build", "furnish", "ready"]);
  });
  it("нет подстановки текстов шагов — запасная полоса, шагов нет", () => {
    const h = world({ st: "run", m: { st: "run", done: 1, total: 2, rooms: {} }, steps: false }).api.tcfBarHtml("");
    expect(h).not.toContain("data-tcf-step");
  });
  it("«не получилось» (fail) — как было, шагов нет", () => {
    const h = world({ st: "fail", m: { st: "fail", err: "edit_failed" } }).api.tcfBarHtml("");
    expect(h).toContain("Не удалось обновить комнату");
    expect(h).not.toContain("data-tcf-step");
  });
});

describe("страница: мебель не встала нигде — строка с причиной (по furniture_outcome; фикстура)", () => {
  const rooms = (...o: string[]): Room[] => o.map((x, i) => ({ id: `r${i}`, kind: "living", furniture_outcome: x, furniture_state: x }));
  const note = (w: ReturnType<typeof world>) => { const b = mkBox(); w.api.trPlanFurnFail(b); return b.html; };
  it("подтверждено, мебели нет, комнаты «нет товаров»: «Мебель не получилось расставить: нет товаров — комнаты показаны без мебели»", () => {
    const h = note(world({ st: "idle", confirmed: true, rooms: rooms("no_products", "no_products") }));
    expect(h).toContain('data-tr-furnfail="1"');
    expect(h).toContain("Мебель не получилось расставить: нет товаров — комнаты показаны без мебели");
  });
  it("EN и несколько причин: каждая один раз", () => {
    const h = note(world({ st: "idle", en: true, confirmed: true, rooms: rooms("no_products", "no_space", "no_products") }));
    expect(h).toContain("We couldn’t place the furniture: no products, no suitable item yet — the rooms are shown without furniture");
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

describe("страница: мебель не встала — настоящая форма сервера `trial.furniture_outcome` (router-2, 22cae62bd) и общий список отказов", () => {
  const note = (w: ReturnType<typeof world>) => { const b = mkBox(); w.api.trPlanFurnFail(b); return b.html; };
  const none = (...codes: [string, string?][]): FurnOutcome => ({ state: "none", total: codes.length, ready: 0, pending: 0,
    refused: codes.map(([code, outcome], i) => ({ room: `r${i}`, kind: "living", outcome: outcome ?? code, code })) });
  it("state none, гостиная no_space_walkthrough: строка с причиной простыми словами, RU и EN", () => {
    const fo = none(["no_space_walkthrough", "no_space"]);
    expect(note(world({ st: "idle", confirmed: true, fo }))).toContain("Мебель не получилось расставить: подходящего товара пока нет — комнаты показаны без мебели");
    expect(note(world({ st: "idle", confirmed: true, en: true, fo }))).toContain("We couldn’t place the furniture: no suitable item yet — the rooms are shown without furniture");
  });
  it("новые причины: scale_unverified / no_window / failed — свои тексты (не «нет товаров»), RU и EN", () => {
    const fo = none(["scale_unverified"], ["no_window"], ["failed"]);
    expect(note(world({ st: "idle", confirmed: true, fo }))).toContain("не смогли проверить размеры, нет окна, что-то пошло не так — комнаты");
    expect(note(world({ st: "idle", confirmed: true, en: true, fo }))).toContain("couldn’t verify the sizes, no window, something went wrong — the rooms");
    expect(note(world({ st: "idle", confirmed: true, fo }))).not.toContain("нет товаров");
  });
  it("state none: причины каждая один раз; не-отказы (size_unverified, not_furnished) в причины не идут", () => {
    const fo = none(["no_products"], ["no_products"], ["no_space"], ["size_unverified"], ["not_furnished"]);
    const h = note(world({ st: "idle", confirmed: true, fo }));
    expect(h).toContain("Мебель не получилось расставить: нет товаров, подходящего товара пока нет — комнаты показаны без мебели");
  });
  it("state none, но в refused[] только не-отказы (ждёт проверки размера) — строки нет", () => {
    expect(note(world({ st: "idle", confirmed: true, fo: none(["size_unverified"], ["not_furnished"]) }))).toBe("");
  });
  it("state partial / pending / ready / no_rooms — строки НЕТ, даже если в refused[] есть отказ", () => {
    for (const state of ["partial", "pending", "ready", "no_rooms"]) {
      const fo = { ...none(["no_space_walkthrough"]), state };
      expect(note(world({ st: "idle", confirmed: true, fo }))).toBe("");
    }
  });
  it("форма сервера главнее комнат: state partial — строки нет, хотя у комнат в данных отказы", () => {
    const fo: FurnOutcome = { state: "partial", total: 2, ready: 1, pending: 0, refused: [{ room: "r0", kind: "living", outcome: "no_products", code: "no_products" }] };
    expect(note(world({ st: "idle", confirmed: true, fo, rooms: [{ id: "a", kind: "living", furniture_state: "refused", furniture_outcome: "no_products" }] }))).toBe("");
  });
  it("старое задание без trial.furniture_outcome: все комнаты-цели в отказе — строка есть (в т.ч. новые коды и state refused)", () => {
    const R: Room[] = [{ id: "a", kind: "living", furniture_state: "refused", furniture_outcome: "no_space", furniture_code: "no_space_walkthrough" },
      { id: "b", kind: "bedroom", furniture_state: "refused", furniture_outcome: "no_window" }, { id: "k", kind: "kitchen", furniture_state: "not_furnished" },
      { id: "o", kind: "living", outdoor: true, furniture_state: "pending" } as Room];
    expect(note(world({ st: "idle", confirmed: true, rooms: R }))).toContain("Мебель не получилось расставить: подходящего товара пока нет, нет окна — комнаты показаны без мебели");
    expect(note(world({ st: "idle", confirmed: true, rooms: [{ id: "a", kind: "living", furniture_state: "refused" }] }))).toContain("нет товаров");
  });
  it("старое задание: есть хоть одна обставленная или ждущая комната-цель — строки нет", () => {
    const bad: Room = { id: "a", kind: "living", furniture_state: "refused", furniture_outcome: "no_products" };
    expect(note(world({ st: "idle", confirmed: true, rooms: [bad, { id: "b", kind: "bedroom", furniture_state: "ready", furniture_outcome: "furnished" }] }))).toBe("");
    expect(note(world({ st: "idle", confirmed: true, rooms: [bad, { id: "b", kind: "bedroom", furniture_state: "pending", furniture_outcome: "pending" }] }))).toBe("");
  });
  it("общий список отказов один: TR_REFUSED рядом с TR_OUT, узкого регэкспа из трёх кодов в trPlanFurnFail нет", () => {
    expect(nofurn).toContain("const TR_REFUSED=");
    const fn = at("function trPlanFurnFail(box){", "\nfunction trMkLoad");
    expect(fn).not.toContain("no_products|no_space|not_readable");
    for (const c of ["no_products", "no_space", "no_space_walkthrough", "not_readable", "scale_unverified", "no_window", "failed"]) expect(nofurn).toContain(c);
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

describe("«Пройтись в 3D» — во всех ветках полосы (T-20261130-tur-mebel, владелец TG 2302)", () => {
  const WALK = '<a class="btn tr-w3d" href="#walk">Пройтись в 3D</a>';
  const cases: [string, Parameters<typeof world>[0]][] = [
    ["до «Подтвердить» (обычная полоса)", { st: "idle", walk: WALK }],
    ["после «Подтвердить», шаги идут", { st: "run", m: { st: "run", done: 1, total: 2, rooms: {} }, walk: WALK }],
    ["запасная полоса (нет текстов шагов)", { st: "run", m: { st: "run", done: 1, total: 2, rooms: {} }, steps: false, walk: WALK }],
    ["«Готово»", { st: "done", m: { st: "done" }, mk: { rid: "r", total: 3, build: 5, furn: 9, fin: 10 }, walk: WALK }],
    ["«Не получилось»", { st: "fail", m: { st: "fail", err: "edit_failed" }, walk: WALK }],
  ];
  for (const [name, o] of cases) {
    it(`${name}: кнопка есть ровно один раз`, () => {
      const h = world(o).api.tcfBarHtml("");
      expect(h.split("Пройтись в 3D").length - 1).toBe(1);
    });
  }
  it("нет плана (trWalkHtml пуст) — строки с кнопкой нет", () => {
    const h = world({ st: "run", m: { st: "run", done: 1, total: 2, rooms: {} } }).api.tcfBarHtml("");
    expect(h).not.toContain("tcf-walk-row");
  });
});

describe("«Далее» после расстановки (T-20261130-tur-mebel, владелец TG 2308)", () => {
  const MK = { rid: "r", started: 1, total: 7, build: 42, furn: 95, fin: 101 };
  const done = (o: Partial<Parameters<typeof world>[0]> = {}) => world({ st: "done", m: { st: "done" }, mk: MK, ...o }).api.tcfBarHtml("");
  it("«Готово» на странице без мебели: кнопка «Далее» вместо «Обновить», действие next", () => {
    const h = done();
    expect(h).toContain('data-tcf-act="next"');
    expect(h).toContain(">Далее<");
    expect(h).not.toContain("Обновить");
    expect(h).not.toContain('data-tcf-act="reload"');
  });
  it("EN: «Next»", () => {
    const h = done({ en: true });
    expect(h).toContain(">Next<");
    expect(h).not.toContain("Refresh");
  });
  it("(−) мебель на странице уже есть (правка обставленной квартиры) — «Обновить» как было", () => {
    const h = done({ items: true });
    expect(h).toContain('data-tcf-act="reload"');
    expect(h).toContain(">Обновить<");
    expect(h).not.toContain("Далее");
  });
  it("(−) хода мебели не было (total 0) — «Далее» вести некуда: «Обновить»", () => {
    const h = done({ mk: { ...MK, total: 0 } });
    expect(h).toContain('data-tcf-act="reload"');
    expect(h).not.toContain("Далее");
  });
  it("(−) пока идёт расстановка и до «Подтвердить» — «Далее» нет", () => {
    expect(world({ st: "run", m: { st: "run", done: 3, total: 7, rooms: {} } }).api.tcfBarHtml("")).not.toContain("Далее");
    expect(world({ st: "idle" }).api.tcfBarHtml("")).not.toContain("Далее");
  });
  it("код страницы: «Далее» не перезагружает страницу само, нажатие открывает «Интерьер», плашка комнаты — та же кнопка", () => {
    expect(at("function tcfTick(){", "\n}\n")).toContain("!tcfNext()");
    expect(html).toContain("else if(a==='next')tcfGoNext()");
    expect(at("function tcfGoNext(){", "\n")).toContain("tcfReload()");
    expect(html).toContain("</b></span>`+(tcfNext()?tcfDoneBtn():`<button class=\"btn cta\" type=\"button\" data-tcf-act=\"reload\">${T('Показать','Show')}</button>`);}");   // Z177: «Комната обновлена» + «Показать»; сама страница подменяется в `tcfTick`
    // вкладки «Интерьер» нет, пока страница держит данные без мебели (до перезагрузки по «Далее»)
    expect(at("function trTabsSync(){", "\n}\n")).toContain("trNoInterior()");
  });
});
