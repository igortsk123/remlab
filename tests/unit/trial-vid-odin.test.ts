import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ТУР ОДНИМ ЭКРАНОМ (T-20261210-a5; владелец TG 4505/4507): в туре планировки нет рядов «Интерьер / План квартиры / Вид сверху /
// Прогулка» на странице, комната по умолчанию не выбрана, клик по комнате — окно с одним рядом «Фото · Интерьер · Вид сверху ·
// Прогулка». `/demo` и встройка — как были. Тест гоняет настоящие функции страницы на заглушках.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const fn = (name: string) => cut(`function ${name}(`, "\n}\n") + "\n}";
const odinSrc = cut("const vidOdin=", "\n");
const run = <T>(src: string, stubs: Record<string, unknown>): T =>
  new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

describe("выключатель вида", () => {
  const odin = (trial: boolean, win: Record<string, unknown>) => run<boolean>(`${odinSrc}\nreturn vidOdin();`, { TRIAL: () => trial, window: win });
  it("тур планировки — да (по умолчанию); /demo, встройка и выключенный выключатель — нет", () => {
    expect(odin(true, {})).toBe(true);
    expect(odin(false, {})).toBe(false);
    expect(odin(true, { __EMBED: 1 })).toBe(false);
    expect(odin(true, { __TOUR_EKRAN: { vid_odin_ekran: false } })).toBe(false);
    const rules = JSON.parse(readFileSync("tools/scout/rules/tur-ekran.json", "utf8")) as Record<string, unknown>;
    expect(rules.vid_odin_ekran).toBe(true);
  });
});

describe("адрес: комната по умолчанию не выбрана", () => {
  const hash = (which: string, open: boolean) => run<string>(`${fn("hashFor")}\nreturn hashFor(${JSON.stringify(which)});`, {
    vidOdin: () => true, curVid: () => "opus-living",
    document: { getElementById: () => ({ classList: { contains: () => open } }) },
  });
  it("окно закрыто — без «#v=»; открыто — ссылка на комнату; избранное — как было", () => {
    expect(hash("room", false)).toBe("#plan");
    expect(hash("plan", false)).toBe("#plan");
    expect(hash("plan", true)).toBe("#v=opus-living");
    expect(hash("fav", false)).toBe("#fav");
  });
});

describe("адрес после открытия окна комнаты (Codex ход 44)", () => {
  const open = (from: number) => {
    const loc = { hash: "#plan" };
    let shown = false;
    run<void>(`var cur=${from};
      function curVid(){return ["room-a","room-b"][cur];}
      function pickVariant(i){cur=i; syncHash();}
      function histPushRoom(){}
      ${fn("hashFor")}\n${fn("syncHash")}\n${cut("function vwOpenVariant(", "\nfunction openLiveWindow(")}
      vwOpenVariant(1);`, {
      vidOdin: () => true, curScreen: () => "plan", location: loc, history: { state: null, replaceState: (_s: unknown, _t: string, h: string) => { loc.hash = h; } },
      window: {}, document: { getElementById: () => ({ classList: { contains: () => shown } }) },
      allVariants: () => [{ id: "room-a" }, { id: "room-b" }], openLiveWindow: () => { shown = true; }, homeSeen: () => {}, roomIdOf: () => "r",
    });
    return loc.hash;
  };
  it("другая комната и уже выбранная — в адресе «#v=» открытой", () => {
    expect(open(0)).toBe("#v=room-b");
    expect(open(1)).toBe("#v=room-b");
  });
});

// Страница на заглушках: настоящие функции адреса и окна комнаты + своя история браузера (записи, `popstate`, `hashchange`).
const page = (startHash: string, search = "") => {
  const entries: { state: Record<string, unknown> | null; hash: string }[] = [{ state: null, hash: startHash }];
  let at = 0, clock = 10_000;
  const queue: (() => void)[] = [];
  const classes: Record<string, Set<string>> = {};
  const el = (id: string) => {
    classes[id] ||= new Set<string>();
    const c = classes[id]!;
    return {
      classList: { contains: (n: string) => c.has(n), add: (n: string) => c.add(n), remove: (n: string) => c.delete(n) },
      setAttribute: () => {}, click: () => { if (id === "shotx") api.close(); },
    };
  };
  const location = { search, origin: "https://remont-lab.online", pathname: "/test/etazhi-sotnya-a5/t/", get hash() { return entries[at]!.hash; } };
  const go = (d: number) => queue.push(() => {
    if (!entries[at + d]) return;
    const was = location.hash;
    at += d;
    api.popstate({ state: entries[at]!.state });
    if (location.hash !== was) api.applyHash();
  });
  const history = {
    get state() { return entries[at]!.state; },
    replaceState: (state: Record<string, unknown> | null, _t: string, url?: string) => { entries[at] = { state, hash: url || location.hash }; },
    pushState: (state: Record<string, unknown>, _t: string, url?: string) => { entries.splice(at + 1); entries.push({ state, hash: url || location.hash }); at++; },
    back: () => go(-1), forward: () => go(1),
  };
  const src = `var cur=0, _wantShot='', NAV={restoring:0,t:0}, VW={mode:'walk',photo:0}, IC={eat:false,on:false}, D={}, ml=null;
    function curVid(){return ["room-a","room-b"][cur];}
    function pickVariant(i){cur=i; syncHash();}
    function showTab(w){syncHash(w);}
    function openLiveWindow(){document.getElementById('shot').classList.add('on');}
    ${fn("hashFor")}\n${fn("syncHash")}\n${fn("applyHash")}\n${fn("histPushRoom")}\n${fn("histLeaveRoom")}\n${fn("closeRoomLayers")}\n${fn("closeRoomWindow")}
    ${fn("restoreView")}\n${fn("linkParams")}\n${fn("pageRoot")}\n${fn("variantLink")}
    ${cut("function vwOpenVariant(", "\nfunction openLiveWindow(")}
    ${cut("  const closeShot=", "  // СТРАНИЦА СПИСКА")}
    var popstate; ${cut("window.addEventListener('popstate',e=>{\n  // карточка товара", "// ♡ N").replace("window.addEventListener('popstate',", "popstate=(").replace(/\);\s*$/, ");")}
    var backdrop; ${cut("  on('shot','onclick'", "\n").replace("on('shot','onclick',", "backdrop=(")}
    return {applyHash:applyHash, open:vwOpenVariant, close:closeShot, popstate:popstate, backdrop:backdrop, link:variantLink};`;
  const api = run<{ applyHash: () => void; open: (i: number) => void; close: () => void; popstate: (e: unknown) => void; backdrop: (e: unknown) => void; link: (v: string) => string }>(src, {
    vidOdin: () => true, TRIAL: () => true, LANG: "ru", curScreen: () => "plan", location, history, window: {},
    document: { getElementById: el }, allVariants: () => [{ id: "room-a" }, { id: "room-b" }], Date: { now: () => clock },
    setTimeout: (f: () => void) => { queue.push(f); return 0; }, clearTimeout: () => {}, requestAnimationFrame: () => 0,
    load: () => {}, showSwap: () => {}, drawColl: () => {}, openWantedShot: () => {}, homeSeen: () => {}, roomIdOf: () => "r", pageY: () => 0, pageScrollTo: () => {},
    vwPhotoShots: () => [], vwMode: () => {}, vwCamGo: () => {}, VW_PHONE: () => false, VW_SLOW: () => false, vwSheet: () => {},
  });
  const flush = () => { while (queue.length) queue.shift()!(); };
  // действие человека: прошло больше окна «идёт восстановление», потом доделываем отложенное
  const act = (f: () => void) => { clock += 5000; f(); flush(); };
  return {
    api, act, history, entries,
    typed: (hash: string) => act(() => { history.pushState(null as never, "", hash); api.applyHash(); }),
    seen: () => [location.hash, el("shot").classList.contains("on")] as const,
    length: () => entries.length,
  };
};

describe("окно комнаты и «назад» (Codex ход 51)", () => {
  it("план → комната → назад → план → вперёд → комната", () => {
    const p = page("#plan");
    p.act(() => p.api.open(1));
    expect(p.seen()).toEqual(["#v=room-b", true]);
    p.act(() => p.history.back());
    expect(p.seen()).toEqual(["#plan", false]);
    p.act(() => p.history.forward());
    expect(p.seen()).toEqual(["#v=room-b", true]);
    expect(p.length()).toBe(2);
  });
  it("переход на «#plan» закрывает комнату, адрес не возвращается к «#v=»", () => {
    const p = page("#plan");
    p.act(() => p.api.open(1));
    p.typed("#plan");
    expect(p.seen()).toEqual(["#plan", false]);
  });
  it("«×» и нажатие мимо окна — на план; записи не копятся, «вперёд» снова открывает комнату", () => {
    for (const shut of ["close", "backdrop"] as const) {
      const p = page("#plan");
      p.act(() => p.api.open(1));
      p.act(() => (shut === "close" ? p.api.close() : p.api.backdrop({ target: { id: "shot" } })));
      expect(p.seen()).toEqual(["#plan", false]);
      p.act(() => p.history.forward());
      expect(p.seen()).toEqual(["#v=room-b", true]);
      expect(p.length()).toBe(2);
    }
  });
  it("смена комнаты внутри окна — та же запись: «назад» всё равно на план", () => {
    const p = page("#plan");
    p.act(() => p.api.open(1));
    p.act(() => p.api.open(0));
    expect(p.seen()).toEqual(["#v=room-a", true]);
    p.act(() => p.history.back());
    expect(p.seen()).toEqual(["#plan", false]);
  });
  it("открыли по ссылке — лишней записи нет, «×» оставляет на странице с «#plan»", () => {
    const p = page("#v=room-b");
    p.act(() => p.api.applyHash());
    expect(p.seen()).toEqual(["#v=room-b", true]);
    expect(p.length()).toBe(1);
    p.act(() => p.api.close());
    expect(p.seen()).toEqual(["#plan", false]);
    expect(p.length()).toBe(1);
  });
});

describe("«Поделиться» держит лист сотни (Codex ход 51)", () => {
  it("в ссылке остаётся ?p=, и скопированная ссылка открывает с нуля ту же комнату", () => {
    const from = page("#plan", "?p=e042&lang=ru");
    const link = from.api.link("room-b");
    expect(link).toBe("https://remont-lab.online/test/etazhi-sotnya-a5/t/?p=e042#v=room-b");
    const u = new URL(link), got = page(u.hash, u.search);
    got.act(() => got.api.applyHash());
    expect(got.seen()).toEqual(["#v=room-b", true]);
    expect(new URL(got.api.link("room-b")).searchParams.get("p")).toBe("e042");
  });
  it("метка опроса не теряется, без листа — как было", () => {
    expect(page("#plan", "?p=e042&quiz=0").api.link("room-a")).toContain("?quiz=0&p=e042#v=room-a");
    expect(page("#plan").api.link("room-a")).toBe("https://remont-lab.online/test/etazhi-sotnya-a5/t/#v=room-a");
  });
});

describe("окно плана на весь экран (TG 5038, 5042, 5043, 5125)", () => {
  const zoom = cut("function zoomOpen(", "document.body.appendChild(bk);");
  it("и у листа, и у плана одна кнопка — крестик; лупа — только мышью и не при перетаскивании", () => {
    expect(zoom.match(/createElement\('button'\)/g)).toHaveLength(1);
    expect(zoom).toContain("x.textContent='✕'");
    expect(zoom).not.toMatch(/'\+'|'−'|'⟲'/);
    expect(zoom).toContain("e.pointerType==='mouse'");
    expect(zoom).toContain("lp&&!P.size?pgLens(");
  });
  it("в копии плана комнаты и площади не берут фокус (чёрный овал) и карандашей нет", () => {
    const src = cut("      Array.prototype.forEach.call(svg.querySelectorAll('[data-pen]')", "    } else {");
    const attrs = new Map<string, string>([["tabindex", "0"], ["role", "button"], ["aria-label", "Гостиная"], ["data-area", "1"]]);
    const room = { style: {} as Record<string, string>, removeAttribute: (a: string) => void attrs.delete(a) };
    let pen = 1;
    run<void>(src, { svg: { querySelectorAll: (q: string) => (q === "[data-pen]" ? [{ remove: () => pen-- }] : [room]) } });
    expect([...attrs.keys()]).toEqual([]);
    expect(pen).toBe(0);
    expect(html).toContain("#pgZoom svg :focus{outline:none}");
  });
});

describe("ряд режимов окна комнаты", () => {
  const row = (odin: boolean, EN: boolean) => run<string>(`${fn("vwModesHtml")}\nreturn vwModesHtml(${EN});`, {
    vidOdin: () => odin, VW: { mode: "walk" }, window: { __vidyKvartiry: { has: () => true } },
  });
  const labels = (h: string) => [...h.matchAll(/>([^<>]+)<\/button>/g)].map((m) => m[1]);
  it("тур: «Фото · Интерьер · Вид сверху · Прогулка», по-английски — тоже; «Интерьер» — прежний 3D", () => {
    expect(labels(row(true, false))).toEqual(["Фото", "Интерьер", "Вид сверху", "Прогулка"]);
    expect(labels(row(true, true))).toEqual(["Photo", "Interior", "Top view", "Walk"]);
    expect(row(true, false)).toContain('data-vm="walk" class="on">Интерьер');
    expect(row(true, false)).toContain('data-vk="axon"');
    expect(row(true, false)).toContain('data-vk="walk"');
  });
  it("/demo: как было — «Фото | 3D», без видов квартиры", () => {
    expect(labels(row(false, false))).toEqual(["Фото", "3D"]);
    expect(row(false, false)).not.toContain("data-vk");
  });
});

describe("нижняя полоса «Выбрано» на странице плана", () => {
  const bot = (odin: boolean, trial: boolean) => {
    const el = { hidden: false }, cls = new Map<string, boolean>();
    run<void>(`${fn("homeBotShow")}\nhomeBotShow();`, {
      D: {}, vidOdin: () => odin, TRIAL: () => trial, curScreen: () => "plan", certCard: () => ({}), certStick: () => {},
      document: { getElementById: () => el, body: { classList: { toggle: (c: string, on: boolean) => cls.set(c, on) } } },
    });
    return { hidden: el.hidden, pad: cls.get("hm-bot-on") };
  };
  it("тур одним экраном — полосы нет и отступа под неё нет; /demo и прежний тур — как были", () => {
    expect(bot(true, true)).toEqual({ hidden: true, pad: false });
    expect(bot(false, false)).toEqual({ hidden: false, pad: true });
    expect(bot(false, true)).toEqual({ hidden: false, pad: true });
  });
});

describe("страница плана — только 2D (TG 4624–4626)", () => {
  it("карточек комнат нет, «3D →» у комнат нет, подпись о площадях — не над планом", () => {
    expect(html).toContain("\nbody.vid-odin #hmRooms{display:none}\n");
    expect(html).toContain(":go?vidOdin()?null:{t:trIconsOn()?'3D →'");
    expect(html).toContain("if(!vidOdin())box.insertAdjacentHTML('beforeend',areaBanner());");
  });
  const foot = (odin: boolean, lang: string) => {
    const btn: { onclick?: unknown } = {}, f = { id: "", innerHTML: "", querySelector: () => btn, remove: () => {} }, put: unknown[] = [];
    run<void>(`${fn("planFoot")}\nplanFoot();`, {
      vidOdin: () => odin, LANG: lang, areaBanner: () => "<p class=ar-note>~</p>", plan3dOpen: () => {},
      document: { getElementById: () => null, querySelector: () => ({ appendChild: (x: unknown) => put.push(x) }), createElement: () => f },
    });
    return { html: f.innerHTML, n: put.length };
  };
  it("под планом — подпись, потом одна кнопка «Смотреть в 3D» (RU и EN); /demo — без неё", () => {
    expect(foot(true, "ru").html).toBe('<p class=ar-note>~</p><button type="button" id="plan3d">Смотреть в 3D →</button>');
    expect(foot(true, "en").html).toContain(">View in 3D →</button>");
    expect(foot(false, "ru")).toEqual({ html: "", n: 0 });
  });
  const open3d = (cur: number, list: { id: string; room?: string }[]) => {
    const log: unknown[][] = [];
    run<void>(`var cur=${cur};\n${fn("plan3dOpen")}\nplan3dOpen();`, {
      window: { __vidyKvartiry: { can: () => true, open: (...a: unknown[]) => log.push(["квартира", ...a]) } },
      allVariants: () => list, roomIdOf: (v: { room?: string }) => v.room,
      vwOpenVariant: (i: number) => log.push(["комната", i]), vwMode: (m: string) => log.push(["режим", m]),
    });
    return log;
  };
  it("кнопка — тем же переходом, что в /demo: окно комнаты на «3D», своего экрана нет (TG 5039)", () => {
    const list = [{ id: "a" }, { id: "b", room: "r2" }, { id: "c", room: "r3" }];
    expect(open3d(0, list)).toEqual([["комната", 1], ["режим", "walk"]]);
    expect(open3d(2, list)).toEqual([["комната", 2], ["режим", "walk"]]);   // последняя открытая
    expect(open3d(0, [{ id: "a" }])).toEqual([["квартира", "walk"]]);       // обставленных комнат нет
  });
  const typo = <T,>(call: string) => run<T>(`${cut("function planLabelSteps(", "// PLANTYPO END")}\nreturn ${call};`, {});
  it("подписи одной шкалой: имя 13–16 px вниз до 11, площадь на ступень меньше, не мельче 11; в конце — только площадь", () => {
    const st = typo<{ name: number; rest: number; show: boolean }[]>("planLabelSteps(20)");
    expect(st[0]).toEqual({ name: 16, rest: 14, show: true });
    expect(st.slice(-2)).toEqual([{ name: 11, rest: 11, show: true }, { name: 11, rest: 11, show: false }]);
    expect(typo<{ name: number }[]>("planLabelSteps(7)")[0]!.name).toBe(13);
  });
  it("подпись не пересекает полотно двери: уходит в свободное место, а не влезает — только площадь", () => {
    expect(typo<boolean>("planSegHit([0,0],[4,4],{x0:1,y0:1,x1:2,y1:2})")).toBe(true);
    expect(typo<boolean>("planSegHit([0,0],[4,0],{x0:1,y0:1,x1:2,y1:2})")).toBe(false);
    // комната 100×60, дверь — по вертикали x=50: имя шириной 70 нигде не встаёт, одна площадь (30) — встаёт сбоку
    const free = "R=>R.x0>=0&&R.x1<=100&&R.y0>=0&&R.y1<=60&&!planSegHit([50,0],[50,60],R)";
    const size = "z=>({w:z.show?70:30,h:20})";
    const spots = "[[50,30],[20,30],[80,30]]";
    expect(typo<{ z: { show: boolean }; p: number[] }>(`planLabelPlace(planLabelSteps(13),${spots},${size},[${free}])`)).toMatchObject({ z: { show: false }, p: [20, 30] });
  });
  it("плашки о масштабе нет; прежний вид и /demo — как были", () => {
    const st = (odin: boolean) => run<{ st: unknown; more: string[] }>(`${fn("trAccInfo")}\nreturn trAccInfo([]);`, {
      vidOdin: () => odin, TR_EN: () => false, trRoom: () => null, roomApprox: () => false, D: {}, roomOutcome: () => "", outcomeTxt: () => "",
      TRL: {}, trAskSizes: () => false, trKey: () => "", consentTxt: () => "",
      scaleUnconfirmed: () => true, scaleTxt: () => "Масштаб не подтверждён", scaleArea: () => false, scaleAreaTxt: () => "",
    });
    expect(st(true)).toMatchObject({ st: null, more: [] });
    expect(st(false).st).toEqual({ t: "Масштаб не подтверждён" });
  });
});

describe("комната на плане вместо кнопки «3D», площадь с карандашом (TG 5050, 5052)", () => {
  it("отдельной кнопки «3D» нет; нажимается и обставленная комната, и та, где есть только 3D квартиры", () => {
    expect(html).not.toContain("planBtn3d");
    expect(html).toContain("if(TRO_ON||!(go||in3))return;");
    expect(html).toContain("g.style.cursor='pointer'; g.setAttribute('role','button')");
  });
  const line = (odin: boolean, approx: boolean) => run<{ t: string; a: Record<string, string> }>(`${fn("areaLine")}\nreturn areaLine("2",19);`, {
    areaOn: () => true, areaApprox: () => approx, vidOdin: () => odin, homeM2: (a: number) => `${a} м²`,
  });
  it("тур одним экраном: ✎ у любой площади и без вечной черты под «~»", () => {
    expect(line(true, false).t).toBe("19 м² ✎");
    expect(line(true, true).t).toBe("~19 м² ✎");
    expect(line(true, true).a["text-decoration"]).toBe("none");
    expect(html).toContain("[data-area]:hover [data-num],body.vid-odin #flatRooms svg text.pl-area-hov [data-num]{text-decoration:underline}");
  });
  it("прежний вид (выключатель) — без ✎, черта под примерной как была", () => {
    expect(line(false, true)).toMatchObject({ t: "~19 м²", a: { "text-decoration": "underline" } });
  });
  it("число и ✎ — разные куски: черта только под числом", () => {
    type N = { textContent: string; attrs: string[]; setAttribute: (k: string) => void };
    const kids: N[] = [];
    const x = { textContent: "~19 м² ✎", appendChild: (n: N) => void kids.push(n) };
    run<void>(`${fn("areaPen")}\nareaPen(x);`, {
      x, document: { createElementNS: (): N => ({ textContent: "", attrs: [], setAttribute(k: string) { this.attrs.push(k); } }) },
    });
    expect(kids.map((k) => [k.attrs[0], k.textContent])).toEqual([["data-num", "~19 м²"], ["data-pen", " ✎"]]);
  });
});

describe("зона правки площади — большая (TG 5105, 5110)", () => {
  type Z = { attrs: Record<string, string | number>; setAttribute: (k: string, v: string | number) => void; onclick?: () => void };
  type Room = { x: number; y: number; w: number; d: number; poly?: number[][] };
  const dropped: string[] = [];
  // 50 px на метр без сдвига: прямоугольник зоны обратно в px, чтобы сверять с правилом
  const zone = (room: Room, finger = false, label = { left: 80, top: 80, width: 40, height: 14 }, title: object | null = null, frame: object | null = null) => {
    const added: Z[] = [];
    const classList = { add: () => {}, remove: (c: string) => void dropped.push(c) };
    const host = { querySelector: () => null, insertBefore: (z: Z) => void added.push(z) };
    const rect = { ...label, right: label.left + label.width, bottom: label.top + label.height };
    const name = !title ? undefined : "getBoundingClientRect" in title ? title : { getAttribute: () => null, hasAttribute: () => false, setAttribute: () => {}, removeAttribute: () => {}, getBoundingClientRect: () => title };
    const text = { classList, __room: room, __name: name, parentNode: host, closest: () => null, getBoundingClientRect: () => rect, getAttribute: (k: string) => (k === "data-area" ? "living" : null) };
    const svg = { clientWidth: 500, ...(frame ? { getBoundingClientRect: () => frame } : {}), getScreenCTM: () => ({ a: 50, d: 50, e: 0, f: 0 }), querySelectorAll: (q: string) => (q === "text[data-area]" ? [text] : []) };
    run<void>(`${cut("const AREA_HIT=", "\n")}\n${fn("areaBox")}\n${fn("areaFit")}\n${fn("areaZones")}\nareaZones(svg);`, {
      svg, window: { matchMedia: () => ({ matches: finger }) }, document: { createElementNS: (): Z => ({ attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } }) },
    });
    const z = added[0]!, px = (k: string) => Math.round(Number(z.attrs[k]) * 50);
    return { z, box: z ? [px("x"), px("y"), px("width"), px("height")] : [] };
  };
  const big = { x: 0, y: 0, w: 6, d: 6 };   // 300×300 px
  it("мышью: не меньше 44×44 px, с полем вокруг числа, и считается нажимаемой", () => {
    const { z, box } = zone(big);
    expect(box.slice(2)).toEqual([60, 44]);
    expect(z.attrs["data-area"]).toBe("living");
    expect(typeof z.onclick).toBe("function");
  });
  // УЗКАЯ КОМНАТА МЫШЬЮ (разбор тапов 11.12): зона с полями накрывала комнату целиком — 3D было не открыть
  it("мышью в узкой комнате без свободной полосы: зона = сама подпись, рядом остаётся место под 3D", () => {
    const upright = { left: 25, top: 4, width: 13, height: 63 };   // «~1,84 м² ✎» вдоль комнаты 42×77 px
    const { box } = zone({ x: 0, y: 0, w: 0.84, d: 1.54 }, false, upright);
    expect(box).toEqual([25, 4, 13, 63]);
    expect(42 - box[2]!).toBeGreaterThanOrEqual(12);
    const flat = zone({ x: 0, y: 0, w: 0.82, d: 0.58 }, false, { left: 2, top: 8, width: 38, height: 14 }).box;   // 41×29 px
    expect(flat.slice(2)).toEqual([38, 14]);
  });
  it("порог полосы 12 px: хоть с одной стороны есть — поля на месте; пальцем всё как было", () => {
    const label = { left: 6, top: 8, width: 30, height: 14 };
    expect(zone({ x: 0, y: 0, w: 1.12, d: 0.8 }, false, label).box.slice(2)).toEqual([30, 14]);   // 56×40: справа 6 px — не полоса, поля долой
    expect(zone({ x: 0, y: 0, w: 1.24, d: 0.8 }, false, label).box.slice(2)).toEqual([50, 40]);   // 62×40: справа 12 — поля на месте
    expect(zone({ x: 0, y: 0, w: 0.8, d: 1.2 }, false, label).box.slice(2)).toEqual([40, 44]);    // 40×60: снизу 16
    expect(zone({ x: 0, y: 0, w: 0.84, d: 1.54 }, true, { left: 25, top: 4, width: 13, height: 63 }).box.slice(2)).toEqual([42, 44]);
  });
  // комната в px при 50 px на метр; название — строка над площадью
  const nameAt = (left: number, top: number, width: number) => ({ left, right: left + width, top, bottom: top + 16 });
  it("пальцем: вся подпись с полем по 24 px, не меньше 64×56; остальное поле комнаты свободно", () => {
    expect(zone(big, true, { left: 80, top: 80, width: 40, height: 14 }, nameAt(70, 64, 60)).box).toEqual([46, 40, 108, 78]);
    expect(zone(big, true, { left: 90, top: 80, width: 8, height: 14 }).box.slice(2)).toEqual([64, 62]);
  });
  const area = (box: number[]) => box[2]! * box[3]!;
  it("пальцем: зона не больше 60 % комнаты, подпись внутри, свободная часть — полосой под палец", () => {
    // комната 73×81 px: полное поле 106×78 не помещается в долю — сжимается
    const { box } = zone({ x: 0, y: 0, w: 1.46, d: 1.62 }, true, { left: 12, top: 36, width: 50, height: 14 }, nameAt(8, 20, 58));
    expect(area(box)).toBeLessThanOrEqual(0.6 * 73 * 81 + 60);
    expect(box[2]).toBeGreaterThanOrEqual(58);
    expect(box[3]).toBeGreaterThanOrEqual(44);
    expect(81 - box[3]!).toBeGreaterThanOrEqual(24);
  });
  it("пальцем в тесной комнате: правка только по площади, название — 3D; совсем крошечная — зона по самой строке", () => {
    const named = (room: Room) => {
      const set: string[] = [], gone: string[] = [];
      const name = { getAttribute: () => null, hasAttribute: () => false, getBoundingClientRect: () => nameAt(8, 2, 58), setAttribute: (k: string) => void set.push(k), removeAttribute: (k: string) => void gone.push(k) };
      return { box: zone(room, true, { left: 12, top: 20, width: room.w > 1.2 ? 60 : 34, height: 14 }, name).box, set, gone };
    };
    const tight = named({ x: 0, y: 0, w: 1.5, d: 0.9 });   // 75×45 px: 44×44 — меньше 60 %, но с названием уже нет
    expect([tight.box.slice(2), tight.set, tight.gone]).toEqual([[44, 44], [], ["data-area-name"]]);
    const tiny = named({ x: 0, y: 0, w: 1, d: 0.9 });      // 50×45 px: 44×44 не оставляет полосы — зона по строке площади
    expect(area(tiny.box)).toBeLessThanOrEqual(0.6 * 50 * 45 + 60);
    expect(tiny.box[2]).toBeGreaterThanOrEqual(34);
    expect(tiny.set).toEqual([]);
  });
  // ЗОНА НЕ ВЫХОДИТ ИЗ СВОЕЙ КОМНАТЫ (Codex ход 55): иначе нажатие у соседа открывало правку чужой площади
  const hits = (box: number[], x: number, y: number) => box.length === 4 && x > box[0]! && x < box[0]! + box[2]! && y > box[1]! && y < box[1]! + box[3]!;
  it("две соседние узкие комнаты: нажатие по ту сторону стены в зону не попадает — ни пальцем, ни мышью", () => {
    for (const finger of [true, false]) {
      const a = zone({ x: 0, y: 0, w: 0.8, d: 3 }, finger, { left: 14, top: 60, width: 12, height: 14 }).box;   // x 0…40 px
      const b = zone({ x: 0.8, y: 0, w: 0.8, d: 3 }, finger, { left: 54, top: 60, width: 12, height: 14 }).box;   // x 40…80 px
      for (let y = 20; y < 120; y += 4) {
        expect([hits(a, 41, y), hits(b, 39, y)]).toEqual([false, false]);
      }
      expect([hits(a, 20, 67), hits(b, 60, 67), a[2], b[2]]).toEqual([true, true, 40, 40]);
    }
  });
  it("Г-образная комната: зона не заходит в вырез (там сосед), а где 44×44 влезают — сдвигается и остаётся такой", () => {
    // м → 50 px: верхняя полка 200×100, ножка шириной 50 вниз до 250; вырез x 50…200, y 100…250
    const L = { x: 0, y: 0, w: 4, d: 5, poly: [[0, 0], [4, 0], [4, 2], [1, 2], [1, 5], [0, 5]] };
    const inNotch = (b: number[]) => b[0]! + b[2]! > 50.5 && b[1]! + b[3]! > 100.5;
    const top = zone(L, true, { left: 90, top: 80, width: 40, height: 14 }).box;
    expect([inNotch(top), top[2]! >= 44, top[3]! >= 44, hits(top, 110, 87)]).toEqual([false, true, true, true]);
    const leg = zone(L, true, { left: 10, top: 180, width: 30, height: 14 }).box;
    expect([leg[0]! >= 0, leg[0]! + leg[2]! <= 50, leg[3]! >= 44, hits(leg, 25, 187)]).toEqual([true, true, true, true]);
  });
  it("скошенная стена: где 44×44 влезает — зона такая и целиком внутри", () => {
    // трапеция в px: верх 407, низ скошен от 459 (слева) к 441 (справа); подпись у нижней стены справа
    const P = [[0, 0], [160, 0], [160, 34], [0, 52]], room = { x: 0, y: 0, w: 3.2, d: 1.04, poly: P.map(([x, y]) => [x! / 50, y! / 50]) };
    const box = zone(room, true, { left: 22, top: 23, width: 62, height: 13 }).box;
    expect([box[2]! >= 44, box[3]! >= 43, box[1]! >= 0]).toEqual([true, true, true]);
    for (const x of [box[0]!, box[0]! + box[2]!]) expect(box[1]! + box[3]!).toBeLessThanOrEqual(52 - (18 * x) / 160 + 1.5);   // выше скоса
  });
  // 60 % — не жёсткий предел (Codex ход 56, решение директора): в тесной комнате правка важнее доли, но зона в контуре и 3D есть где нажать
  it("тесная комната: зона внутри контура, под 3D остаётся полоса не уже 10 px — даже когда зона больше 60 %", () => {
    for (const [w, h] of [[40, 60], [40, 56], [50, 45], [60, 40]]) {
      const box = zone({ x: 0, y: 0, w: w! / 50, d: h! / 50 }, true, { left: 5, top: 8, width: 30, height: 14 }).box;
      const [x, y, zw, zh] = box as [number, number, number, number];
      expect([x >= 0, y >= 0, x + zw <= w!, y + zh <= h!]).toEqual([true, true, true, true]);
      expect(Math.max(x, y, w! - x - zw, h! - y - zh)).toBeGreaterThanOrEqual(10);   // сплошная полоса комнаты без правки
    }
    const [, , zw, zh] = zone({ x: 0, y: 0, w: 0.8, d: 1.2 }, true, { left: 5, top: 8, width: 30, height: 14 }).box;
    expect((zw! * zh!) / (40 * 60)).toBeGreaterThan(0.6);   // 73 % — правило, а не ошибка
  });
  it("комната меньше подписи — зона не шире комнаты; подпись вне контура — прямоугольника нет, нажимается сама", () => {
    const tiny = zone({ x: 0, y: 0, w: 0.6, d: 0.6 }, true, { left: 2, top: 8, width: 34, height: 14 }).box;   // 30×30 px
    expect([tiny[0]! >= 0, tiny[1]! >= 0, tiny[0]! + tiny[2]! <= 30, tiny[1]! + tiny[3]! <= 30]).toEqual([true, true, true, true]);
    expect(zone({ x: 0, y: 0, w: 1, d: 1 }, true, { left: 80, top: 80, width: 40, height: 14 }).box).toEqual([]);
  });
  it("пальцем название открывает правку, мышью — нет", () => {
    for (const finger of [true, false]) {
      const set: string[] = [];
      const name = { ...nameAt(0, 0, 10), getAttribute: () => null, hasAttribute: () => false, getBoundingClientRect: () => nameAt(70, 64, 60), setAttribute: (k: string) => void set.push(k), removeAttribute: () => {} };
      zone(big, finger, { left: 80, top: 80, width: 40, height: 14 }, name);
      expect(set).toEqual(finger ? ["data-area-name"] : []);
    }
    let opened = "";
    const on: Record<string, (e: unknown) => void> = {};
    const title = { getAttribute: (k: string) => (k === "data-area-name" ? "living" : null) };
    run<void>(`let AREA_GEST=null;\n${fn("areaOpenWins")}\n${fn("areaAt")}\n${fn("areaBind")}\nareaBind(svg);`, { areaOn: () => true, areaYield: () => false, areaEdit: (id: string) => (opened = id), svg: { addEventListener: (k: string, f: (e: unknown) => void) => (on[k] = f), contains: () => true } });
    on.click!({ target: { closest: (q: string) => (q.includes("[data-area-name]") ? title : null) }, stopPropagation: () => {}, preventDefault: () => {} });
    expect(opened).toBe("living");
  });
  it("при перерисовке черта снимается; линии окон и дверей палец не перехватывают", () => {
    dropped.length = 0;
    zone(big);
    expect(dropped).toEqual(["pl-area-hov"]);
    expect(html).toContain("svg:not([data-tr-op-svg])>:is(line,path,polygon[data-win]){pointer-events:none}");
    expect(html).toContain("@media(hover:none){body.vid-odin #flatRooms svg [data-tr-furn]{pointer-events:none}}");   // пальцем тап по мебели — в комнату
  });
  it("у стены сдвигается внутрь комнаты, в узкой — по её середине", () => {
    expect(zone(big, false, { left: 2, top: 2, width: 40, height: 14 }).box.slice(0, 2)).toEqual([0, 0]);
    const [x, , w] = zone({ x: 0, y: 0, w: 1, d: 6 }, false, { left: 10, top: 80, width: 40, height: 14 }).box;
    expect(x! + w! / 2).toBeCloseTo(25, 0);
  });
});

describe("у каждой комнаты — свой вариант (Codex ход 55)", () => {
  type V = { id: string; room_id: string; items?: unknown[] };
  const own = (vs: V[], geo: Record<string, unknown>) =>
    run<V[]>(`${cut("function roomIdOf(", "\n")}\n${cut("function trOwnVariants(", "\nfunction trialSetup(")}\nreturn trOwnVariants(vs, geo);`, { vs, geo });
  const living = { id: "opus-living", room_id: "living", items: [{}] };
  const all = own([living], { living: {}, "hall-1": {} });
  it("комнате без мебели — пустой вариант этой комнаты; обставленные не трогаются", () => {
    expect(all.map((v) => [v.id, v.room_id, v.items?.length])).toEqual([["opus-living", "living", 1], ["bare-hall-1", "hall-1", 0]]);
    expect(own(all, { living: {}, "hall-1": {} })).toHaveLength(2);
  });
  // ЗАГРУЗКА СТРАНИЦЫ (Codex ход 56): настоящие цепочка `dataFetch()…` и `trialSetup` — уберут вызов, и проверка упадёт
  const load = (win: Record<string, unknown>) => {
    const chain = cut("dataFetch().then(r=>trDataEtag", "\n  .catch(e=>{if(window.__pgDone)");
    const data = { trial: { goods: true }, variants: [living], rooms_geo: { living: {}, "hall-1": {} }, room: {} };
    const nothing = () => {};
    return run<Promise<{ variants: V[] }>>(
      `var D=null;\n${odinSrc}\n${cut("function roomIdOf(", "\n")}\n${cut("function trOwnVariants(", "\nfunction trialSetup(")}\n${fn("trialSetup")}\nreturn ${chain}\n.then(function(){return D;});`,
      {
        dataFetch: () => Promise.resolve({}), trDataEtag: () => ({ json: () => data }), pageReady: () => Promise.resolve(), roomsAlias: (d: unknown) => d,
        TRIAL: () => true, trImgAbs: nothing, init: nothing, camsFill: nothing, window: win, Event: class {},
        document: { body: { classList: { add: nothing } }, getElementById: () => null, dispatchEvent: nothing, title: "" },
        TR_EN: () => false, varRefused: () => false, trialPlanFromPanels: nothing, trialHead: nothing, trialPoll: nothing, trRebuildInit: nothing, tcfInit: nothing, fonStart: nothing, z44TabyInit: nothing, z44RamkiInit: nothing,
      },
    );
  };
  it("загрузка страницы тура даёт каждой комнате вариант; встройка — данные как есть", async () => {
    expect((await load({})).variants.map((v) => v.id)).toEqual(["opus-living", "bare-hall-1"]);
    expect((await load({ __EMBED: 1 })).variants.map((v) => v.id)).toEqual(["opus-living"]);
  });
  it("комната → товары → адрес → другой вид → обратно в комнату с мебелью: каждый раз своя комната", () => {
    const log: string[] = [];
    const st = { cur: 0, hash: "#plan", shot: false };
    const api = run<{ chip: (id: string) => void; toRoom: (mode: string, id: string) => void }>(
      `var picked=null, here=null, fromRoom=null, cur=0;
       function vwOpenVariant(i){cur=i; st.cur=i; st.shot=true; st.hash="#v="+all[i].id;}
       ${cut("  function variantOfRoom(id){", "\n  // ТОВАРЫ ТЕКУЩЕЙ КОМНАТЫ")}
       ${cut("  function toRoom(mode){", "\n  function closeAll(){")}
       return {chip:function(id){ var i=variantOfRoom(id); if(i>=0)vwOpenVariant(i); }, toRoom:function(m,id){ here=id; toRoom(m); }};`,
      { all, st, allVariants: () => all, roomIdOf: (v: V) => v.room_id, shotOn: () => st.shot, close: () => {}, vwMode: (m: string) => log.push(m), toast: (s: string) => log.push(s), T: (ru: string) => ru },
    );
    const now = () => [all[st.cur]!.room_id, all[st.cur]!.items!.length, st.hash];
    api.chip("living"); expect(now()).toEqual(["living", 1, "#v=opus-living"]);
    api.chip("hall-1"); expect(now()).toEqual(["hall-1", 0, "#v=bare-hall-1"]);
    api.toRoom("photo", "hall-1"); expect([now(), log.at(-1)]).toEqual([["hall-1", 0, "#v=bare-hall-1"], "photo"]);
    api.chip("living"); expect(now()).toEqual(["living", 1, "#v=opus-living"]);
    api.toRoom("walk", "balcony-9"); expect([now()[0], log.at(-1)]).toEqual(["living", "В этой комнате пока нет товаров"]);   // чужую не подставляем
  });
  it("в шторке пустой комнаты — «пока нет товаров», RU и EN; /demo — как было", () => {
    const html1 = (lang: string, odin: boolean) => run<string>(`${fn("vwNoneHtml")}\nreturn vwNoneHtml();`, {
      allVariants: () => [all[1]], cur: 0, LANG: lang, vidOdin: () => odin, varPending: () => false, varRefused: () => false,
    });
    expect(html1("ru", true)).toContain("В этой комнате пока нет товаров");
    expect(html1("en", true)).toContain("No goods in this room yet");
    expect(html1("ru", false)).toBe("");
  });
});

describe("лист сотни не открывается пустой заготовкой (TG 5043)", () => {
  const src = cut("(function(){var q=location.search; if(!/[?&]p=", "})();</script>") + "})();";
  const open = (search: string) => {
    const cls = new Set<string>(), added: { id?: string }[] = [], timers: (() => void)[] = [];
    const node = () => ({ appendChild: () => {}, setAttribute: () => {}, remove: () => {} });
    const win: { __pgDone?: (ok: boolean) => void } = {};
    run<void>(src, {
      location: { search }, window: win, clearTimeout: () => {}, setTimeout: (f: () => void) => timers.push(f),
      document: {
        documentElement: { classList: { add: (c: string) => cls.add(c), remove: (c: string) => cls.delete(c) } },
        getElementById: () => null, createElement: node, body: { appendChild: (n: { id?: string }) => added.push(n) },
      },
    });
    return { cls, added, timers, win };
  };
  it("лист грузится — надпись; загрузился — убрана", () => {
    const w = open("?p=e003-0997ece4&lang=ru");
    expect([...w.cls]).toEqual(["pg-wait"]);
    w.win.__pgDone!(true);
    expect([...w.cls]).toEqual([]);
    expect(w.added).toEqual([]);
  });
  it("не загрузился за отведённое время — сообщение с «Обновить»", () => {
    const w = open("?p=e003-0997ece4");
    w.timers[0]!();
    expect(w.added.map((n) => n.id)).toEqual(["pgFail"]);
  });
  it("без листа в адресе (/demo, тур покупателя) — ничего не делает", () => {
    const w = open("?lang=en");
    expect([...w.cls]).toEqual([]);
    expect(w.timers).toEqual([]);
  });
  it("страница сама говорит «готово» и «сбой»", () => {
    expect(html).toContain("if(window.__pgDone)window.__pgDone(true);");
    expect(html).toContain("if(window.__pgDone)window.__pgDone(false);");
  });
});

describe("подпись «пока без модели»", () => {
  const src = cut("const trNoModelNote=", "\n");
  const note = (noMsid: boolean, strategy?: string) => run<boolean>(`${src}\nreturn trNoModelNote(${noMsid},${JSON.stringify({ strategy })});`, {});
  it("коробка без модели — да; ковёр, картина, зеркало (плоскость с фото) — нет; товар с моделью — нет", () => {
    expect(note(true, "opus_box")).toBe(true);
    expect(note(true)).toBe(true);
    expect(note(true, "procedural_plane")).toBe(false);
    expect(note(false, "opus_box")).toBe(false);
  });
  it("оба списка (окно комнаты и «Прогулка») берут одно правило", () => {
    expect(html.match(/trNoModelNote\(box/g)).toHaveLength(2);
    expect(html.match(/пока без модели':/g)).toHaveLength(1);
  });
});

describe("цена у плоскостей с фото", () => {
  const src = cut("const trFlatGoods=", "\n");
  const goods = (strategy: string, price: number | null) =>
    run<boolean>(`${src}\nreturn trFlatGoods(${JSON.stringify({ strategy })},${JSON.stringify({ price })});`, {});
  it("ковёр с ценой — товар; зеркало без цены и коробка — нет", () => {
    expect(goods("procedural_plane", 7690)).toBe(true);
    expect(goods("procedural_plane", null)).toBe(false);
    expect(goods("procedural_plane", 0)).toBe(false);
    expect(goods("opus_box", 7690)).toBe(false);
  });
  it("оба списка берут одно правило; точка перед «В магазин» — только после «Заменить»", () => {
    expect(html.match(/trFlatGoods\(own,a\)/g)).toHaveLength(3);
    expect(html).toContain("own.strategy!=='ceiling_over'&&!box?' · ':''");
  });
});

describe("тесная комната: площадь вдоль, без «м²» или спрятана — но не на двери и не на соседней подписи", () => {
  type Txt = { textContent: string; a: Record<string, string>; setAttribute(k: string, v: unknown): void; removeAttribute(k: string): void; getAttribute(k: string): string | null; getComputedTextLength(): number };
  const txt = (textContent: string): Txt => ({ textContent, a: {},
    setAttribute(k, v) { this.a[k] = String(v); }, removeAttribute(k) { delete this.a[k]; }, getAttribute(k) { return this.a[k] ?? null; },
    getComputedTextLength() { return this.textContent.length * 0.55 * Number(this.a["font-size"] ?? 0.3); } });
  const draw = (w: number, d: number, area = "~2,49 м²", wet: number[][][] = [], rugs: number[][][] = []) => {
    const texts = [txt("Санузел"), txt(area)], tips: { textContent: string }[] = [];
    const g = { querySelector: () => null, appendChild: (n: { textContent: string }) => { tips.push(n); return n; } };
    const r = { id: "wc", x: 0, y: 0, w, d };
    run<void>(`${fn("trInPoly")}\n${cut("function planLabelSteps(", "// PLANTYPO END")}\n${fn("areaPen")}\n${fn("planTypo")}
      planTypo({getScreenCTM:()=>({a:40}),clientWidth:300}, LBL, {rooms:[r],furn:wet,wet,rugs,lines:[]});`, {
      wet, rugs, r, LBL: [{ r, g, cx: w / 2, cy: d / 2, fs: 0.3, k: 1, area: 1, name: "Санузел", texts }], document: { createElementNS: () => ({ textContent: "", setAttribute: () => {} }) },
    });
    return { area: texts[1]!, name: texts[0]!, tips };
  };
  it("узкая высокая — площадь повёрнута вдоль", () => {
    const o = draw(0.5, 3);
    expect(o.area.a.display).toBeUndefined();
    expect(o.area.a.transform).toMatch(/^rotate\(-90 /);
    expect(o.name.a.display).toBe("none");
  });
  it("крошечная — ничего не кладём, имя и площадь остаются подсказкой", () => {
    const o = draw(0.3, 0.3);
    expect([o.name.a.display, o.area.a.display]).toEqual(["none", "none"]);
    expect(o.tips.map((x) => x.textContent)).toEqual(["Санузел, ~2,49 м²"]);
  });
  it("сантехника важнее имени: подпись уходит с ванны, а где некуда — остаётся одна площадь", () => {
    const bath = (d: number) => [[[0, 0], [2, 0], [2, d], [0, d]]];
    const free = draw(2, 1.8, "~2,49 м²", bath(0.8));
    expect([free.name.a.display, free.area.a.display]).toEqual([undefined, undefined]);
    expect(Number(free.name.a.y)).toBeGreaterThan(0.8);
    const tight = draw(2, 1.2, "~2,49 м²", bath(0.7));
    expect([tight.name.a.display, tight.area.a.display]).toEqual(["none", undefined]);
    expect(Number(tight.area.a.y)).toBeGreaterThan(0.7);
  });
  it("ковёр: подпись уходит с него, когда есть куда; ковёр на всю комнату — имя и площадь остаются (e099)", () => {
    const kover = (y1: number) => [[[0, 0], [4, 0], [4, y1], [0, y1]]];
    const mimo = draw(4, 3, "16,6 м²", [], kover(1.8));
    expect(Number(mimo.name.a.y) - Number(mimo.name.a["font-size"])).toBeGreaterThanOrEqual(1.8);
    const ves = draw(4, 3, "16,6 м²", [], kover(3));
    expect([ves.name.a.display, ves.area.a.display]).toEqual([undefined, undefined]);
    expect(ves.name.a.y).toBe(draw(4, 3, "16,6 м²").name.a.y);
  });
  it("e099 «Гостиная»: с ковра — вниз, мимо дверей; мимо дверей и ковра негде — как было (директор 14.12)", () => {
    const box = (x0: number, y0: number, x1: number, y1: number) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    // геометрия листа с живой страницы: комната, мебель, ковёр и двери (проём + петля, конец полотна, свободный конец)
    const r = { id: "p0-r0", x: 1.37, y: 1.43, w: 5.07, d: 4.01 };
    const furn = [box(2.7, 1.75, 4.9, 2.65), box(5.18, 1.88, 6.03, 2.73), box(3.3, 2.85, 4.3, 3.45), box(2.8, 4.84, 4.4, 5.29), box(1.8, 1.8, 2.2, 2.2)];
    const rugs = [box(2.65, 2.55, 4.95, 4.15)];
    const door = (p: number[][]) => ({ kind: "door", pts: p });
    const doors = [door([[1.37, 4.51], [1.37, 3.84], [1.37, 4.51], [2.04, 4.51], [1.37, 3.84]]), door([[6.24, 5.44], [5.42, 5.44], [6.24, 5.44], [6.24, 4.62], [5.42, 5.44]]), door([[6.44, 3.53], [6.44, 4.43], [6.44, 4.43], [7.34, 4.43], [6.44, 3.53]])];
    const e099 = (kovry: number[][][], dveri: unknown[], a = 48.47) => {
      const texts = [txt("Гостиная"), txt("16,6 м²")], g = { querySelector: () => null, appendChild: (n: unknown) => n };
      run<void>(`${fn("trSegDist")}\n${cut("// TRLEAF START", "// TRLEAF END")}\n${cut("function planLabelSteps(", "// PLANTYPO END")}\n${fn("areaPen")}\n${fn("planTypo")}
        planTypo({getScreenCTM:()=>({a:${a}}),clientWidth:300}, LBL, {rooms:[r],furn,rugs,doors,lines:[]});`, {
        r, furn, rugs: kovry, doors: dveri, LBL: [{ r, g, cx: 3.91, cy: 4.12, fs: 0.32, k: 1, area: 1, name: "Гостиная", texts }], document: { createElementNS: () => ({ textContent: "", setAttribute: () => {} }) },
      });
      return texts.map((t) => [Number(t.a.x), Number(t.a.y), Number(t.a["font-size"])]);
    };
    const bylo = e099([], doors, 60), [name, area] = e099(rugs, doors, 60);   // крупный экран: под ковром хватает места
    expect(name![1]! - name![2]!).toBeGreaterThanOrEqual(4.15);   // ниже ковра
    expect(area![1]!).toBeLessThanOrEqual(4.84);                  // и выше тумбы
    expect(name![0]!).toBeLessThan(5.42 - 0.6);                   // не у двери спальни справа и не у двери внизу
    expect(name![2]!).toBeGreaterThanOrEqual(bylo[0]![2]! * 0.75);
    // проём посреди нижней стены, дверь внутрь: полоса под ковром — в её секторе
    const zanyato = [...doors, door([[2.6, 5.44], [4.6, 5.44], [2.6, 5.44], [2.6, 3.44], [4.6, 5.44]])];
    const ostalos = e099(rugs, zanyato);
    expect(ostalos[0]![1]! - ostalos[0]![2]!).toBeLessThan(4.15);
    expect(ostalos).toEqual(e099([], zanyato));
    // 48,47 px/м: щель под ковром 1 см, грубая сетка её не берёт — подпись остаётся как была; начнёт находить — тест скажет
    expect(e099(rugs, doors)).toEqual(e099([], doors));
    expect(e099(rugs, doors, 41.6)).toEqual(e099([], doors, 41.6));   // экран ПК: под ковром не хватает 2 см — как было
  });
  it("чуть уже строки — без «м²»", () => {
    const o = draw(1.35, 0.6);
    expect(o.area.textContent).toBe("~2,49");
    expect(o.area.a.transform).toBeUndefined();
  });
  it("без «м²» карандаш остаётся (TG 5050)", () => {
    const parts: string[] = [];
    const t2 = txt("~2,49 м² ✎") as Txt & { appendChild?: (n: { textContent: string }) => void };
    t2.appendChild = (n) => void parts.push(n.textContent);
    const texts = [txt("Санузел"), t2], r = { id: "wc", x: 0, y: 0, w: 1.6, d: 0.6 };
    run<void>(`${fn("trInPoly")}\n${cut("function planLabelSteps(", "// PLANTYPO END")}\n${fn("areaPen")}\n${fn("planTypo")}
      planTypo({getScreenCTM:()=>({a:40}),clientWidth:300}, LBL, {rooms:[r],furn:[],lines:[]});`, {
      r, LBL: [{ r, g: { querySelector: () => null, appendChild: (n: unknown) => n }, cx: 0.8, cy: 0.3, fs: 0.3, k: 1, area: 1, name: "Санузел", texts }],
      document: { createElementNS: () => ({ textContent: "", setAttribute: () => {} }) },
    });
    expect(parts.join("")).toMatch(/^~2,49( м²)? ✎$/);
  });
});
