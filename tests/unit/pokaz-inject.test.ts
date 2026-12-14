import { describe, expect, it, vi } from "vitest";
import { chitat, obolochka, vstavitVid } from "../../tools/etazhi-stranica/inject-pokaz";

const c = chitat();
const slovar = JSON.parse(c.i18n) as Record<"ru" | "en", Record<string, string>>;

describe("слой показа /try", () => {
  it("листание «Фото»: полоска суммы переезжает только вместе с комнатой; спрятанная страница 3D её не двигает", () => {
    const stroka = (s: string) => c.skript.split("\n").find((l) => l.startsWith(s))!;
    const funkciya = (s: string) => c.skript.slice(c.skript.indexOf(s), c.skript.indexOf("\n}\n", c.skript.indexOf(s)) + 3);
    const kod = [stroka("const fotos ="), stroka("const vseFoto ="), funkciya("function plashka("), funkciya("function go("), funkciya("function komnataIzTriDe(")].join("\n");
    const tut = { style: { left: "", width: "" }, before: () => {} };
    const bar = { dataset: {}, querySelector: () => tut, querySelectorAll: () => [] };
    const plate = { querySelector: () => bar, children: [{}, {}, bar, {}] };
    const D = { komnaty: [{ id: "living", cena: 200 }, { id: "bedroom", cena: 100 }], vidy: { foto: ["living", "living", "bedroom", "bedroom"].map((komnata, i) => ({ komnata, src: String(i) })) } };
    const S = { room: 0, shot: 0, tab: "foto" };
    const items = (k: { cena: number }) => [k.cena];
    const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);
    let risovat = () => {};
    const api = new Function("D", "S", "$", "el", "t", "money", "sum", "items", "room", "draw", "PROD", `${kod}\nreturn {go, plashka, komnataIzTriDe};`)(
      D, S, () => plate, () => ({}), (k: string) => k, String, sum, items, () => D.komnaty[S.room], () => risovat(), null,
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
    const slushat = new Function("D", "location", "PROD", "$", "S", "prishli", "clearTimeout", "gotovo", `return ${telo}`)(
      undefined, { origin: "x" }, {}, () => ({ contentWindow: d3 }), { zhdat: 7 }, () => bylo.push("dannye"), (n: number) => bylo.push(`stop ${n}`), false,
    ) as (e: object) => void;
    for (const type of ["gotovo", "dannye"]) slushat({ origin: "x", source: d3, data: { type } });
    slushat({ origin: "x", source: {}, data: { type: "dannye" } });
    expect(bylo).toEqual(["stop 7", "dannye"]);
  });

  it("«Планировка»: нажатия человека гасятся, а свои (закрыть окно комнаты) проходят — иначе вместо чертежа квартиры оставалась схема комнаты", () => {
    const telo = [...c.vid.matchAll(/addEventListener\('click', (function \(e\) \{[\s\S]*?\n  \}), true\);/g)].map((m) => m[1]!).find((s) => s.includes("kartinkaPlana"))!;
    const gasit = (vid: string, isTrusted: boolean, pokupatel = true) => {
      let stop = false;
      const f = new Function("pokupatel", "want", "document", "window", "location", "kartinkaPlana", `return ${telo}`)(pokupatel, { vid }, { querySelector: () => null }, {}, {}, null) as (e: object) => void;
      f({ isTrusted, preventDefault: () => {}, stopPropagation: () => (stop = true) });
      return stop;
    };
    expect(gasit("plan", true)).toBe(true);
    expect(gasit("plan", false)).toBe(false);
    expect(gasit("interyer", true)).toBe(false);
    expect(gasit("plan", true, false)).toBe(false);   // агенту с ключом правка остаётся
  });

  it("замена товара: список закрывается, шторка на телефоне сворачивается и открыт «Интерьер»", () => {
    const kod = c.skript.slice(c.skript.indexOf("function kZamene()"), c.skript.indexOf("\n}\n", c.skript.indexOf("function kZamene()")) + 3);
    expect(c.skript).toContain("zamenit3d(x); close(); kZamene(); draw();");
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
    expect(c.skript).toContain("zhdu = {kom: room().id, msid: String(x.msid)}; vStsenu({type: 'podbor'");
    const kolonka = (...msid: string[]) => ({ komnaty: [{ id: "r1", predmety: msid.map(m => ({ msid: m })) }] });
    for (const [zhdu, msid, raz] of [
      [{ kom: "r1", msid: "a1" }, ["b2"], 1], [{ kom: "r1", msid: "a1" }, ["a1"], 0],
      [{ kom: "r1", msid: "a1" }, [], 0], [null, ["b2"], 0],
    ] as const) {
      let svernuto = 0;
      new Function("D", "K", "S", "q", "room", "items", "tabs", "draw", "kZamene", "zhdu", "d", `${kod}\nprishli(d);`)(
        kolonka("a1"), null, { tab: "interyer" }, new URLSearchParams(), () => ({ id: "r1" }),
        (r: { predmety: unknown[] }) => r.predmety, () => ["interyer"], () => {}, () => { svernuto++; }, zhdu, kolonka(...msid));
      expect(svernuto).toBe(raz);
    }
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
    const nach = c.vid.indexOf("function kogdaVstal(");
    const kod = c.vid.slice(nach, c.vid.indexOf("\n  }\n", nach) + 5);
    const put = [0.3, 1.1, 1.9, 2.0, 2.0, 2.0, 2.0];                  // метры по замерам раз в 300 мс: идёт, идёт, встал
    const kadr = { cam: { position: { x: 0, z: 0 } } };
    let zamer = 0, pokazano = 0;
    const setTimeout = (fn: () => void) => { kadr.cam.position.x = put[Math.min(zamer++, put.length - 1)]!; fn(); };
    new Function("kadr", "vProgulke", "razvorot", "setTimeout", "requestAnimationFrame", `${kod}\nkogdaVstal(null, 0, 0);`)(
      kadr, () => true, () => { pokazano = zamer; }, setTimeout, (fn: () => void) => fn());
    expect(pokazano).toBe(6);                                          // два замера подряд на месте после остановки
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

  it("пока снимать нечем, 📷 на показе нет и подписи нажать её не зовут; в боевом туре кнопка остаётся", () => {
    expect(c.skript).toContain("$('snap').hidden = !PROD ||");
    for (const l of ["ru", "en"] as const) expect(slovar[l].nofoto).not.toMatch(/Сделать фото|Make a photo|Take a photo|Take photo/i);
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
    expect(html.split("</script>").length - 1).toBe(2);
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

  it("переходник вставляется один раз и при повторе заменяется", () => {
    const tour = "<html><head></head><body><p>тур</p></body></html>";
    const raz = vstavitVid(tour, c);
    expect(raz).toContain("pokaz-vid");
    expect(vstavitVid(raz, c)).toBe(raz);
    expect(() => vstavitVid("<html></html>", c)).toThrow();
  });
});
