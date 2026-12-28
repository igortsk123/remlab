import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// Z30 Ф7 «ЧТО ЕЩЁ ГРУЗИТСЯ» (план советника fon-try-07): оболочка тура пишет «Мебель ставим…» вместо «В этой комнате предметов нет», пока мебель комнаты ещё ставится,
// и «Фото готовится…», пока сервер делает автофото (`/photos` → `pending`); страница спрашивает снова, пока число больше нуля. Блоки — прямо из исходников.
const c = chitat();
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");

type Komn = { id: string; predmety?: unknown[]; mebel_zhdem?: boolean };

function stendObolochki(komnata: Komn, opts: { foto?: boolean; tab?: string } = {}) {
  const a = c.skript.indexOf("const mebelStavitsya"), b = c.skript.indexOf("\n}\n", c.skript.indexOf("function snimokUi()")) + 3;
  if (a < 0 || b < a) throw new Error("в оболочке нет блока «что ещё грузится»");
  const els: Record<string, { hidden: boolean; textContent: string; dataset: Record<string, string> }> = {};
  const $ = (id: string) => (els[id] ??= { hidden: true, textContent: "", dataset: {} });
  const S = { tab: opts.tab ?? "interyer" };
  const K = { foto_zhdem: !!opts.foto };
  const f = new Function("PROD", "D", "K", "S", "$", "room", "items", "t", "fotos", "menyali", "Sh", "podskazkaSnimka",
    `${c.skript.slice(a, b)}\nreturn {mebelStavitsya, zhdemChto, snimokUi};`)(
    true, { komnaty: [komnata] }, K, S, $, () => komnata, (r: Komn) => r.predmety || [], (k: string) => `[${k}]`, () => [], {}, { layout() {} }, () => {},
  ) as { mebelStavitsya: (r: Komn) => boolean; zhdemChto: () => string; snimokUi: () => void };
  return { ...f, $, S };
}

describe("оболочка: что ещё грузится", () => {
  it("мебель комнаты ещё ставится и предметов нет — «Мебель ставим…»; есть предметы или не ставится — прежнее", () => {
    expect(stendObolochki({ id: "living", mebel_zhdem: true }).zhdemChto()).toBe("mebelstavim");
    expect(stendObolochki({ id: "living", mebel_zhdem: true, predmety: [{ msid: "a" }] }).zhdemChto()).toBe("");
    expect(stendObolochki({ id: "living", mebel_zhdem: false }).zhdemChto()).toBe("");
    expect(stendObolochki({ id: "living" }).mebelStavitsya({ id: "x", mebel_zhdem: true })).toBe(true);
  });
  it("фото делаются — «Фото готовится…»; мебель идёт раньше фото", () => {
    expect(stendObolochki({ id: "living" }, { foto: true }).zhdemChto()).toBe("fotogotovitsya");
    expect(stendObolochki({ id: "living", mebel_zhdem: true }, { foto: true }).zhdemChto()).toBe("mebelstavim");
  });
  it("пилюля над видом: видна с текстом, пока что-то грузится; на «Планировке» и без ожидания — скрыта", () => {
    const s = stendObolochki({ id: "living", mebel_zhdem: true }); s.snimokUi();
    expect(s.$("snimok").hidden).toBe(false); expect(s.$("snimok").textContent).toBe("[mebelstavim]"); expect(s.$("snimok").dataset.st).toBe("hod");
    const p = stendObolochki({ id: "living", mebel_zhdem: true }, { tab: "plan" }); p.snimokUi(); expect(p.$("snimok").hidden).toBe(true);
    const n = stendObolochki({ id: "living" }); n.snimokUi(); expect(n.$("snimok").hidden).toBe(true);
  });
  it("тексты — в обоих языках; список комнаты берёт «Мебель ставим…» вместо «предметов нет»", () => {
    const i18n = JSON.parse(c.i18n) as Record<string, Record<string, string>>;
    for (const lang of ["ru", "en"]) for (const k of ["mebelstavim", "fotogotovitsya"]) expect(i18n[lang]![k], `${lang}.${k}`).toBeTruthy();
    expect(c.skript).toContain("t(mebelStavitsya(r) ? 'mebelstavim' : 'none')");
  });
  it("страница тура шлёт оболочке оба признака", () => {
    expect(c.vid).toContain("mebel_zhdem: stavim");
    expect(c.vid).toContain("foto_zhdem: typeof FZ === 'object' && FZ.n > 0");
    expect(c.vid).toContain("varPending(vs[i])");
  });
});

describe("страница: опрос, пока фото делаются", () => {
  afterEach(() => { vi.useRealTimers(); });
  function stand(visible = true) {
    const a = html.indexOf("const FZ={n:0"), b = html.indexOf("async function loadTourShots(){");
    if (a < 0 || b < a) throw new Error("в странице нет блока FZ");
    const loads: number[] = [];
    const doc = { visibilityState: visible ? "visible" : "hidden" };
    const f = new Function("document", "loadShots", `${html.slice(a, b)}\nreturn {FZ, fotoZhdemSeen, fotoZhdemPoll};`)(doc, () => loads.push(Date.now())) as {
      FZ: { n: number; t0: number }; fotoZhdemSeen: (n: unknown) => void; fotoZhdemPoll: () => void;
    };
    return { ...f, loads, doc };
  }
  it("число из ответа сервера: есть — спрашиваем каждые 15 с; нет (или мусор) — не спрашиваем", () => {
    vi.useFakeTimers();
    const s = stand();
    s.fotoZhdemSeen(2); expect(s.FZ.n).toBe(2);
    vi.advanceTimersByTime(14000); expect(s.loads).toHaveLength(0);
    vi.advanceTimersByTime(2000); expect(s.loads).toHaveLength(1);
    s.fotoZhdemSeen(0); expect(s.FZ.n).toBe(0); vi.advanceTimersByTime(60000); expect(s.loads).toHaveLength(1);
    for (const bad of [undefined, null, "x", -3, NaN]) { s.fotoZhdemSeen(bad); expect(s.FZ.n).toBe(0); }
  });
  it("вкладка в фоне — не спрашиваем, но очередь не теряем; спрос идёт не дольше 25 минут", () => {
    vi.useFakeTimers();
    const s = stand(false);
    s.fotoZhdemSeen(1); vi.advanceTimersByTime(31000); expect(s.loads).toHaveLength(0);
    s.doc.visibilityState = "visible"; vi.advanceTimersByTime(15000); expect(s.loads).toHaveLength(1);
    vi.advanceTimersByTime(26 * 60000); expect(s.FZ.n).toBe(0);
    const n = s.loads.length; vi.advanceTimersByTime(60000); expect(s.loads).toHaveLength(n);
  });
  it("число берётся из `/photos` при загрузке готовых фото", () => {
    expect(html).toContain("fotoZhdemSeen(Math.max(+(j&&j.pending)||0, zhdutSt));");   // Z87-n3 шаг 4: к числу автофото — комнаты «заказано, ещё делается» из статуса
    expect(html).toContain("const zhdutSt=fotoStatusSeen(j&&j.status);");
  });
});
