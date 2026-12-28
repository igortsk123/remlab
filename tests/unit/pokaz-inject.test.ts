import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { chitat, obolochka, vstavitVid } from "../../tools/etazhi-stranica/inject-pokaz";

const c = chitat();
const slovar = JSON.parse(c.i18n) as Record<"ru" | "en", Record<string, string>>;

describe("слой показа /try", () => {
  it("листание «Фото»: полоска суммы переезжает только вместе с комнатой; спрятанная страница 3D её не двигает", () => {
    const stroka = (s: string) => c.skript.split("\n").find((l) => l.startsWith(s))!;
    const funkciya = (s: string) => c.skript.slice(c.skript.indexOf(s), c.skript.indexOf("\n}\n", c.skript.indexOf(s)) + 3);
    const kod = [stroka("const fotoSost ="), stroka("const fotoObnovl ="), stroka("const fotoSkryt ="), stroka("const fotos ="), stroka("const vseFoto ="), funkciya("function plashka("), funkciya("function go("), funkciya("function komnataIzTriDe(")].join("\n");
    const tut = { style: { left: "", width: "" }, before: () => {} };
    const bar = { dataset: {}, querySelector: () => tut, querySelectorAll: () => [] };
    const plate = { querySelector: () => bar, children: [{}, {}, bar, {}] };
    const D = { komnaty: [{ id: "living", cena: 200 }, { id: "bedroom", cena: 100 }], vidy: { foto: ["living", "living", "bedroom", "bedroom"].map((komnata, i) => ({ komnata, src: String(i) })) } };
    const S = { room: 0, shot: 0, tab: "foto" };
    const items = (k: { cena: number }) => [k.cena];
    const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);
    let risovat = () => {};
    const api = new Function("D", "S", "$", "el", "t", "money", "cena", "sum", "items", "room", "draw", "PROD", "K", "AGENT", `${kod}\nreturn {go, plashka, komnataIzTriDe};`)(
      D, S, () => plate, () => ({}), (k: string) => k, String, (v: number) => (v > 0 ? String(v) : ""), sum, items, () => D.komnaty[S.room], () => risovat(), null, null, false,
    ) as { go: (n: number) => void; plashka: (all: number[]) => void; komnataIzTriDe: (d: { id: string }) => void };
    risovat = () => api.plashka(D.komnaty.flatMap(items));
    risovat();
    const hod: string[] = [];
    for (let i = 0; i < 4; i++) {
      const bylo = { left: tut.style.left, room: S.room };
      api.go(1);
      expect(tut.style.left !== bylo.left, `шаг ${i + 1}`).toBe(S.room !== bylo.room);
      hod.push(D.komnaty[S.room]!.id);
    }
    expect(hod).toEqual(["living", "bedroom", "bedroom", "living"]);
    for (const tab of ["foto", "plan"]) {
      S.tab = tab;
      api.komnataIzTriDe({ id: "bedroom" });
      expect(S.room, tab).toBe(0);
    }
    S.tab = "interyer";
    api.komnataIzTriDe({ id: "bedroom" });
    expect(S.room).toBe(1);
  });

  it("боевой тур: пока колонки ещё нет, данные и «готова» от страницы тура принимаются — иначе через 25 с уход в старый тур", () => {
    const telo = c.skript.match(/addEventListener\('message', (e => \{[\s\S]*?\n\})\);/)![1];
    const d3 = {};
    const bylo: string[] = [];
    const slushat = new Function("D", "location", "PROD", "$", "S", "prishli", "clearTimeout", "gotovo", "zhdiOff", `return ${telo}`)(
      undefined, { origin: "x" }, {}, () => ({ contentWindow: d3 }), { zhdat: 7 }, () => bylo.push("dannye"), (n: number) => bylo.push(`stop ${n}`), false, () => bylo.push("zhdi"),
    ) as (e: object) => void;
    for (const type of ["gotovo", "dannye"]) slushat({ origin: "x", source: d3, data: { type } });
    slushat({ origin: "x", source: {}, data: { type: "dannye" } });
    expect(bylo).toEqual(["stop 7", "dannye", "zhdi"]);   // первые данные снимают заглушку (Z45)
  });

  it("«Планировка»: нажатия человека гасятся, а свои (закрыть окно комнаты) проходят — иначе вместо чертежа квартиры оставалась схема комнаты", () => {
    const telo = [...c.vid.matchAll(/addEventListener\('click', (function \(e\) \{[\s\S]*?\n  \}), true\);/g)].map((m) => m[1]!).find((s) => s.includes("kartinkaPlana"))!;
    const gasit = (vid: string, isTrusted: boolean, pokupatel = true, pravka = false, knopka = false) => {
      let stop = false;
      const f = new Function("pokupatel", "want", "pravka", "document", "window", "location", "kartinkaPlana", "pzGasit", "pzOkno", `return ${telo}`)(pokupatel, { vid }, pravka, { querySelector: () => null }, {}, {}, null, 0, () => null) as (e: object) => void;
      f({ isTrusted, target: { closest: () => (knopka ? {} : null) }, preventDefault: () => {}, stopPropagation: () => (stop = true) });
      return stop;
    };
    expect(gasit("plan", true, true, false, true)).toBe(false);   // «+» и «−» приближения чертежа — свои кнопки: клик до них доходит (TG 6084)
    expect(gasit("plan", true)).toBe(true);
    expect(gasit("plan", false)).toBe(false);
    expect(gasit("interyer", true)).toBe(false);
    expect(gasit("plan", true, false)).toBe(false);   // агенту с ключом правка остаётся
    expect(gasit("plan", true, true, true)).toBe(false);   // в «Изменить расстановку» тап — выбор предмета, а не чертёж на весь экран (TG 5699)
  });

  it("замена товара: список закрывается, шторка на телефоне сворачивается и открыт «Интерьер»", () => {
    const kod = c.skript.slice(c.skript.indexOf("function kZamene()"), c.skript.indexOf("\n}\n", c.skript.indexOf("function kZamene()")) + 3);
    // (свой список оболочки `openSwap` с этим вызовом убран — замену делает лист подбора тура; kZamene остаётся для новой колонки боевого тура)
    expect(c.skript).toContain("kZamene();");
    for (const [tab, tel] of [["foto", true], ["tur", false], ["interyer", true]] as const) {
      const S = { tab, shot: 3, snova: false };
      const shtorka: number[] = [];
      new Function("S", "Sh", `${kod}\nkZamene();`)(S, { tel: () => tel, set: (p: number) => shtorka.push(p) });
      expect(S.tab).toBe("interyer");
      expect(S.snova).toBe(tab !== "interyer");
      expect(shtorka).toEqual(tel ? [0] : []);
    }
  });

  it("боевой тур: новая колонка после «Заменить» сворачивает список; без выбора или без «Заменить» — нет (TG 3414)", () => {
    const nach = c.skript.indexOf("function prishli(d)");
    const kod = c.skript.slice(nach, c.skript.indexOf("\n}\n", nach) + 3);
    expect(c.skript).toContain("zhdu = {kom: room().id, msid: String(x.msid)};\n  vStsenu({type: 'podbor'");
    const kolonka = (...msid: string[]) => ({ komnaty: [{ id: "r1", predmety: msid.map(m => ({ msid: m })) }] });
    for (const [zhdu, msid, raz] of [
      [{ kom: "r1", msid: "a1" }, ["b2"], 1], [{ kom: "r1", msid: "a1" }, ["a1"], 0],
      [{ kom: "r1", msid: "a1" }, [], 0], [null, ["b2"], 0],
    ] as const) {
      let svernuto = 0;
      new Function("D", "K", "S", "q", "room", "items", "tabs", "draw", "kZamene", "zhdu", "d", "PROD", "bazaSostava", "menyal", `${kod}\nprishli(d);`)(
        kolonka("a1"), null, { tab: "interyer" }, new URLSearchParams(), () => ({ id: "r1" }),
        (r: { predmety: unknown[] }) => r.predmety, () => ["interyer"], () => {}, () => { svernuto++; }, zhdu, kolonka(...msid), false, {}, () => {});
      expect(svernuto).toBe(raz);
    }
    // Z6: боевой тур — первый состав комнаты запоминаем, другой (товар заменили в окне подбора 3D) = «комнату меняли»; пустой состав базой не считается
    const menyali: string[] = [], baza: Record<string, string> = {};
    const prishli = (d: unknown) => new Function("D", "K", "S", "q", "room", "items", "tabs", "draw", "kZamene", "zhdu", "d", "PROD", "bazaSostava", "menyal", `${kod}\nprishli(d);`)(
      null, null, { tab: "interyer" }, new URLSearchParams(), () => ({ id: "r1" }), (r: { predmety: unknown[] }) => r.predmety, () => ["interyer"], () => {}, () => {}, null, d,
      true, baza, (id: string) => menyali.push(id));
    prishli(kolonka()); prishli(kolonka("a1", "b1")); prishli(kolonka("a1", "b1"));
    expect(menyali).toEqual([]);                      // пустой первый состав и повтор того же — не изменение
    prishli(kolonka("a1", "b2"));
    expect(menyali).toEqual(["r1"]);
  });

  it("шторка под окном подбора (скрыта) не двигается за экран: запоминает положение, после закрытия перекладывается", () => {
    const nach = c.skript.indexOf("const skryta = sd =>");
    const kod = c.skript.slice(nach, c.skript.indexOf("\n  }\n", c.skript.indexOf("function set(pos)", nach)) + 5);
    for (const [vidno, dvigali] of [[0, 0], [1, 1]] as const) {
      const sd = { dataset: { pos: "3" }, getClientRects: () => ({ length: vidno }) };
      let apply = 0;
      new Function("g", "tel", "edges", "apply", "mid", `${kod}\nset(0);`)(
        (id: string) => (id === "panel" ? sd : { scrollTop: 5 }), () => true, () => ({ min: 0, max: 800 }), () => { apply++; }, () => 0);
      expect(apply).toBe(dvigali);
      if (!vidno) expect(sd.dataset.pos).toBe("0");
    }
    expect(c.skript).toContain("if (!sd || app.hidden || skryta(sd)) return;");
    expect(c.skript).toContain("if (!e.data.open) Sh.layout();");
  });

  it("прогулка: «Развернуться» — только когда человек встал, на ходу не предлагается (TG 3361)", () => {
    // TG 5705: кнопка — в тот же кадр, когда шаг кончился (два кадра подряд на одном месте), не опросом раз в 300 мс
    const nach = c.vid.indexOf("var shag = null;");
    const kod = c.vid.slice(nach, c.vid.indexOf("\n  }\n", c.vid.indexOf("function kadrShag(")) + 5);
    const progon = (src: string, stoitKadrov = 2, hodMs = 1000) => {
      const cam = { position: { x: 0, z: 0 } };
      let pokazano = -1, sejchas = 0;
      const Dt = { now: () => sejchas };
      const api = new Function("vProgulke", "razvorot", "Date", "uSteny", `${src}\nreturn {nachat: () => { shag = {x: NaN, z: 0, t: Date.now()}; }, kadr: kadrShag};`)(
        () => true, (p: boolean) => { if (p && pokazano < 0) pokazano = sejchas; }, Dt, () => true) as { nachat(): void; kadr(c: typeof cam): void };
      api.nachat();
      let konecHoda = -1;
      for (sejchas = 0; sejchas < 3000 && pokazano < 0; sejchas += 16) {      // кадры по ~60 в секунду, идём 2,6 м/с
        if (sejchas <= hodMs) cam.position.x = (sejchas * 2.6) / 1000; else if (konecHoda < 0) konecHoda = sejchas - 16;
        api.kadr(cam);
      }
      return { ms: pokazano < 0 ? null : pokazano - konecHoda, naHodu: pokazano >= 0 && pokazano <= hodMs };
    };
    const r = progon(kod);
    expect(r.naHodu).toBe(false);                                      // на ходу не предлагается
    expect(r.ms).not.toBeNull();
    expect(r.ms!).toBeLessThanOrEqual(100);                            // замер: после последнего шага ≤100 мс (было ~0,7 с)
    expect(progon(kod, 2, 9000).ms).toBeNull();                        // идёт без остановки — кнопки нет
    // мутация: порог остановки «на месте» слишком грубый (5 см за кадр) — кнопка выскочила бы посреди шага
    expect(progon(kod.replace("< 0.0005", "< 0.05")).naHodu).toBe(true);
    expect(c.vid).toContain("if (shag && kadr && kadr.cam === cam) kadrShag(cam);");
  });

  it("прежний тур сам — только если рамка молчит 25 с; идёт ход — ждём до 60 с (otvet-52 §2)", () => {
    const nach = c.skript.indexOf("let zhdatS = 0");
    const kod = c.skript.slice(nach, c.skript.indexOf("function zapusk() {", nach));
    // ход: `gruz` раз в секунду до указанной секунды; `gotovo` — на указанной секунде
    const progon = (gruzDo: number, gotovoNa = 1000) => {
      vi.useFakeTimers();
      const ushli: [number, boolean][] = [], S: { zhdat?: ReturnType<typeof setTimeout> } = {}, t0 = Date.now();
      const api = new Function("S", "staryj", `let gotovo = false;\n${kod}\nreturn {zhdatRamku, hod: () => { slyshno = Date.now(); }, gotov: () => { gotovo = true; clearTimeout(S.zhdat); }};`)(
        S, (_p: boolean, sam: boolean) => ushli.push([Math.round((Date.now() - t0) / 1000), sam])) as { zhdatRamku(): void; hod(): void; gotov(): void };
      api.zhdatRamku();
      for (let sek = 1; sek <= 90; sek++) {
        vi.advanceTimersByTime(1000);
        if (sek <= gruzDo) api.hod();
        if (sek === gotovoNa) api.gotov();
      }
      vi.useRealTimers();
      return ushli;
    };
    expect(progon(0)).toEqual([[25, true]]);        // тишина
    expect(progon(90, 40)).toEqual([]);             // ход идёт, поднялась на 40-й секунде
    expect(progon(90)).toEqual([[60, true]]);       // ход идёт, но так и не поднялась
    expect(progon(10)).toEqual([[35, true]]);       // ход оборвался — 25 с тишины после него
    expect(progon(0, 20)).toEqual([]);              // поднялась до 25 с
    expect(c.skript).toContain("fr.onload = () => { if (!gotovo) zhdatRamku(); };");
    expect(c.skript).toContain("if (e.data.type === 'gruz' || e.data.type === 'dannye') slyshno = Date.now();");
  });

  it("опрос о стиле на телефоне — на весь экран: место под спрятанную панель не держим", () => {
    const tel = c.css.slice(c.css.indexOf("@media (max-width:700px){"));
    expect(tel).toContain(".app.opros .view{bottom:0}");
  });

  const kusok = (src: string, ot: string, do_: string) => src.slice(src.indexOf(ot), src.indexOf(do_, src.indexOf(ot)));
  type Uzel = { hidden: boolean; textContent: string; dataset: Record<string, string>; style: { setProperty: () => void } };
  const uzel = (): Uzel => ({ hidden: true, textContent: "", dataset: {}, style: { setProperty: () => {} } });

  function obolochkaFoto(o: { vkl?: boolean; video?: boolean; otvety?: unknown[]; boevoy?: { snimki?: number; predmety?: number; bezFoto?: boolean } } = {}) {
    const kod = kusok(c.skript, "let sn = null;", "\nfunction drawView() {");
    const nodes: Record<string, Uzel> = {};
    const $ = (id: string) => (nodes[id] ??= uzel());
    const D: { vidy?: { foto: { komnata: string; src: string }[] } } = {};
    const S: { tab: string; lang: string; podsk?: boolean } = { tab: "interyer", lang: "ru" };
    const pamyat: Record<string, string> = o.video ? { pokaz_podskazka_foto: "1" } : {};
    let risovat = () => {};                       // перерисовка оболочки: в ней и строка хода
    const zakazy: string[] = [], pokazano: string[] = [], zhdut: (() => void)[] = [], otvety = [...(o.otvety ?? [])];
    const api = new Function("$", "q", "K", "D", "S", "Sh", "room", "t", "Foto", "localStorage", "requestAnimationFrame", "innerHeight", "drawView", "setTimeout", "fetch", "PROD", "fotos", "items", "addEventListener",
      `${kod}\nreturn {snimokUi, zakazat, izm, podskazkaUbrat, menyal, menyali, fotoGotovo};`)(
      $, new URLSearchParams(o.vkl === false ? "" : "snimok=1"), {}, D, S, { layout: () => {} }, () => ({ id: "living", foto_mozhno: !o.boevoy?.bezFoto }), (k: string) => k,
      { zoom: (url: string) => pokazano.push(url) }, { getItem: (k: string) => pamyat[k] ?? null, setItem: (k: string, v: string) => (pamyat[k] = v) },
      () => {}, 667, () => risovat(), (f: () => void) => zhdut.push(f),
      (url: string) => { zakazy.push(url); return Promise.resolve({ json: () => Promise.resolve(otvety.shift()) }); },
      o.boevoy ? {} : null, () => Array(o.boevoy?.snimki ?? 0).fill({}), () => Array(o.boevoy?.predmety ?? 3).fill({}),
      () => {},
    ) as { snimokUi: () => void; zakazat: (k: string, body: unknown) => void; izm: Record<string, { izm: boolean; mozhno: boolean }>; podskazkaUbrat: () => void; menyal: (id: string) => void; fotoGotovo: (id: string) => void };
    risovat = () => api.snimokUi();
    const dalshe = async () => { for (let i = 0; i < 4; i++) { await new Promise((ok) => globalThis.setTimeout(ok, 0)); zhdut.splice(0).forEach((f) => f()); } };
    return { api, $, D, S, pamyat, zakazy, pokazano, dalshe };
  }

  it("📷 нет, пока комнату не меняли и там, где снять нельзя; подсказка — один раз, крестик убирает", () => {
    const x = obolochkaFoto();
    x.api.snimokUi();
    expect(x.$("snap").hidden).toBe(true);
    for (const [izm, mozhno] of [[false, true], [true, false]] as const) {
      x.api.izm.living = { izm, mozhno };
      x.api.snimokUi();
      expect(x.$("snap").hidden).toBe(true);
    }
    x.api.izm.living = { izm: true, mozhno: true };
    x.api.snimokUi();
    expect([x.$("snap").hidden, x.$("podsk").hidden]).toEqual([false, false]);
    expect(x.pamyat.pokaz_podskazka_foto).toBe("1");
    x.api.podskazkaUbrat();
    x.api.snimokUi();
    expect(x.$("podsk").hidden).toBe(true);
    for (const o of [{ vkl: false }, { video: true }]) {
      const y = obolochkaFoto(o);
      y.api.izm.living = { izm: true, mozhno: true };
      y.api.snimokUi();
      expect([y.$("snap").hidden, y.$("podsk").hidden]).toEqual([o.vkl === false, true]);
    }
    for (const l of ["ru", "en"] as const) expect(slovar[l].nofoto).not.toMatch(/Сделать фото|Make a photo|Take a photo|Take photo/i);
  });

  it("боевой тур: 📷 только после изменений в комнате (и пока у неё нет снимка); подсказка один раз; заказ ведёт сама страница 3D (Z6)", () => {
    for (const [tab, snimki, predmety, net] of [
      ["interyer", 0, 3, false], ["foto", 0, 3, false], ["foto", 1, 3, true], ["plan", 0, 3, true], ["interyer", 0, 0, true],
    ] as const) {
      const x = obolochkaFoto({ vkl: false, boevoy: { snimki, predmety } });
      x.S.tab = tab;
      x.api.snimokUi();
      expect([tab, "до изменений", x.$("snap").hidden]).toEqual([tab, "до изменений", true]);   // комнату не меняли — кнопки нет нигде
      x.api.menyal("living");
      x.api.snimokUi();
      expect([tab, snimki, predmety, x.$("snap").hidden]).toEqual([tab, snimki, predmety, net]);
    }
    // подсказка — один раз за всё время: первое появление кнопки показывает, повторное (другая комната, вкладка, новая страница) — нет
    const p = obolochkaFoto({ vkl: false, boevoy: { snimki: 0, predmety: 3 } });
    p.api.menyal("living");
    expect([p.$("snap").hidden, p.$("podsk").hidden, p.pamyat.pokaz_podskazka_foto]).toEqual([false, false, "1"]);
    p.api.podskazkaUbrat(); p.api.snimokUi();
    expect(p.$("podsk").hidden).toBe(true);
    const p2 = obolochkaFoto({ vkl: false, video: true, boevoy: { snimki: 0, predmety: 3 } });   // уже подсказывали
    p2.api.menyal("living");
    expect([p2.$("snap").hidden, p2.$("podsk").hidden]).toEqual([false, true]);
    // что считается изменением комнаты: замена товара (оболочка и 3D), отделка, правка планировки — и только это
    expect(c.skript).toContain("S.zam[m.komnata + '|' + m.tip] = m; vStsenu(m); menyal(m.komnata);");
    expect(c.skript).toContain("S.zam[d.komnata + '|' + x.tip] = {type: 'zamena', komnata: d.komnata, tip: x.tip, msid: n.msid};\n  menyal(d.komnata);");
    expect(c.skript).toContain("vStsenu({type: 'otdelka', gid: g.id, vid: v.id, fokus: true}); menyal(room().id);");
    expect(c.skript).toContain("function izmPokazat(d) {\n  menyal(d.komnata);");
    expect(c.skript).toContain("podskazkaUbrat();\n    Sh.set(0);");
    expect(c.skript).toContain("vStsenu({type: 'foto', komnata: S.snap})");
    expect(c.skript).toContain("if (!PROD && e.data.type === 'zakaz-foto')");
    expect(c.vid).toContain("if (!sdannymi) snimatMozhno();");
    expect(c.vid).toContain("d.type === 'foto') foto =");
    expect(c.vid).toContain("vwRealistic();");
  });

  it("боевой тур: комнате без photo_ok 📷 не показываем даже после замены (нажатие молчало)", () => {
    const x = obolochkaFoto({ vkl: false, boevoy: { snimki: 0, predmety: 3, bezFoto: true } });
    x.api.snimokUi(); x.api.menyal("living");
    expect(x.$("snap").hidden).toBe(true);
  });

  it("боевой тур: замена → 📷 → фото готово → 📷 нет → новая замена → 📷 снова (Z6, владелец: после фото кнопка скрыта до новой правки)", () => {
    const x = obolochkaFoto({ vkl: false, boevoy: { snimki: 0, predmety: 3 } });   // вкладка «Интерьер», у комнаты есть предметы
    const vid = () => [x.$("snap").hidden, x.$("podsk").hidden];
    x.api.snimokUi();
    expect(vid()[0]).toBe(true);                    // тур открыт — кнопки нет
    x.api.menyal("living");
    expect(vid()).toEqual([false, false]);          // заменили — 📷 и подсказка
    x.api.fotoGotovo("living");
    expect(vid()).toEqual([true, true]);            // фото готово, вкладка «Интерьер» — кнопки и подсказки нет
    x.api.snimokUi();
    expect(x.$("snap").hidden).toBe(true);          // перерисовка без правки её не возвращает
    x.api.menyal("living");
    expect(x.$("snap").hidden).toBe(false);         // новая правка — 📷 снова
    x.api.fotoGotovo("kuhnya");                     // фото другой комнаты эту не трогает
    expect(x.$("snap").hidden).toBe(false);
    // страница 3D говорит «фото готово» по своему событию; комната — по кадрам события; правили после заказа — молчит
    const a = c.vid.indexOf("document.addEventListener('remlab:photo'"), b = c.vid.indexOf("function zakazFoto");
    expect(a).toBeGreaterThan(0);
    const slushatel = (shots: { vid: string }[], stateId: string, tekushchee: string) => {
      const poslano: unknown[] = []; let sob: (e: unknown) => void = () => {};
      new Function("document", "allVariants", "cur", "curStateId", "roomIdOf", "window", "location",
        `${c.vid.slice(a, b)}`)({ addEventListener: (_n: string, f: (e: unknown) => void) => (sob = f) },
        () => [{ id: "v1", room: "living" }, { id: "v2", room: "bedroom-1" }], 0, () => tekushchee, (v: { room: string }) => v.room,
        { parent: { postMessage: (m: unknown) => poslano.push(m) } }, { origin: "https://x" });
      sob({ detail: { shots, stateId } });
      return poslano;
    };
    expect(slushatel([{ vid: "v2" }], "s1", "s9")).toEqual([{ type: "foto-gotovo", komnata: "bedroom-1" }]);   // снимали другую комнату — не текущую
    expect(slushatel([{ vid: "v1" }], "s1", "s1")).toEqual([{ type: "foto-gotovo", komnata: "living" }]);
    expect(slushatel([{ vid: "v1" }], "s1", "s2")).toEqual([]);                                              // комнату правили, пока шёл рендер
    expect(c.skript).toContain("if (PROD && e.data.type === 'foto-gotovo') return fotoGotovo(e.data.komnata);");
  });

  it("один снимок: заказ один, готовое фото открывается и ложится во «Фото»; отказ службы показан её словами", async () => {
    const x = obolochkaFoto({ otvety: [{ job: "j1" }, { status: "running", percent: 40 }, { status: "done", frames: [{ url: "/f/C1.jpg" }] }] });
    x.api.zakazat("living", { v: 1 });
    await x.dalshe();
    expect(x.zakazy).toEqual(["/api/render/cycles", "/api/job?id=j1", "/api/job?id=j1"]);
    expect(x.pokazano).toEqual(["/f/C1.jpg"]);
    expect(x.D.vidy!.foto).toEqual([{ komnata: "living", src: "/f/C1.jpg" }]);
    expect(x.$("snimok").textContent).toBe("gotovofoto");
    const y = obolochkaFoto({ otvety: [{ code: "render_rate", error: "Слишком много заказов" }] });
    y.api.zakazat("living", { v: 1 });
    await y.dalshe();
    expect([y.$("snimok").textContent, y.zakazy.length]).toEqual(["Слишком много заказов", 1]);
    const z = obolochkaFoto();
    z.api.zakazat("living", null);
    expect([z.$("snimok").textContent, z.zakazy.length]).toEqual(["nesnyalos", 0]);
  });

  it("страница 3D: камера — из кадра в формате службы; перестановка и замена меняют подпись комнаты; без товара — не снять", () => {
    const kam = kusok(c.vid, "function kameraEkrana()", "window.pokazKamera");
    const m = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 3, 1.52, 4, 1];
    const kadr = { cam: { matrixWorld: { elements: m }, getEffectiveFOV: () => 72, view: { enabled: true, offsetY: -0.08, fullHeight: 1 } }, el: { isConnected: true, clientWidth: 375, clientHeight: 530 } };
    expect(new Function("kadr", `${kam}\nreturn kameraEkrana();`)(kadr)).toEqual({ pos: [3, 1.52, 4], dir: [-0, -0, -1], up: [0, 1, 0], vfov: 72, w: 375, h: 530, off_y: -0.08 });
    const sost = kusok(c.vid, "function podpis()", "function zapomnit()");
    const run = (items: unknown[]) => new Function("items", "skuOf", `${sost}\nreturn [podpis(), mozhnoSnyat()];`)(items, (i: { sku?: unknown }) => i.sku) as [string, boolean];
    const divan = { role: "диван", x: 10, y: 20, rot: 0, sku: { sid: "a" } };
    expect(run([divan])[0]).not.toBe(run([{ ...divan, x: 60 }])[0]);
    expect(run([divan])[0]).not.toBe(run([{ ...divan, sku: { sid: "b" } }])[0]);
    expect(run([divan, { role: "ковёр", x: 0, y: 0, sku: {} }])[1]).toBe(true);
    expect(run([divan, { role: "ванна", x: 0, y: 0, sku: { name: "ванна" } }])[1]).toBe(false);
  });

  it("подписи есть на обоих языках, в английских нет русских букв", () => {
    expect(Object.keys(slovar.en).sort()).toEqual(Object.keys(slovar.ru).sort());
    for (const [k, v] of Object.entries(slovar.en)) expect(v, k).not.toMatch(/[А-Яа-яЁё]/);
  });

  it("каждая подпись, которую просит скрипт, есть в словаре", () => {
    const nuzhny = [...c.skript.matchAll(/\bt\('(\w+)'\)/g)].map((m) => m[1]!);
    expect(nuzhny.length).toBeGreaterThan(10);
    for (const k of [...nuzhny, "foto", "interyer", "plan", "tur", "items", "fin", "pol", "steny"]) expect(slovar.ru, k).toHaveProperty(k);
  });

  it("оболочка: каждый элемент, который ищет скрипт, есть в разметке; сам скрипт разбирается", () => {
    const html = obolochka(c);
    for (const [, id] of c.skript.matchAll(/\$\('([\w-]+)'\)/g)) expect(html, id).toContain(`id="${id}"`);
    expect(() => new Function(c.skript)).not.toThrow();
    expect(() => new Function(c.vid)).not.toThrow();
    expect(html.split("</script>").length - 1).toBe(3);   // словарь, сторож чёрного экрана (Z114, STRAZH), сама оболочка
  });

  it("прямая ссылка на старый тур ведёт в новый дизайн; внутри оболочки и со служебными параметрами — нет", () => {
    const kod = vstavitVid("<html><head></head><body></body></html>", c).match(/<!--pokaz-g--><script>([\s\S]*?)<\/script>/)![1]!;
    const kuda = (adres: string, vRamke = false): string => {
      let ushli = "";
      const u = new URL(adres);
      const win: { parent?: unknown } = {};
      win.parent = vRamke ? {} : win;
      new Function("window", "location", kod)(win, { search: u.search, href: u.href, replace: (x: string) => (ushli = x) });
      return ushli;
    };
    const t = "https://x.test/test/try-pokaz/t/?p=e089-e55ec1fa";
    expect(kuda(t)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat");
    expect(kuda(`${t}&lang=en`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&lang=en");
    expect(kuda(`${t}&lang=ru`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&lang=ru");
    // ссылка владельца с `live=force` (TG 5683: кнопка «Посмотреть в 3D» открывала старый тур) — тоже в новый дизайн, параметр едет с ней
    expect(kuda(`${t}&lang=ru&live=force`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&lang=ru&live=force");
    expect(kuda(`${t}&live=0`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&live=0");
    expect(kuda(`${t}&live=chto-to`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat");        // чужое значение не переносим
    expect(kuda(`${t}&live=force&vid=tur`)).toBe("");                                                // служебный рядом — страница остаётся как есть
    expect(kuda(`${t}&constructor=1`)).toBe("");                                                      // имя из прототипа — не сквозное
    expect(kuda(t, true)).toBe("");
    expect(kuda(`${t}&embed=1`)).toBe("");
    expect(kuda(`${t}&staryj=1`)).toBe("");
  });

  it("боевой тур: «Перейти к планировке» не открывает старую вкладку внутри рамки, а уводит оболочку на «План»", () => {
    let nazhali: ((e: unknown) => void) | undefined;
    const poslano: unknown[] = [];
    const doc = { documentElement: { classList: { add: () => {}, toggle: () => {} } }, addEventListener: (t: string, f: (e: unknown) => void) => { if (t === "click") nazhali ??= f; } };
    const win = { __POKAZ: { q: "lang=ru" }, parent: { postMessage: (m: unknown) => poslano.push(m) } };
    try { new Function("window", "document", "location", "addEventListener", "setInterval", c.vid)(win, doc, { origin: "x", search: "" }, () => {}, () => 0); } catch { /* дальше скрипту нужна вся страница */ }
    let ostanovil = 0;
    const knopka = (est: boolean) => ({ target: { closest: () => (est ? {} : null) }, preventDefault: () => {}, stopPropagation: () => { ostanovil += 1; } });
    nazhali!(knopka(false));
    expect(poslano).toEqual([]);
    nazhali!(knopka(true));
    expect(poslano).toEqual([{ type: "staryj", plan: true }]);
    expect(ostanovil).toBe(1);
  });

  it("прогулка: подпись «сюда можно тапнуть» не выходит за край кадра — у края сдвигается внутрь", () => {
    const nachalo = c.vid.indexOf("function sdvigPodpisi(");
    const sdvig = new Function(`${c.vid.slice(nachalo, c.vid.indexOf("\n", nachalo))}\nreturn sdvigPodpisi;`)() as (x: number, w: number, ot: number, do_: number) => number;
    for (const x of [10, 60, 188, 320, 365]) {
      const levo = x - 71 + sdvig(x, 142, 0, 375);
      expect(levo, `x=${x}`).toBeGreaterThanOrEqual(8);
      expect(levo + 142, `x=${x}`).toBeLessThanOrEqual(367);
    }
    expect(sdvig(188, 142, 0, 375)).toBe(0);   // посередине подпись стоит над точкой, как была
    expect(c.vid).toContain("marginLeft = sdvigPodpisi(");
  });

  it("план: подсказка «Перетащите предмет…» гаснет через 4 с или после первого касания — не закрывает подпись комнаты (телефон)", () => {
    expect(c.css).toMatch(/\.podskrasst\{[^}]*animation:podskgasnet \.4s 3\.6s forwards/);
    expect(c.vid).toContain("window.parent.postMessage({type: 'plan-kasanie'}, location.origin)");
    expect(c.vid).toContain("pravka = nado; tyanu = null; kasalsya = false;");      // каждое включение правки — касание считается заново
    expect(c.skript).toContain("$('rasstpodsk').hidden = !(pokaz && Pl.pravka && Pl.podsk);");
    expect(c.skript).toContain("if (e.data.type === 'plan-kasanie') { Pl.podsk = false; planUi(); return; }");
    expect(c.skript).toContain("Pl.pravka = !Pl.pravka; Pl.podsk = true; planUi();");   // «Изменить расстановку» снова — подсказка снова
  });

  it("вкладка: ссылка без вкладки — всегда «Фото»; вкладку пишем в адрес только при переключении, обновление остаётся на ней (TG 5728/5716)", () => {
    const a = c.skript.indexOf("const VKLADKI = ["), kod1 = c.skript.slice(a, c.skript.indexOf("\n", c.skript.indexOf("function nachalnaya(")) + 1);
    const b = c.skript.indexOf("function adresVkladki() {"), kod2 = c.skript.slice(b, c.skript.indexOf("\n}\n", b) + 3);
    const otkryt = (adres: string, src1 = kod1) => {
      const u = new URL(adres), zapisi: string[] = [];
      const S: { tab: string; zapisano?: string } = { tab: "" };
      const api = new Function("q", "S", "URL", "location", "history", `${src1}\n${kod2}\nS.tab = nachalnaya();\nreturn {draw: adresVkladki, nachalnaya};`)(
        u.searchParams, S, URL, { href: u.href }, { replaceState: (_a: unknown, _b: string, x: URL) => zapisi.push(String(x)) }) as { draw(): void };
      return { S, zapisi, draw: api.draw, adres: u };
    };
    for (const bez of ["https://x.test/try/", "https://x.test/try/?lang=ru", "https://x.test/try/?ru=&lang=ru", "https://x.test/try/?vkladka=kakaya-to", "https://x.test/try/?vid=foo"]) expect(otkryt(bez).S.tab).toBe("foto");
    expect(otkryt("https://x.test/try/?quiz=1").S.tab).toBe("interyer");                 // ссылка покупателя — сразу 3D, где идёт опрос (TG 7706)
    expect(otkryt("https://x.test/try/?vkladka=plan").S.tab).toBe("plan");
    expect(otkryt("https://x.test/try/?vid=tur").S.tab).toBe("tur");                      // прежние ссылки с ?vid= живы
    expect(otkryt("https://x.test/try/?vid=tur&vkladka=interyer").S.tab).toBe("interyer");  // новое важнее
    // открыли без вкладки: адрес не трогаем, пока не переключили
    const o = otkryt("https://x.test/try/?lang=ru");
    o.draw(); o.draw();
    expect(o.zapisi).toEqual([]);
    o.S.tab = "plan"; o.draw(); o.draw();                                                  // переключили; второй draw — та же вкладка
    expect(o.zapisi).toEqual(["https://x.test/try/?lang=ru&vkladka=plan"]);
    o.S.tab = "interyer"; o.draw();
    expect(o.zapisi.at(-1)).toBe("https://x.test/try/?lang=ru&vkladka=interyer");
    // обновили страницу: адрес с вкладкой открывает ту же; без неё — снова «Фото»
    expect(otkryt(o.zapisi.at(-1)!).S.tab).toBe("interyer");
    expect(otkryt("https://x.test/try/?lang=ru").S.tab).toBe("foto");
    const stary = otkryt("https://x.test/try/?vid=plan"); stary.draw(); stary.S.tab = "foto"; stary.draw();
    expect(stary.zapisi).toEqual(["https://x.test/try/?vkladka=foto"]);                    // ?vid= заменён, чтобы не спорил с новой вкладкой
    // мутации: по умолчанию «Интерьер» (как было); адрес пишется при открытии
    expect(otkryt("https://x.test/try/", kod1.replace("v : q.has('quiz') ? 'interyer' : 'foto'", "v : 'interyer'")).S.tab).toBe("interyer");
    expect(c.skript).toContain("p.set('vid', !S.tab || S.tab === 'foto' ? 'interyer' : S.tab);");   // «foto» — не вид тура
    expect(c.skript).toMatch(/function draw\(\) \{\n  const r = room\(\)[^\n]*\n  adresVkladki\(\);/);
  });

  it("прогулка: при открытом списке замены подсказка и «Развернуться» не рисуются поверх него", () => {
    expect(c.vid).toContain("list.classList.contains('open')");
    expect(c.vid).toContain("if (!est || zakryt || sverhu) razvorot(false);");
    expect(c.vid).toContain("var vidno = est && !zakryt && !sverhu && !ponyal && VW.sel == null;");
  });

  it("прогулка: на «3D вид» сверху подсказки нет — туда передаётся тот же признак, что прячет землю", () => {
    expect(c.vid).toContain("progulka(top);");
  });

  it("EN: список замены тоже даёт ссылку в магазин — маска названий её не обнуляет; на RU функция не трогается", () => {
    const stroka = c.vid.split("\n").find((s) => s.includes("window.itemUrl = function"))!;
    const zapusk = (en: boolean) => {
      const okno = { itemUrl: (_p: { url?: string }) => "" };
      new Function("PO_EN", "window", stroka)(en, okno);
      return okno.itemUrl({ url: "https://xf.gdeslon.ru/x" });
    };
    expect(zapusk(true)).toBe("https://xf.gdeslon.ru/x");
    expect(zapusk(false)).toBe("");
  });

  it("EN: ссылка в списке замены подписана «To the shop», как остальные кнопки, а не «To shop» словаря страницы", () => {
    const stroka = c.vid.split("\n").find((s) => s.includes("function kakKnopki("))!;
    const ssylki = [{ textContent: "To shop" }, { textContent: "Replace" }];
    (new Function("document", `${stroka}\nreturn kakKnopki;`)({ querySelectorAll: () => ssylki }) as () => void)();
    expect(c.vid).toContain("new window.MutationObserver(kakKnopki)");
    expect(ssylki.map((a) => a.textContent)).toEqual(["To the shop", "Replace"]);
  });

  it("боевой тур на EN: «To the shop» ведёт в магазин — в колонке и в карточке предмета; название магазина не пишем (TG 3472)", () => {
    type El = { tag: string; a: Record<string, string>; k: (El | null)[] };
    const el = (tag: string, a: Record<string, string> = {}, ...k: (El | null)[]): El => ({ tag, a, k });
    const vse = (e: El | null): El[] => (e ? [e, ...e.k.flatMap(vse)] : []);
    const funkciya = c.skript.slice(c.skript.indexOf("function itemRow("), c.skript.indexOf("\n}\n", c.skript.indexOf("function itemRow(")) + 3);
    const cenaBlok = c.skript.slice(c.skript.indexOf("// CENA START"), c.skript.indexOf("// CENA END"));
    const kod = `${c.skript.split("\n").find((l) => l.startsWith("const hideShops ="))}\n${cenaBlok}\n${funkciya}\nreturn itemRow;`;
    const itemRow = new Function("PROD", "S", "K", "el", "t", "L", "swatches", kod)(
      {}, { lang: "en" }, { bez_magazinov_en: true }, el, (k: string) => slovar.en[k], (x: Record<string, string>, k: string) => x[k], () => null,
    ) as (x: object) => El;
    const uzly = vse(itemRow({ name: "Bed", tip: "bed", shop: "divan.ru", url: "https://shop.example/bed", sht: 1 }));
    expect(uzly.find((u) => u.a.class === "go")!.a).toMatchObject({ href: "https://shop.example/bed", text: "To the shop ↗" });
    expect(uzly.map((u) => u.a.text).join(" ")).not.toContain("divan.ru");

    type Knopka = { textContent?: string; hidden?: boolean };
    let knopka: Knopka | null = null;
    const karta = { querySelector: () => knopka, appendChild: (b: Knopka) => { knopka = b; }, parentNode: {} };
    const tiki: (() => void)[] = [];
    const poslano: { type: string; d?: { komnaty: { predmety: unknown[] }[] } }[] = [];
    let url = "https://shop.example/bed";
    const variant = { items: [{ role: "кровать 1", sku: { msid: "1", name: "Bed", price: 100, shop: "divan.ru", url } }] };
    const doc = { documentElement: { classList: { add: () => {}, toggle: () => {} } }, addEventListener: () => {}, createElement: () => ({ hidden: false }), querySelector: (s: string) => (s === ".vcard" ? karta : null),
      getElementById: (id: string) => (id === "shot" ? { classList: { contains: () => true } } : null), baseURI: "http://x/" };
    const win = { __POKAZ: { q: "lang=en" }, parent: { postMessage: (m: (typeof poslano)[number]) => poslano.push(m) }, __trText: () => "bed",
      __vidyKvartiry: { has: () => true, state: () => ({ open: false }), close: () => {}, open: () => {} } };
    const stranica = { window: win, document: doc, location: { origin: "x", search: "" }, addEventListener: () => {}, setInterval: (f: () => void) => tiki.push(f), requestAnimationFrame: () => 0, LANG: "en",
      MASK: () => ({ hideShops: true }), allVariants: () => [variant], sceneModule: () => new Promise(() => {}), rtMeshes: () => new Promise(() => {}), roomIdOf: () => "bedroom-1", vwOpenVariant: () => {}, vwMode: () => {},
      vwItemAt: () => ({}), skuOf: () => ({ url }), D: { apartment_rooms: [{ id: "bedroom-1", kind: "bedroom", area_m2: 12 }] }, items: [], cur: -1, baseRole: (r: string) => r.replace(/\s+\d+$/, ""),
      itemName: (s: { name: string }) => s.name, toCard: (n: number) => n, VW: { sel: 0 } };
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    tiki.forEach((f) => f());
    expect(poslano.find((m) => m.type === "dannye")!.d!.komnaty[0]!.predmety[0]).toMatchObject({ url: "https://shop.example/bed", shop: "" });
    expect(knopka).toMatchObject({ textContent: "To the shop ↗", hidden: false });
    url = ""; tiki.forEach((f) => f());
    expect(knopka!.hidden).toBe(true);
  });

  it("боевой тур на EN: тип товара в колонке переведён; выделение предмета оболочка узнаёт и при появлении, и при снятии", () => {
    type Soob = { type: string; open?: boolean; d?: { komnaty: { predmety: unknown[] }[] } };
    const poslano: Soob[] = [];
    let tik: (() => void) | undefined;
    const variant = { items: [{ role: "кровать 1", sku: { msid: "1", name: "Bed", price: 100 } }] };
    const doc = { documentElement: { classList: { add: () => {}, toggle: () => {} } }, addEventListener: () => {}, getElementById: (id: string) => (id === "shot" ? { classList: { contains: () => true } } : null), querySelector: () => null, baseURI: "http://x/" };
    const win = { __POKAZ: { q: "lang=en" }, parent: { postMessage: (m: Soob) => poslano.push(m) }, __trText: (t: string) => (t === "кровать" ? "bed" : ""),
      __vidyKvartiry: { has: () => true, state: () => ({ open: false }), close: () => {}, open: () => {} } };
    const stranica = { window: win, document: doc, location: { origin: "x", search: "" }, addEventListener: () => {}, setInterval: (f: () => void) => (tik = f), requestAnimationFrame: () => 0, LANG: "en",
      allVariants: () => [variant], sceneModule: () => new Promise(() => {}), rtMeshes: () => new Promise(() => {}), roomIdOf: () => "bedroom-1", vwOpenVariant: () => {}, vwMode: () => {}, vwItemAt: () => null, D: { apartment_rooms: [{ id: "bedroom-1", kind: "bedroom", titleEn: "Bedroom" }] },
      items: [], cur: -1, baseRole: (r: string) => r.replace(/\s+\d+$/, ""), itemName: (s: { name: string }) => s.name, toCard: (n: number) => n, VW: { sel: null as number | null } };
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    tik!();
    const dannye = poslano.find((m) => m.type === "dannye")!.d!;
    expect(dannye.komnaty[0]!.predmety[0]).toMatchObject({ tip: "кровать", tip_en: "bed" });
    stranica.VW.sel = 0; tik!();
    stranica.VW.sel = null; tik!();
    expect(poslano.filter((m) => m.type === "vydelen").map((m) => m.open)).toEqual([true, false]);
    for (const sel of [".pokaz-vid #vOtherTop", ".pokaz-vid .tr-src2 > .s"]) expect(c.vidCss, sel).toContain(sel);
  });

  it("ссылка покупателя: площадь и название на чертеже не правятся; агенту с ключом — как было (TG 3410)", () => {
    const zapusk = (search: string) => {
      const prav = () => "правка";
      const slushayu: Record<string, (e: unknown) => void> = {};
      let tolko = false;
      const win = { __POKAZ: { q: `lang=ru&${search.slice(1)}` }, parent: { postMessage: () => {} }, areaEdit: prav, areaBind: prav,
        areaLine: () => ({ t: "~12 м² ✎", a: { fill: "#B4531C", "data-area": "living-1", role: "button", tabindex: "0", style: "cursor:pointer" } }) };
      const stranica = { window: win, document: { documentElement: { classList: { add: () => {}, toggle: (_: string, v: boolean) => { tolko = v; } } }, addEventListener: () => {}, getElementById: () => null }, location: { origin: "x", search },
        addEventListener: (imya: string, f: (e: unknown) => void) => { slushayu[imya] = f; }, setInterval: () => 0, requestAnimationFrame: () => 0 };
      new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
      slushayu.message!({ origin: "x", source: win.parent, data: { type: "vid", vid: "plan", komnata: "living-1" } });
      return { ...win, tolkoSmotret: () => tolko };
    };
    const pokupatel = zapusk("?quiz=1");
    expect([pokupatel.tolkoSmotret(), zapusk(`?k=${"b".repeat(22)}`).tolkoSmotret()]).toEqual([true, false]);
    expect(pokupatel.areaLine()).toEqual({ t: "~12 м²", a: { fill: "#B4531C", "text-decoration": "none" } });
    expect([pokupatel.areaBind(), pokupatel.areaEdit()]).toEqual([undefined, undefined]);
    const agent = zapusk(`?k=${"a".repeat(22)}`);
    expect([agent.areaLine().t, agent.areaBind(), agent.areaEdit()]).toEqual(["~12 м² ✎", "правка", "правка"]);
  });

  it("боевой тур: комната без 3D подписана понятно, цена есть в карточке предмета и без ценников (телефон)", () => {
    const ceny: number[] = [];
    const win = { __POKAZ: { q: "lang=ru" }, parent: { postMessage: () => {} },
      outcomeTxt: (id: string) => (id === "living-1" ? "не разобрана" : "нет входа"),
      vwRotPlace: (...a: unknown[]) => { ceny.push(a[7] as number); return null; } };
    const stranica = { window: win, document: { documentElement: { classList: { add: () => {}, toggle: () => {} } }, addEventListener: () => {} }, location: { origin: "x", search: "" },
      addEventListener: () => {}, setInterval: () => 0, requestAnimationFrame: () => 0, LANG: "ru", unreadShort: () => "не разобрана", unreadTxt: () => "Не удалось разобрать эту комнату на плане",
      vwItemAt: () => ({}), skuOf: () => ({ price: 17990 }), VW: { sel: 0 } };
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    expect(win.outcomeTxt("living-1")).toBe("в 3D без мебели");
    expect(win.outcomeTxt("hall-1")).toBe("нет входа");
    win.vwRotPlace(null, null, 4, [], [], null, null, 0);
    win.vwRotPlace(null, null, 4, [], [], null, null, 5);
    expect(ceny).toEqual([17990, 5]);
  });

  it("«Планировка»: галочка мебели и «Изменить расстановку» — кнопки оболочки на обоих языках, а правила места — общие со страницей /demo (TG 5699)", () => {
    for (const k of ["mebel", "rasst", "gotovo", "rasstpodsk"]) {
      expect(slovar.ru[k], `ru ${k}`).toBeTruthy();
      expect(slovar.en[k], `en ${k}`).toBeTruthy();
    }
    expect(c.telo).toContain('id="mebelgalka"');
    expect(c.telo).toContain('id="rasst"');
    expect(c.skript).toContain("type: 'plan-mebel'");
    expect(c.skript).toContain("'plan-sostav'");
    expect(c.vidCss).toMatch(/pokaz-bez-mebeli \[data-tr-furn\]/);
    for (const f of ["rsMove", "rsRotateTo", "rsRotate90", "rsSnapAngle"]) {
      expect(c.vid, `слой зовёт ${f} из страницы`).toContain(`${f}(`);
      expect(c.vid, `свой ${f} в слое — дубль правил`).not.toMatch(new RegExp(`function ${f}\\b|const ${f}\\b`));
    }
  });

  it("«Планировка»: сообщение оболочки снимает/возвращает мебель на чертеже; в правку заходит только на «Планировке» и с мебелью", () => {
    const klassy: Record<string, boolean> = {};
    let slushat: (e: object) => void = () => {};
    const d3 = {};
    const win = { __POKAZ: { q: "" }, parent: d3, postMessage: () => {} };
    const stranica = { window: win, document: { documentElement: { classList: { add: () => {}, toggle: (k: string, v: boolean) => (klassy[k] = v) } }, addEventListener: () => {}, getElementById: () => null, querySelector: () => null, querySelectorAll: () => [] },
      location: { origin: "x", search: "" }, addEventListener: (t: string, f: (e: object) => void) => { if (t === "message") slushat = f; }, setInterval: () => 0, requestAnimationFrame: () => 0, LANG: "ru" };
    Object.assign(win, { parent: d3 });
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    slushat({ origin: "x", source: d3, data: { type: "plan-mebel", mebel: false, pravka: true } });
    expect(klassy["pokaz-bez-mebeli"]).toBe(true);
    expect(klassy["pokaz-pravka"] ?? false).toBe(false);          // мебели нет — править нечего
    slushat({ origin: "x", source: d3, data: { type: "plan-mebel", mebel: true, pravka: false } });
    expect(klassy["pokaz-bez-mebeli"]).toBe(false);
  });

  it("«Планировка»: значок плана ↔ предмет комнаты — см от угла комнаты, поворот против часовой; Г-образная комната не пускает предмет в вырез", () => {
    const stroka = (s: string) => c.vid.split("\n").find((l) => l.startsWith(`  function ${s}(`))!;
    const a = c.vid.indexOf("  function prVKomnate("), blok = c.vid.slice(a, c.vid.indexOf("\n  }\n", a) + 5);
    const kod = [stroka("prPredmet"), blok].join("\n");
    const vPoly = (p: [number, number], poly: [number, number][]) => {
      let v = false;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const [xi, yi] = poly[i]!, [xj, yj] = poly[j]!;
        if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) v = !v;
      }
      return v;
    };
    const api = new Function("trInPoly", `${kod}\nreturn {prPredmet, prVKomnate};`)(vPoly) as {
      prPredmet: (f: object, r: object) => { x: number; y: number; rot: number; w: number; d: number; role: string };
      prVKomnate: (r: object, p: object) => boolean;
    };
    const r = { x: 1, y: 2, w: 4, d: 3 };
    const p = api.prPredmet({ c: [1.58, 4.65], rot: 270, w: 0.9, d: 2, type: "диван" }, r);
    expect([Math.round(p.x), Math.round(p.y), p.rot, Math.round(p.w), Math.round(p.d), p.role]).toEqual([58, 265, 90, 90, 200, "диван"]);
    expect(api.prPredmet({ c: [2, 3], rot: 0, w: 1, d: 1, type: "ковёр", flat: true }, r).role).toBe("ковёр");
    const g = { x: 0, y: 0, w: 4, d: 4, poly: [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]] };   // Г: правый нижний угол срезан
    expect(api.prVKomnate(g, { x: 100, y: 100, rot: 0, w: 100, d: 100 })).toBe(true);
    expect(api.prVKomnate(g, { x: 300, y: 300, rot: 0, w: 100, d: 100 })).toBe(false);
    expect(api.prVKomnate(g, { x: 150, y: 250, rot: 0, w: 100, d: 100 })).toBe(true);
    expect(api.prVKomnate(g, { x: 220, y: 150, rot: 0, w: 100, d: 120 })).toBe(false);   // одним углом заходит в вырез — нельзя
    expect(api.prVKomnate({ x: 0, y: 0, w: 4, d: 4 }, { x: 300, y: 300, rot: 0, w: 100, d: 100 })).toBe(true);   // без контура — только прямоугольник комнаты
  });

  // Куски модуля правки плана из слоя: стены, история «Назад/Вперёд», итог «Готово» (TG 5734/5736/5738/5740/5742)
  const pravkaKod = () => {
    const funk = (n: string) => { const a = c.vid.indexOf(`  function ${n}(`); return c.vid.slice(a, c.vid.indexOf("\n  }\n", a) + 5); };
    const nachalo = c.vid.indexOf("  var prStenyKesh");
    return [c.vid.slice(nachalo, c.vid.indexOf("  function prNapravl(")), funk("prVStene"), funk("prItogi"), funk("prKomId")].join("\n");
  };
  const stranicaPravki = (kod: string, stenyOdnoy: number[][][] = []) => {
    const poslano: { type: string; [k: string]: unknown }[] = [];
    const sostoyanie = { P: { trFurn: [] as object[], trWalls: stenyOdnoy.length ? [{ rings: stenyOdnoy }] : [] } };
    const rs = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
    const blok = rs.slice(rs.indexOf("// RASSTAVKA START"), rs.indexOf("// RASSTAVKA END"));
    const api = new Function("window", "location", "prPostavit", "prSohranit", "prRis", "prDannye", "prSvg",
      `${blok}\nvar vybran = null;\n${kod}\nreturn {prSteny, prVStene, prShag, prIdti, prItogi, prSnimok, set nach(v){prNach=v;}, get ist(){return prIst.length;}, get vybran(){return vybran;}};`)(
      { parent: { postMessage: (m: { type: string }) => poslano.push(m) } }, { origin: "x" },
      (f: { c: number[]; rot: number }, x: number, y: number, rot: number) => { f.c = [x, y]; f.rot = rot; }, () => {}, () => {}, () => sostoyanie.P, () => null,
    ) as {
      prSteny: (P: object, r: object) => number[][][][]; prVStene: (P: object, r: object, R: object, m: object, ad: object, lim: number) => { x: number; y: number } | null;
      prShag: (f: object, b: object) => void; prIdti: (d: number) => void; prItogi: () => void; prSnimok: (f: object) => { c: number[]; rot: number }; nach: Map<object, object>; ist: number;
    };
    return { api, poslano, P: sostoyanie.P };
  };

  it("план: предмет не заходит в стену — ближайшее место вне стены не дальше 30 см, иначе отказ; стены берутся из чертежа (TG 5734)", () => {
    const stena = [[[0.9, 1.9], [1.1, 1.9], [1.1, 7], [0.9, 7]]];            // левая стена комнаты (x 1 м): толщина 20 см по оси
    const r = { id: "bed", x: 1, y: 2, w: 3.62, d: 4.78 }, R = { w: 362, d: 478 };
    const proverit = (kod: string) => {
      const { api, P } = stranicaPravki(kod, stena);
      const ad = { x: 40, y: 200, rot: 0, w: 100, d: 200, role: "кровать" };
      return { vStene: api.prVStene(P, r, R, { x: 40, y: 200, rot: 0 }, ad, 30), daleko: api.prVStene(P, r, R, { x: 5, y: 200, rot: 0 }, ad, 30), steny: api.prSteny(P, r).length };
    };
    const v = proverit(pravkaKod());
    expect(v.steny).toBe(1);
    expect(v.vStene!.x).toBeCloseTo(60, 0); expect([v.vStene!.y, (v.vStene as { rot?: number }).rot]).toEqual([200, 0]);                        // лежала на стене (край −10) — встала вплотную (край 10)
    expect(v.daleko).toBeNull();                                                // в самой стене — не двигаем, отказ
    expect(proverit(pravkaKod().replace("> lim", "> 9999")).daleko).not.toBeNull();   // мутация: потолок смещения снят — тест это видит
  });

  it("план: «Назад» и «Вперёд» — перенос, поворот и автопочинка по одному шагу; новое действие после «Назад» стирает «Вперёд» (TG 5740)", () => {
    const проверка = (kod: string) => {
      const { api, poslano } = stranicaPravki(kod);
      const f = { c: [1, 1], rot: 0, rsK: 0 };
      const шаг = (c: number[], rot: number) => { const bylo = api.prSnimok(f); f.c = c; f.rot = rot; api.prShag(f, bylo); };
      шаг([2, 1], 0); шаг([2, 1], 90); шаг([2, 1], 90);                            // третий шаг ничего не менял — шагом не считается
      const флаги = () => { const m = poslano.filter((x) => x.type === "plan-istoriya").pop()!; return [m.nazad, m.vpered]; };
      const было = [api.ist, флаги()];
      api.prIdti(-1); const поворотОтменён = [f.c.join(), f.rot];
      api.prIdti(-1); const переносОтменён = [f.c.join(), f.rot, флаги()];
      api.prIdti(-1); const некуда = [f.c.join(), f.rot];
      api.prIdti(1); api.prIdti(1); const вернули = [f.c.join(), f.rot, флаги()];
      api.prIdti(-1); шаг([5, 5], 0);                                              // новое действие после «Назад»
      return { было, поворотОтменён, переносОтменён, некуда, вернули, после: [api.ist, флаги()] };
    };
    const v = проверка(pravkaKod());
    expect(v.было).toEqual([2, [true, false]]);
    expect(v.поворотОтменён).toEqual(["2,1", 0]);
    expect(v.переносОтменён).toEqual(["1,1", 0, [false, true]]);                  // назад больше некуда — кнопка неактивна
    expect(v.некуда).toEqual(["1,1", 0]);
    expect(v.вернули).toEqual(["2,1", 90, [true, false]]);                       // вперёд больше некуда
    expect(v.после).toEqual([2, [true, false]]);                                  // «Вперёд» стёрто: шаги 1 и новый
    expect(проверка(pravkaKod().replace("prIst.length = prIstN;", "")).после[0]).toBe(3);   // мутация: «Вперёд» не стирается — старые шаги остаются
  });

  it("план: «Готово» с правками — итог для оболочки: сколько предметов изменено и в какой комнате больше всего; без правок — тишина (TG 5742)", () => {
    const проверка = (kod: string, менять: number[]) => {
      const { api, poslano, P } = stranicaPravki(kod);
      const вещи = ([["a:kitchen", [1, 1]], ["a:bed", [1, 2]], ["a:bed", [2, 2]], ["a:bed", [3, 2]]] as [string, number[]][]).map(([kom, c]) => ({ kom, c, rot: 0, rsK: 0 }));
      P.trFurn.push(...вещи);
      api.nach = new Map(вещи.map((f) => [f, api.prSnimok(f)]));
      for (const i of менять) { const f = вещи[i]!; f.c = [f.c[0]! + 0.5, f.c[1]!]; }
      api.prItogi();
      return poslano.filter((m) => m.type === "plan-gotovo");
    };
    expect(проверка(pravkaKod(), [])).toEqual([]);
    const m = проверка(pravkaKod(), [0, 1, 2]);                                    // кухня 1, спальня 2 — выбирается спальня
    expect(m).toHaveLength(1);
    expect([m[0]!.komnata, m[0]!.vsego, m[0]!.kol]).toEqual(["bed", 3, { kitchen: 1, bed: 2 }]);
    expect(проверка(pravkaKod().replace("kol[id] > kol[luchshaya]", "kol[id] < kol[luchshaya]"), [0, 1, 2])[0]!.komnata).toBe("kitchen");   // мутация: выбрана не та комната
  });

  it("план: слой чинит порядок, когда фокус снят; направляющая и кнопки есть в оболочке на обоих языках (TG 5736/5738/5740/5742)", () => {
    expect(c.vid).toContain("if (prev && prev !== f) prPochinit(prev)");
    expect(c.vid).toContain("rsTidy(ad, prSosedi(P, f, r), prSteny(P, r), R)");
    expect(c.vid).toContain("data-pokaz-guide");
    for (const id of ['id="nazad"', 'id="vpered"', 'id="izmtost"', 'id="izm3d"']) expect(obolochka(c)).toContain(id);
    for (const k of ["nazad", "vpered", "izm", "izm3d"]) for (const l of ["ru", "en"] as const) expect((JSON.parse(c.i18n) as Record<string, Record<string, string>>)[l]![k], `${l}.${k}`).toBeTruthy();
    expect(c.skript).toContain("setTimeout(() => { $('izmtost').hidden = true; }, 2500)");
  });

  it("план: кнопки внизу — «Комната», «Стиль», «Показывать мебель», «Изменить расстановку» (TG 5759)", () => {
    const poryadok = (telo: string) => ['id="room"', 'id="style"', 'id="mebel"', 'id="rasst"'].map((s) => telo.indexOf(s));
    const a = poryadok(c.telo);
    expect(a.every((v) => v > 0)).toBe(true);
    const poPorjadku = (v: number[]) => [...v].sort((x, y) => x - y).join() === v.join();
    expect(poPorjadku(a)).toBe(true);
    expect(poPorjadku(poryadok(c.telo.replace('id="room"', 'id="x"') + 'id="room"'))).toBe(false);   // мутация: «Комната» уехала в конец — тест это видит
  });

  it("ветка «классифайды»: та же оболочка из той же сборки, отличается ТОЛЬКО строкой признака с исключениями; без риелтора (TG 5777/5778/5782)", () => {
    const osnova = obolochka(c), vetka = obolochka(c, undefined, "klassifajdy");
    const stroka = vetka.split("\n").filter((l) => l.includes("window.POKAZ_VETKA="));
    expect(stroka).toHaveLength(1);
    const priznak = stroka[0]!.slice(stroka[0]!.indexOf("window.POKAZ_VETKA=") + "window.POKAZ_VETKA=".length, -";</script>".length);
    expect(JSON.parse(priznak)).toEqual({ imya: "klassifajdy", isklyucheniya: { bez_rieltora: true, dannye_iz: "/test/try-pokaz/" } });
    expect(vetka.replace(`${stroka[0]!}\n`, "")).toBe(osnova);                 // md5 основной и ветки расходятся только на эту строку
    expect(osnova).not.toContain("POKAZ_VETKA=");
    expect(() => obolochka(c, undefined, "net-takoj")).toThrow();
    // каждое исключение из списка ветки обязано иметь правило: класс vk-<имя> на <html> ставит скрипт, прячет/меняет — стиль
    expect(c.skript).toContain("classList.add('vk-' + k.replace(/_/g, '-'))");
    for (const isk of new Set(Object.values(c.vetki!).flatMap((v) => Object.entries(v).filter(([, z]) => z === true).map(([k]) => k)))) expect(c.css, isk).toContain(`.vk-${isk.replace(/_/g, "-")}`);
    expect(c.css).toMatch(/\.vk-bez-rieltora \.face,\.vk-bez-rieltora \.card\{display:none!important\}/);
    expect(JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-sloy.json", "utf8")).vetki).toEqual(c.vetki);   // слой боевого тура знает ветки тоже
  });

  it("ветка «классифайды»: данные, тур и снимки — из папки основной (<base> на абсолютный путь), своей папке только index.html; обновляется автоматом (TG 5778)", () => {
    const vetka = obolochka(c, undefined, "klassifajdy"), osnova = obolochka(c);
    const golova = (s: string) => s.slice(0, s.indexOf("</head>"));
    expect(golova(vetka)).toContain('<base href="/test/try-pokaz/">');                 // fetch('pokaz.json'), картинки и т/ идут в /test/try-pokaz/
    expect(osnova).not.toContain("<base");
    expect(vetka.indexOf("<base")).toBeLessThan(vetka.indexOf("<style>"));              // раньше любого адреса страницы
    expect(c.skript).toContain("new URL('t/', document.baseURI)");                     // рамка 3D — тоже по <base>, а не по адресу страницы
    expect(c.skript).not.toContain("new URL('t/', location.href)");
    expect(c.skript).toContain("rel('data', 'pokaz.json')");                           // данные — относительным адресом, значит по <base>
    for (const плохой of ["../x/", "http://x/", "test/x/", "/test/x"]) {
      expect(() => obolochka({ ...c, vetki: { x: { dannye_iz: плохой } } }, undefined, "x"), плохой).toThrow();
    }
    expect(obolochka({ ...c, vetki: { x: { bez_rieltora: true } } }, undefined, "x")).not.toContain("<base");   // мутация: нет dannye_iz — базы нет, и тест выше это бы увидел
  });

  it("предзагрузка: пока «Фото», рамка тура с «Интерьером» грузится в фоне невидимой; боевой тур, «экономия трафика», 2g и уже загруженная рамка — без неё (TG 5708)", () => {
    const i = c.skript.indexOf("let predT = 0"), kod = c.skript.slice(i, c.skript.indexOf("\n}\n", c.skript.indexOf("function predSoon()", i)) + 2);
    type Usl = { prod?: boolean; tab?: string; yaz?: string; conn?: unknown; gotovoFoto?: boolean; gl?: boolean; mertva?: boolean };
    const gon = (o: Usl, kodX = kod) => {
      const slushateli: (() => void)[] = [];
      let poteryan = 0;
      const fr = {
        dataset: { lang: o.yaz ?? "" } as Record<string, string>, hidden: true, src: "", klassy: [] as string[],
        classList: { add: (x: string) => { fr.klassy.push(x); }, remove: (x: string) => { fr.klassy = fr.klassy.filter((k) => k !== x); } },
        addEventListener: (_: string, fn: () => void) => { slushateli.push(fn); },
        contentDocument: { getElementById: () => ({ classList: { contains: (x: string) => x === "nolive" && !!o.mertva } }) },
      };
      const im = { complete: o.gotovoFoto ?? true, ozhidaet: false, getAttribute: () => "foto/x.jpg", addEventListener: () => { im.ozhidaet = true; } };
      const taimery: (() => void)[] = [];
      const doc = { createElement: () => ({ getContext: () => (o.gl === false ? null : { getExtension: () => ({ loseContext: () => { poteryan++; } }) }) }) };
      const f = new Function("PROD", "D", "S", "$", "navigator", "clearTimeout", "setTimeout", "src3d", "document", "PRED_VKL", `let gotovo = true, gz = {a: 1}, gzOt = 5; ${kodX}; return {predSoon, sost: () => ({gotovo, gz, gzOt})};`)(
        o.prod ?? false, {}, { tab: o.tab ?? "foto", lang: "ru" }, (id: string) => (id === "d3" ? fr : im), { connection: o.conn }, () => {}, (fn: () => void) => taimery.push(fn), () => "/t/?vid=interyer", doc, true) as { predSoon: () => void; sost: () => unknown };
      f.predSoon();
      const bylTaimer = taimery.length > 0;
      taimery.forEach((fn) => fn());
      return { bylTaimer, fr, im, sost: f.sost(), poteryan, taimery, slushateli, srabotal: () => { slushateli.forEach((fn) => fn()); taimery.slice(1).forEach((fn) => fn()); } };
    };
    const a = gon({});
    expect([a.bylTaimer, a.fr.src, a.fr.hidden, a.fr.klassy, a.fr.dataset.lang]).toEqual([true, "/t/?vid=interyer", false, ["pred"], "ru"]);   // пошла: рамка на месте, класс «в фоне»
    expect(a.sost).toEqual({ gotovo: false, gz: {}, gzOt: 0 });                                                                                   // прежняя готовность сброшена
    for (const [nm, o] of Object.entries({ "боевой тур": { prod: true }, "не «Фото»": { tab: "interyer" }, "уже загружена на этом языке": { yaz: "ru" }, "экономия трафика": { conn: { saveData: true } }, "2g": { conn: { effectiveType: "2g" } }, "slow-2g": { conn: { effectiveType: "slow-2g" } } } as Record<string, Usl>)) {
      const b = gon(o);
      expect([nm, b.fr.src, b.fr.klassy], nm).toEqual([nm, "", []]);
    }
    const g = gon({ gotovoFoto: false });                                                                                                          // первое фото ещё грузится — ждём его, рамку не трогаем
    expect([g.im.ozhidaet, g.fr.src]).toEqual([true, ""]);
    expect(gon({ conn: { effectiveType: "4g" } }).fr.src).toBe("/t/?vid=interyer");
    expect(gon({ prod: true }, kod.replace("if (!PRED_VKL || PROD || !D", "if (!PRED_VKL || !D")).fr.src).toBe("/t/?vid=interyer");     // мутация: без проверки боевого тура — предзагрузка пошла бы и там, тест это видит
    // сама рамка: в разметке и невидима, пока «Фото»; вкладка нажата — класс снимается и рамка видна (drawView); фон страницы под ней не серый
    expect(c.skript).toContain("const fon = foto && fr.classList.contains('pred');");
    expect(c.skript).toContain("fr.classList.toggle('pred', fon);");
    expect(c.skript).toContain("fr.hidden = foto && !fon;");
    expect(c.css).toContain(".view iframe.pred{visibility:hidden;pointer-events:none}");
    expect(c.css).toContain("#d3:not([hidden]):not(.pred)");
    // TG 5909/5912: правило невидимости рамки стояло внутри @media (max-width:700px) — на ПК рамка с заглушкой «3D не открывается» лежала поверх фото.
    // Теперь оно на верхнем уровне (не внутри @media): число открытых скобок перед ним — ноль
    const k = c.css.indexOf(".view iframe.pred{visibility:hidden");
    const glubina = (s: string) => s.split("{").length - s.split("}").length;
    expect(k).toBeGreaterThan(0);
    expect(glubina(c.css.slice(0, k))).toBe(0);
    expect(c.css.indexOf(".view iframe.pred{visibility:hidden", k + 1)).toBe(-1);                                                                       // и нет второй копии внутри @media
    const m0 = c.css.indexOf("@media (max-width:700px)"); let dp = 0, m1 = m0;
    for (; m1 < c.css.length; m1++) { if (c.css[m1] === "{") dp++; else if (c.css[m1] === "}" && --dp === 0) break; }
    expect(m0).toBeGreaterThan(0);
    expect(c.css.slice(m0, m1)).not.toContain(".view iframe.pred");                                                                                  // в телефонном @media рамке-в-фоне правила нет: оно общее
  });

  it("подгрузка без сцены (A4): рамка под «Фото» берёт адрес с pre=1; пробного WebGL-контекста нет вовсе; «Интерьер» нажали — тот же адрес без pre, сцена строится сообщением vid (владелец TG 6074/6081)", () => {
    const i = c.skript.indexOf("let predT = 0"), kod = c.skript.slice(i, c.skript.indexOf("\n}\n", c.skript.indexOf("function predSoon()", i)) + 2);
    expect(c.skript).toContain("const PRED_VKL = true;");
    expect(kod).not.toMatch(/createElement|getContext|WEBGL_lose_context/);                      // видеоконтекст в оболочке не создаём — беда TG 5968/5969/5971 не вернётся
    expect(c.skript).not.toContain("function predGl(");
    const gon = (vkl: boolean) => {
      const fr = { dataset: { lang: "" } as Record<string, string>, hidden: true, src: "", classList: { add: () => {}, remove: () => {} }, addEventListener: () => {} };
      const im = { complete: true, getAttribute: () => "foto/x.jpg", addEventListener: () => {} };
      const tm: (() => void)[] = []; const adresa: unknown[] = [];
      const f = new Function("PROD", "D", "S", "$", "navigator", "clearTimeout", "setTimeout", "src3d", "PRED_VKL", `let gotovo = true, gz = {}, gzOt = 0; ${kod}; return {predSoon};`)(
        false, {}, { tab: "foto", lang: "ru" }, (id: string) => (id === "d3" ? fr : im), {}, () => {}, (fn: () => void) => tm.push(fn), (pre?: boolean) => { adresa.push(pre); return pre ? "/t/?pre=1" : "/t/"; }, vkl) as { predSoon: () => void };
      f.predSoon(); tm.forEach((fn) => fn());
      return { src: fr.src, hidden: fr.hidden, adresa, taimerov: tm.length };
    };
    expect(gon(true)).toEqual({ src: "/t/?pre=1", hidden: false, adresa: [true], taimerov: 1 });
    expect(gon(false)).toEqual({ src: "", hidden: true, adresa: [], taimerov: 0 });              // мутация: флаг выключен — рамка не получает адрес
    // адрес: pre=1 только при просьбе и не в боевом туре; ?mc=0 едет в страницу тура
    const a = c.skript.indexOf("function src3d("), src = c.skript.slice(a, c.skript.indexOf("\n}\n", a) + 3);
    expect(src).toContain("if (pre && !PROD) p.set('pre', '1');");
    expect(src).toContain("if (q.get('mc')) p.set('mc', q.get('mc'));");
    // сообщение vid уходит после отрисовки нажатия, а страница, получив его, снимает режим «без сцены»
    expect(c.skript).toContain("else vidSkazat();");
    expect(c.vid).toContain("window.__preOnly = !boi && q.get('pre') === '1';");
    expect(c.vid).toMatch(/function preOtpustit\(\)/);
    expect(c.vid).toContain("if (window.__preOnly || key === shown || !ready()) return;");     // пока pre — слой сцену не строит
  });

  it("кнопки отвечают сразу (A2): `vid` уходит после отрисовки (кадр + пауза), повторные нажатия склеиваются в одно последнее; «Фото» и экран результата — без отправки", () => {
    const i = c.skript.indexOf("let vidKd = 0"), kod = c.skript.slice(i, c.skript.indexOf("\nfunction drawView()", i));
    const gon = (S: Record<string, unknown>, D: unknown = {}) => {
      const raf: (() => void)[] = [], tm: (() => void)[] = [], tell: unknown[] = [];
      const f = new Function("S", "D", "room", "tell", "requestAnimationFrame", "setTimeout", `${kod}; return {vidSkazat};`)(
        S, D, () => ({ id: S.komnata }), (m: unknown) => tell.push(m), (fn: () => void) => raf.push(fn) && raf.length, (fn: () => void) => tm.push(fn)) as { vidSkazat: () => void };
      return { f, raf, tm, tell };
    };
    const S1 = { tab: "interyer", komnata: "living", snova: false };
    const g = gon(S1);
    g.f.vidSkazat(); expect(g.tell).toHaveLength(0); expect(g.raf).toHaveLength(1);              // сразу ничего не ушло: сперва кадр
    S1.komnata = "kitchen"; S1.tab = "tur"; g.f.vidSkazat(); expect(g.raf).toHaveLength(1);       // второе нажатие — не вторая отправка
    g.raf[0]!(); expect(g.tell).toHaveLength(0); g.tm[0]!();
    expect(g.tell).toEqual([{ type: "vid", vid: "tur", komnata: "kitchen", snova: false }]);    // ушло последнее состояние
    const f2 = gon({ tab: "foto", komnata: "living" }); f2.f.vidSkazat(); f2.raf[0]!(); f2.tm[0]!(); expect(f2.tell).toHaveLength(0);
    const f3 = gon({ tab: "interyer", komnata: "living", snova: true }); f3.f.vidSkazat(); f3.raf[0]!(); f3.tm[0]!(); expect(f3.tell[0]).toMatchObject({ snova: true });
  });

  it("плашка загрузки (A2/A3): текст по вкладке («Загружаю интерьер/планировку/3D вид/фотографии»), «своя» — вкладка И комната; во «Фото» — пока снимок качается", () => {
    for (const [k, ru, en] of ([["gruzim_foto", "Загружаю фотографии…", "Loading photos…"], ["gruzim_interyer", "Загружаю интерьер…", "Loading interior…"], ["gruzim_plan", "Загружаю планировку…", "Loading plan…"], ["gruzim_tur", "Загружаю 3D вид…", "Loading 3D view…"]] as [string, string, string][])) {
      expect(slovar.ru[k]).toBe(ru); expect(slovar.en[k]).toBe(en);
    }
    expect(Object.keys(slovar.ru).sort()).toEqual(Object.keys(slovar.en).sort());
    const a = c.skript.indexOf("const GRUZ_TEKST"), kod = c.skript.slice(a, c.skript.indexOf("\n}\n", c.skript.indexOf("function gruzka()", a)) + 3);
    expect(kod).toContain("gz.vid === S.tab && (S.tab === 'tur' || !gz.komnata || !D || gz.komnata === room().id)");
    const run = (S: Record<string, unknown>, gz: Record<string, unknown>, complete = true) => {
      type E = { hidden: boolean; textContent: string; style: Record<string, string>; parentNode?: { style: Record<string, string> } };
      const el: Record<string, E> = {};
      const $ = (id: string) => (id === "photo" ? { complete } : (el[id] ??= { hidden: true, textContent: "", style: {}, parentNode: { style: {} } }));
      new Function("S", "D", "$", "gz", "fotos", "room", "t", "setTimeout", "clearTimeout", `let gzOt = 0, gzTik = 0; ${kod}; gruzka();`)(
        S, {}, $, gz, () => [1], () => ({ id: "living" }), (k: string) => k, () => 0, () => {});
      return { hidden: el.gruz!.hidden, tekst: el.gtext?.textContent };
    };
    expect(run({ tab: "interyer" }, {})).toMatchObject({ hidden: false, tekst: "gruzim_interyer" });
    expect(run({ tab: "tur" }, {})).toMatchObject({ hidden: false, tekst: "gruzim_tur" });
    expect(run({ tab: "plan" }, {})).toMatchObject({ hidden: false, tekst: "gruzim_plan" });          // «Планировка» — тоже плашка, пока страница не открыла чертёж (TG 6268)
    expect(run({ tab: "plan" }, { vid: "plan", komnata: "living", gotovo: true }).hidden).toBe(true);
    expect(run({ tab: "foto" }, {}, false)).toMatchObject({ hidden: false, tekst: "gruzim_foto" });
    expect(run({ tab: "foto" }, {}, true).hidden).toBe(true);
    expect(run({ tab: "interyer" }, { vid: "interyer", komnata: "living", gotovo: true }).hidden).toBe(true);
    expect(run({ tab: "interyer" }, { vid: "interyer", komnata: "kitchen", gotovo: true }).hidden).toBe(false);   // «готово» было для другой комнаты — для этой плашка стоит сразу
  });

  it("«Фото»: пока заказ фото этой комнаты идёт — «Подождите, фотографии создаются», а не «Фото этой комнаты ещё нет» (владелец TG 5909)", () => {
    expect(slovar.ru.fotosozd).toBe("Подождите, фотографии создаются");
    expect(slovar.en.fotosozd).toBe("Please wait, the photos are being created");
    const i = c.skript.indexOf("const fotoTekst = "), kod = c.skript.slice(i, c.skript.indexOf("\n", i));
    const tekst = (prod: boolean, sn: unknown, komnata: string, obnovl = false, bylo = true) => (new Function("PROD", "sn", "room", "fotoObnovl", "fotoBylo", `${kod}; return fotoTekst();`)(prod, sn, () => ({ id: komnata }), () => obnovl, () => bylo) as string);
    expect(tekst(true, null, "living", true)).toBe("fotoobnovl");                                  // Z177: сервер сказал «комната обновляется» — не «ещё нет»
    expect(tekst(false, null, "living", true)).toBe("nofoto");                                     // на стенде показа этих слов сервера нет
    expect(tekst(false, { st: "hod", komnata: "living" }, "living")).toBe("fotosozd");
    expect(tekst(false, { st: "hod", komnata: "kitchen" }, "living")).toBe("nofoto");              // заказ на другую комнату — этой «ещё нет»
    expect(tekst(false, { st: "gotovo", komnata: "living" }, "living")).toBe("nofoto");
    expect(tekst(false, null, "living")).toBe("nofoto");
    expect(tekst(true, { st: "hod", komnata: "living" }, "living")).toBe("nofoto");                // боевой тур: заказ ведёт сама страница 3D
    expect(c.skript).toContain("no.textContent = t(foto ? fotoTekst() : 'zhdem');");               // при отрисовке «Фото»
    expect(c.skript).toContain("$('empty').textContent = t(fotoTekst());");                         // и когда заказ начался/кончился при открытой вкладке
  });

  it("замена: кнопка «Заменить в интерьере»; окно подбора встаёт на место правой панели (ПК) или на весь экран (телефон), закрыли — рамка возвращается (TG 5703)", () => {
    expect(slovar.ru.swap).toBe("Заменить в интерьере");
    expect(slovar.en.swap).toBe("Replace in interior");
    expect(c.vid).toContain("type: 'podbor-okno'");
    expect(c.vidCss).toMatch(/pokaz-shir #sheet/);
    const a = c.skript.indexOf("function podborMesto("), kod = c.skript.slice(a, c.skript.indexOf("\n}\n", a) + 3);
    const run = (src: string, innerWidth: number, innerHeight: number, panel: { left: number; top: number; right: number; bottom: number }, view: { left: number; top: number; right: number; bottom: number }) => {
      const vars: Record<string, string> = {}, klassy = new Set<string>();
      const root = { style: { setProperty: (k: string, v: string) => (vars[k] = v) }, classList: { add: (k: string) => klassy.add(k), remove: (k: string) => klassy.delete(k) } };
      const rect = (r: { left: number; top: number; right: number; bottom: number }) => ({ ...r, width: r.right - r.left, height: r.bottom - r.top });
      const fr = { contentDocument: { documentElement: root }, parentElement: { getBoundingClientRect: () => rect(view) }, style: { cssText: "" } };
      const document = { querySelector: () => ({ getBoundingClientRect: () => rect(panel) }) };
      const fn = new Function("$", "document", "innerWidth", "innerHeight", "clearTimeout", "setTimeout", "podborT", `let podborOtkryt=false;${src}\nreturn podborMesto;`)(
        () => fr, document, innerWidth, innerHeight, () => {}, () => 0, 0) as (o: boolean) => void;
      fn(true);
      return { vars, klassy, css: fr.style.cssText };
    };
    const pk = run(kod, 1280, 800, { left: 860, top: 0, right: 1280, bottom: 800 }, { left: 0, top: 0, right: 860, bottom: 800 });
    expect(pk.css).toContain("width:1280px");
    expect([pk.vars["--pk-sl"], pk.vars["--pk-sw"], pk.vars["--pk-sh"], pk.vars["--pk-r"]]).toEqual(["860px", "420px", "800px", "420px"]);   // окно — на панели, окно комнаты — в прежних границах
    expect(pk.klassy.has("pokaz-shir")).toBe(true);
    const tel = run(kod, 375, 667, { left: 0, top: 497, right: 375, bottom: 667 }, { left: 0, top: 0, right: 375, bottom: 497 });
    expect([tel.vars["--pk-sl"], tel.vars["--pk-sw"], tel.vars["--pk-sh"], tel.vars["--pk-b"]]).toEqual(["0px", "375px", "667px", "170px"]);   // шторка внизу тоже закрыта
    // мутация: панель всегда считается «справа» — на телефоне окно встало бы на узкую полоску шторки (не весь экран)
    const bad = run(kod.replace("P.left >= V.right - 2 && innerWidth > 700", "true"), 375, 667, { left: 0, top: 497, right: 375, bottom: 667 }, { left: 0, top: 0, right: 375, bottom: 497 });
    expect(bad.vars["--pk-sh"]).not.toBe("667px");
  });

  it("«Заменить в интерьере» справа — то же окно подбора, что «Заменить» у предмета в 3D: один код открытия, своего списка оболочки нет (TG 5814–5817)", () => {
    // оболочка: кнопка строки и в боевом туре, и на /test/ идёт одним путём — сообщение `podbor` странице тура
    expect(c.skript).not.toContain("function openSwap(");
    expect(c.skript).not.toMatch(/openSwap\(/);
    const a = c.skript.indexOf("function otkrytPodbor("), kod = c.skript.slice(a, c.skript.indexOf("\n}\n", a) + 3);
    expect(kod).toContain("type: 'podbor'");
    const i = c.skript.indexOf("function itemRow("), строка = c.skript.slice(i, c.skript.indexOf("const url =", i));
    expect(строка).toContain("onclick: () => otkrytPodbor(x)");
    expect(строка).toMatch(/PROD \? x\.podbor : \(x\.zamena \|\| \[\]\)\.length/);   // кнопка есть и на /test/ (данные с запасными товарами), и в боевом (лента тура)
    // страница тура: на `podbor` открывает лист подбора ровно через кнопку строки «Заменить» — ту же, что нажимает карточка предмета в 3D (`vwReplace`)
    expect(c.vid).toContain("r.querySelector('[data-rep]')");
    expect(c.vid).toContain("b.click()");
    // мутация: вернули прежнюю ветку «на /test/ — свой список» — тест это видит
    expect(строка.replace("otkrytPodbor(x)", "openSwap(x)")).not.toContain("otkrytPodbor");
  });

  it("переходник вставляется один раз и при повторе заменяется", () => {
    const tour = "<html><head></head><body><p>тур</p></body></html>";
    const raz = vstavitVid(tour, c);
    expect(raz).toContain("pokaz-vid");
    expect(vstavitVid(raz, c)).toBe(raz);
    expect(() => vstavitVid("<html></html>", c)).toThrow();
  });
});
