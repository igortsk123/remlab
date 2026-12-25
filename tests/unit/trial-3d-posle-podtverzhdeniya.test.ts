import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import SLOY from "../../tools/etazhi-stranica/pokaz-sloy.json";

// Z124 (владелец TG 5458, 5462–5465, стенд 25.12): после «Всё верно, подтвердить» кнопка «Смотреть в 3D →» открывала тур, а страница тура с ключом агента тут же
// отправляла обратно на «Ваша планировка», пока у комнаты «после подтверждения» (`awaiting_confirm`) нет мебели — по кругу, 3D не открывался.
// Здесь — настоящие `poslat` (слой тура), `trAwaitCheck`/`trAwaitCheckWait` и `trpOk` (страница) на заглушках.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
const cut = (s: string, from: string, to: string): string => {
  const i = s.indexOf(from), j = s.indexOf(to, i + 1);
  return i >= 0 && j > i ? s.slice(i, j) : "";
};
const srcCheck = cut(html, "const trAwaitCheck=", "const trNoFurnPath");
const srcOk = cut(html, "function trpOk(){", "function trpMark(){");
const srcPoslat = cut(vid, "function poslat()", "var podborOtkryt");

type O = { k?: boolean; await?: boolean; confirmedAt?: string | null; flag?: boolean; ld?: boolean; editable?: boolean; drafts?: number };
function sim(o: O = {}) {
  const sent: { type: string; plan?: boolean }[] = [];
  const store: Record<string, string> = o.flag ? { "tr-pd-ok:JOB": "1" } : {};
  const TCF = { ed: o.confirmedAt === undefined && o.ld === false ? null : { confirmedAt: o.confirmedAt ?? null }, ld: o.ld ?? true };
  const page = new Function("TRP_KEY", "TCF", "tcfCount", "localStorage", "trJobId", "trAwaitConfirm", "trEditable",
    `${srcOk}\n${srcCheck}\nreturn {trpOk, trAwaitCheck, trAwaitCheckWait};`)(
    "tr-pd-ok:", TCF, () => o.drafts ?? 0, { getItem: (k: string) => store[k] ?? null }, () => "JOB", () => o.await ?? true, () => o.editable ?? true);
  const run = new Function("q", "window", "location", "document", "trAwaitCheck", "trAwaitCheckWait", "dannye", "JSON",
    `let sdannymi = true, ushli = false, poslano = '', opros = false;\n${srcPoslat}\nreturn {poslat, uhli: () => ushli};`)(
    new URLSearchParams(o.k === false ? "lang=ru" : "lang=ru&k=KKKK"), { parent: { postMessage: (m: { type: string; plan?: boolean }) => sent.push(m) } }, { origin: "https://x" },
    { querySelector: () => null }, page.trAwaitCheck, page.trAwaitCheckWait, () => ({ komnaty: [] }), JSON);
  return { ...run, page, sent, TCF };
}
const types = (s: { sent: { type: string }[] }) => s.sent.map((m) => m.type);

describe("Z124: источники найдены", () => {
  it("блоки страницы и слоя на месте", () => {
    expect(srcCheck).toContain("trAwaitCheckWait"); expect(srcOk).toContain("confirmedAt"); expect(srcPoslat).toContain("postMessage");
  });
});

describe("Z124: тур с ключом агента после «Всё верно»", () => {
  it("подтверждено на сервере, мебели ещё нет — оболочке уходят данные тура, назад на проверку не гонят", () => {
    const s = sim({ confirmedAt: "2026-12-25T11:08:37Z" }); s.poslat();
    expect(types(s)).toEqual(["dannye"]); expect(s.uhli()).toBe(false);
  });
  it("подтверждено меткой браузера (сервер ещё не ответил, но ответ уже был) — так же", () => {
    const s = sim({ flag: true, confirmedAt: null }); s.poslat();
    expect(types(s)).toEqual(["dannye"]);
  });
  it("НЕ подтверждено и комната ждёт подтверждения — как прежде: на мастер проверки, раз за открытие, данных нет", () => {
    const s = sim({ confirmedAt: null }); s.poslat(); s.poslat();
    expect(s.sent).toEqual([{ type: "staryj", plan: true }]); expect(s.uhli()).toBe(true);
  });
  it("после подтверждения агент снова правит (есть черновики) — на проверку возвращаем, это уже не подтверждённая версия", () => {
    const s = sim({ confirmedAt: "2026-12-25T11:08:37Z", drafts: 2 }); s.poslat();
    expect(types(s)).toEqual(["staryj"]);
  });
  it("правки с сервера ещё не пришли — ничего не решаем и не шлём; пришли («подтверждено») — идут данные", () => {
    const s = sim({ ld: false }); s.poslat();
    expect(s.sent).toEqual([]);
    s.TCF.ld = true; s.TCF.ed = { confirmedAt: "2026-12-25T11:08:37Z" }; s.poslat();
    expect(types(s)).toEqual(["dannye"]);
  });
  it("сервер правки не отдал совсем (ld, но ed нет) — прежнее поведение: на проверку, а не вечное ожидание", () => {
    const s = sim({ ld: false }); s.TCF.ld = true; s.TCF.ed = null; s.poslat();
    expect(types(s)).toEqual(["staryj"]);
  });
  it("покупатель (нет ключа) и мебель стоит — оболочка с данными, как было", () => {
    const a = sim({ k: false }); a.poslat(); expect(types(a)).toEqual(["dannye"]);
    const b = sim({ await: false }); b.poslat(); expect(types(b)).toEqual(["dannye"]);
  });
});

describe("Z124: связка исходников", () => {
  it("слой тура зовёт `trAwaitCheck`, а не голый `trAwaitConfirm`, и ждёт правки до решения", () => {
    expect(srcPoslat).toContain("trAwaitCheck()");
    expect(srcPoslat).not.toMatch(/trAwaitConfirm\(\)\) \{ ushli/);
    expect(srcPoslat.indexOf("trAwaitCheckWait")).toBeGreaterThan(0);
    expect(srcPoslat.indexOf("trAwaitCheckWait")).toBeLessThan(srcPoslat.indexOf("type: 'staryj'"));
    expect(SLOY.vid).toContain("trAwaitCheck()) { ushli = true;");
  });
  it("`tcfInit` выставляет `TCF.ld` в любом исходе (иначе тур агента висел бы без данных)", () => {
    const init = cut(html, "async function tcfInit(){", "// Z44 «ПОПРАВИТЬ РАМКОЙ»");
    expect(init).toMatch(/finally\{\s*TCF\.ld=true;/);
    expect(html).toMatch(/const TCF=\{ed:null[^\n]*\bld:false/);
  });
});
