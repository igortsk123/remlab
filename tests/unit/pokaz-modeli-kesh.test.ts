import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";

// МОДЕЛИ НА УСТРОЙСТВЕ (Z2, владелец TG 5973–5976): обёртка `fetch` + Cache API по адресу с `?v=` (хеш модели), очередь комнат
// «гостиная → спальня → детская → остальные», «Интерьер» и «3D вид» берут один файл. Блок страницы — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("const MC_PRE="), b = html.indexOf("window.__MC=MC;");
if (a < 0 || b < a) throw new Error("в странице нет блока моделей на устройстве (MC)");
const BLOCK = html.slice(a, b);
const css = readFileSync("tools/etazhi-stranica/pokaz.css", "utf8");

type Room = { id: string; title_ru?: string };
type Opt = { ready?: boolean; ios?: boolean; rooms?: Room[]; saveData?: boolean; touch?: boolean; state?: string; noCaches?: boolean; pre?: boolean; search?: string; vk?: { open: boolean; ready: boolean }; putFails?: boolean; soft?: boolean; force?: boolean; iosOn?: boolean; iosMb?: number };

function stand(o: Opt = {}) {
  const store = new Map<string, Response>();
  const net: string[] = [], asked: string[] = [];
  const cache = {
    match: async (u: string) => store.get(u)?.clone(),
    put: async (u: string, r: Response) => { if (o.putFails) throw new Error("quota"); store.set(u, r); },
    keys: async () => [...store.keys()].map((url) => ({ url })),
    delete: async (k: { url: string }) => store.delete(k.url),
  };
  const win: Record<string, unknown> = {
    __preOnly: !!o.pre, __TOUR_EKRAN: o.iosOn ? { mc_ios: true, mc_ios_mb: o.iosMb } : {}, __vidyKvartiry: o.vk ? { state: () => o.vk } : undefined,
    fetch: async (u: string) => { net.push(String(u)); return new Response(new Uint8Array(1000), { status: 200 }); },
  };
  const rooms = o.rooms ?? [{ id: "kitchen" }, { id: "kids", title_ru: "Детская" }, { id: "living", title_ru: "Гостиная" }, { id: "bedroom", title_ru: "Спальня" }];
  const variants = rooms.map((r) => ({ id: "v-" + r.id, room_id: r.id, items: [{ role: r.id }], decor: [] }));
  const geo: Record<string, Room> = Object.fromEntries(rooms.map((r) => [r.id, r]));
  const LIVE = { ok: (o.ready === false ? null : true) as boolean | null, scene: o.ready === false ? null : {}, force: !!o.force, state: o.state ?? "", probe: null };
  const env = {
    window: win, caches: o.noCaches ? undefined : { open: async () => cache }, location: { href: "https://x.test/test/try-pokaz/t/", origin: "https://x.test", search: o.search ?? "" }, LIVE_SHELL: true,
    MC_IOS: !!o.ios, navigator: { connection: o.saveData ? { saveData: true } : undefined }, LIVE, D: { rooms_geo: geo },
    liveSoftGL: () => !!o.soft, isTouchUI: () => !!o.touch,
    sceneModule: async () => ({ sceneAssetUrls: ({ room }: { room: Room }) => { asked.push(room.id); return { meshes: [`/test/try-pokaz/rt/${room.id}.glb?v=1`, `/test/try-pokaz/rt/${room.id}-lite.glb?v=1`], shell: [`/vendor/${room.id}.webp`] }; } }),
    rtMeshes: async () => ({}), catalogVariants: () => variants, roomIdOf: (v: { room_id: string }) => v.room_id, roomGeoOf: (v: { room_id: string }) => geo[v.room_id],
    variantItems: (v: { items: unknown[] }) => v.items, clone: <T,>(x: T) => JSON.parse(JSON.stringify(x)) as T, in3dDecor: () => true,
    trRoom3d: (r: Room) => r, devFloor: () => null, devWall: () => null,
  };
  const names = Object.keys(env);
  const f = new Function(...names, "fetch", `${BLOCK}; return {MC, mcQueue, mcMine, mcSoon, mcRoomJobs, mcFore, mcPrio};`);
  const api = f(...names.map((n) => (env as Record<string, unknown>)[n]), (...x: unknown[]) => (win.fetch as (...y: unknown[]) => unknown)(...x)) as {
    MC: { dup: number; seen: Set<string>; read: boolean; hit: number; miss: number; put: number; fail: number; bytes: number; state: string; rooms: string[]; ok: boolean; running: boolean };
    mcFore: () => boolean; mcPrio: (id: string) => void; mcQueue: (force?: unknown) => Promise<void>; mcMine: (u: string) => boolean; mcRoomJobs: () => { id: string }[];
  };
  return { ...api, store, net, asked, win, LIVE, fetchW: (u: string, init?: unknown) => (win.fetch as (...y: unknown[]) => Promise<Response>)(u, init) };
}

afterEach(() => { vi.useRealTimers(); });

describe("модели на устройстве: обёртка fetch + Cache API (Z2 в, г)", () => {
  const U = "https://x.test/test/try-pokaz/rt/a.glb?v=1";
  it("первый запрос — сеть и запись; второй (хоть «Интерьер», хоть «3D вид», хоть после обновления страницы) — с устройства, сеть не трогаем", async () => {
    const s = stand();
    const r1 = await s.fetchW(U); expect((await r1.arrayBuffer()).byteLength).toBe(1000);
    await new Promise((r) => setTimeout(r, 5));
    expect(s.net).toHaveLength(1); expect(s.store.has(U)).toBe(true); expect(s.MC.put).toBe(1);
    const r2 = await s.fetchW("/test/try-pokaz/rt/a.glb?v=1"); expect((await r2.arrayBuffer()).byteLength).toBe(1000);
    expect(s.net).toHaveLength(1); expect(s.MC.hit).toBe(1);
  });
  it("модель изменили (другой ?v= того же файла) — прежняя запись снимается, чужие файлы остаются", async () => {
    const s = stand();
    await s.fetchW(U); await s.fetchW("https://x.test/test/try-pokaz/rt/b.glb?v=7"); await new Promise((r) => setTimeout(r, 5));
    await s.fetchW("https://x.test/test/try-pokaz/rt/a.glb?v=2"); await new Promise((r) => setTimeout(r, 10));
    expect([...s.store.keys()].sort()).toEqual(["https://x.test/test/try-pokaz/rt/a.glb?v=2", "https://x.test/test/try-pokaz/rt/b.glb?v=7"]);
  });
  it("не модель с хешем (json, glb без ?v=, чужой сайт, POST) — мимо кэша, как раньше", async () => {
    const s = stand();
    for (const u of ["/rt-meshes.json", "/test/mesh-pilot10/x/model.glb", "https://other.test/rt/a.glb?v=1", "/rt/a.png?v=1"]) await s.fetchW(u);
    expect(s.store.size).toBe(0); expect(s.net).toHaveLength(4);
    expect(s.mcMine("/rt/a.glb?v=1")).toBe(true); expect(s.mcMine("/rt/a.glb")).toBe(false);
  });
  it("не хватило места / записать нельзя — молча, ответ сети отдан", async () => {
    const s = stand({ putFails: true });
    const r = await s.fetchW(U); expect((await r.arrayBuffer()).byteLength).toBe(1000);
    await new Promise((x) => setTimeout(x, 5)); expect(s.MC.fail).toBe(1);
  });
  it("нет Cache API — обёртки нет, страница работает как раньше", () => {
    const s = stand({ noCaches: true }); expect(s.MC.ok).toBe(false);
    expect(s.win.__mcWrapped).toBeUndefined();
  });
});

describe("модели на устройстве: очередь комнат (Z2 б)", () => {
  it("порядок: гостиная → спальня → детская → остальные", () => {
    expect(stand().mcRoomJobs().map((j) => j.id)).toEqual(["living", "bedroom", "kids", "kitchen"]);
  });
  it("очередь обходит все комнаты по порядку и качает только файлы (сеть + запись), без сцены", async () => {
    vi.useFakeTimers();
    const s = stand();
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(20000); await p;
    expect(s.asked).toEqual(["living", "bedroom", "kids", "kitchen"]); expect(s.MC.state).toBe("done");
    expect(s.net.filter((u) => u.includes(".glb"))).toHaveLength(8);
    expect(s.net.findIndex((u) => u.includes("living"))).toBeLessThan(s.net.findIndex((u) => u.includes("bedroom")));
    expect(s.net.findIndex((u) => u.includes("bedroom"))).toBeLessThan(s.net.findIndex((u) => u.includes("kids")));
  });
  it("повторный проход (обновили страницу) — файлы уже на устройстве, по сети только оболочка", async () => {
    vi.useFakeTimers();
    const s = stand();
    let p = s.mcQueue(); await vi.advanceTimersByTimeAsync(20000); await p;
    await vi.advanceTimersByTimeAsync(50);
    s.net.length = 0; s.MC.state = ""; (s.MC as unknown as { done: Set<string> }).done.clear();
    p = s.mcQueue(); await vi.advanceTimersByTimeAsync(20000); await p;
    expect(s.net.filter((u) => u.includes(".glb"))).toHaveLength(0);
  });
  it("сцена строится — очередь ждёт, потом идёт; «Загружаем…» не отнимает канал у сцены", async () => {
    vi.useFakeTimers();
    const s = stand({ state: "warming" });
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(3000);
    expect(s.net).toHaveLength(0);
    s.LIVE.state = "ready"; await vi.advanceTimersByTimeAsync(20000); await p;
    expect(s.net.length).toBeGreaterThan(0);
  });
  it("«экономия трафика» и программный рендер без live=force — ничего заранее", async () => {
    const a1 = stand({ saveData: true }); await a1.mcQueue(); expect(a1.net).toHaveLength(0); expect(a1.asked).toHaveLength(0);
    const a2 = stand({ soft: true }); await a2.mcQueue(); expect(a2.net).toHaveLength(0);
  });
  it("телефон: потолок объёма — дальше не качаем", async () => {
    vi.useFakeTimers();
    const s = stand({ touch: true });
    (s.MC as unknown as { bytes: number }).bytes = 81 * 1048576;
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(5000); await p;
    expect(s.MC.state).toBe("cap"); expect(s.net).toHaveLength(0);
  });
});

describe("очередь моделей — по выбору человека (TG 6268)", () => {
  const komnaty = (net: string[]) => [...new Set(net.filter((u) => u.includes(".glb")).map((u) => /rt\/([a-z]+)/.exec(u)![1]!))];
  it("по умолчанию — гостиная → спальня → детская → остальные", async () => {
    const s = stand(); await s.mcQueue();
    expect(komnaty(s.net)).toEqual(["living", "bedroom", "kids", "kitchen"]);
  });
  it("комната, на которую переключились, — первая; остальные — по прежнему порядку", async () => {
    const s = stand(); s.mcPrio("kitchen"); await s.mcQueue();
    expect(komnaty(s.net)).toEqual(["kitchen", "living", "bedroom", "kids"]);
  });
  it("переключились посреди докачки — следующий файл уже новой комнаты, а не остаток прежней", async () => {
    vi.useFakeTimers();
    const s = stand({ touch: true });                       // телефон: один файл за раз
    const p = s.mcQueue();
    await vi.advanceTimersByTimeAsync(1500);
    const bylo = s.net.filter((u) => u.includes(".glb")).length; expect(bylo).toBeGreaterThan(0);
    s.mcPrio("kids"); s.net.length = 0;
    await vi.advanceTimersByTimeAsync(30000); await p;
    expect(komnaty(s.net)[0]).toBe("kids");
  });
  it("страница и слой связаны: `vid` и `komnata` от оболочки ставят комнату в голову очереди", () => {
    const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
    expect(vid).toContain("mcPrio(want.komnata)");
    expect(vid).toContain("d.type === 'komnata') { if (typeof mcPrio === 'function') mcPrio(d.id); }");
    expect(vid).toContain("mcPrio(s.here)");               // сам перешёл в другую комнату в 3D
  });
});

describe("модели на устройстве: защита от возврата беды (TG 5968/5969/5971)", () => {
  it("блок не строит сцену и не создаёт видеоконтекст — только сеть и диск", () => {
    for (const bad of ["createDemoScene", "getContext", "WebGL", "document.createElement", "iframe"]) expect(BLOCK).not.toContain(bad);
  });
  it("очередь стартует только после готовой сцены (liveReady) и не из «Фото» тура: пока строится и мерится кадр, процессор и канал — сцене (iPhone, TG 6023)", () => {
    expect(html).toMatch(/function liveReady\(sc,cv,room\)\{\n  mcSoon\(\);/);
    const lp = html.slice(html.indexOf("async function livePrefetch()"), html.indexOf("const MC={name"));
    expect(lp).not.toContain("mcSoon");
  });
  it("iPhone/iPad: Cache API и очередь выключены (на устройстве не проверены); везде, кроме них, — включены", () => {
    const s = html.match(/const MC_IOS=.*;/)![0];
    const ios = (ua: string, platform = "", pts = 0) => new Function("navigator", `${s}; return MC_IOS;`)({ userAgent: ua, platform, maxTouchPoints: pts }) as boolean;
    expect(ios("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1")).toBe(true);
    expect(ios("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)")).toBe(true);
    expect(ios("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15", "MacIntel", 5)).toBe(true);   // iPad в режиме «настольного сайта»
    expect(ios("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15", "MacIntel", 0)).toBe(false);
    expect(ios("Mozilla/5.0 (Linux; Android 14) Chrome/120 Mobile")).toBe(false);
    expect(html).toContain("typeof caches.open==='function'&&(!MC_IOS||MC_PRE||MC_IOS_ON)");
    const s1 = stand({ ios: true }); expect(s1.MC.ok).toBe(false); expect(s1.win.__mcWrapped).toBeUndefined();   // iPhone без «подгрузки без сцены» — как в c2e6b7a06
    const s2 = stand({ ios: true, search: "?embed=1&pre=1" }); expect(s2.MC.ok).toBe(true); expect(s2.win.__mcWrapped).toBe(true);   // подгрузка без сцены — разрешена (A4)
  });
  it("сцена не готова (строится, проба кадра) — очередь не стартует и сети не трогает", async () => {
    vi.useFakeTimers();
    const s = stand({ ready: false }); const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(1000); await p;
    expect(s.net).toHaveLength(0); expect(s.asked).toHaveLength(0);
  });
  it("сторож заглушки (директор 16.12, TG 6023): телефон в оболочке показа — 3D НЕ гасится ни медленным кадром, ни «программным рендером» (swiftshader/llvmpipe); вне телефона-в-оболочке и без force — прежнее правило", () => {
    expect(html).toMatch(/const LIVE_SHELL=\/\[\?&\]embed=1\(\?:&\|\$\)\/\.test\(location\.search\)\|\|!!window\.__POKAZ;/);
    const m = html.match(/if\(!LIVE\.force&&(!\(LIVE_SHELL&&isTouchUI\(\)\)&&\(pr\.software\|\|pr\.p95Ms>120\))\)\{/);
    expect(m, "условие выключения 3D по пробе не найдено").not.toBeNull();
    const gasit = (o: { force?: boolean; shell: boolean; touch: boolean; software: boolean; p95: number }) =>
      new Function("LIVE", "LIVE_SHELL", "isTouchUI", "pr", `return !LIVE.force&&${m![1]};`)({ force: !!o.force }, o.shell, () => o.touch, { software: o.software, p95Ms: o.p95 }) as boolean;
    for (const software of [false, true]) for (const p95 of [20, 150, 900]) {                    // телефон в оболочке: заглушки нет НИ при каком кадре и рендере
      expect(gasit({ shell: true, touch: true, software, p95 }), `телефон/оболочка software=${software} p95=${p95}`).toBe(false);
    }
    expect(gasit({ shell: false, touch: true, software: true, p95: 20 })).toBe(true);           // вне оболочки (/demo) правило прежнее
    expect(gasit({ shell: true, touch: false, software: true, p95: 20 })).toBe(true);           // ПК с программным рендером — как было
    expect(gasit({ shell: true, touch: false, software: false, p95: 150 })).toBe(true);
    expect(gasit({ shell: true, touch: false, software: false, p95: 20 })).toBe(false);
    expect(gasit({ force: true, shell: false, touch: false, software: true, p95: 900 })).toBe(false);
    // а заглушка по-прежнему там, где 3D правда нет: сборка сцены упала (нет WebGL) и повторные потери видеоконтекста
    expect(html).toContain("liveOff(String(e&&e.message||e)); return null;}");
    expect(html).toContain("liveOff('видеоконтекст потерян '+LIVE.losses.length+' раза за 2 мин')");
    expect(html).toContain("if(!pre&&(LIVE.ok!==true||!LIVE.scene||LIVE.state==='warming')){mcSoon(); return;}");
  });
  it("«Загружаем…» поверх вида не ловит нажатия: вкладки и «Заменить» работают, «Повторить» — тоже", () => {
    expect(css).toMatch(/\.gruz\{pointer-events:none\}/);
    expect(css).toMatch(/\.gruz button\{pointer-events:auto\}/);
  });
});

describe("модели на устройстве: подгрузка без сцены и общий счёт (A1/A4, владелец TG 6074/6081)", () => {
  const U = "https://x.test/test/try-pokaz/rt/a.glb?v=1";
  it("два одинаковых запроса одновременно («Интерьер» и очередь комнат) — по сети ОДИН, обоим целый ответ", async () => {
    const s = stand();
    const [r1, r2] = await Promise.all([s.fetchW(U), s.fetchW(U)]);
    expect((await r1.arrayBuffer()).byteLength).toBe(1000); expect((await r2.arrayBuffer()).byteLength).toBe(1000);
    expect(s.net).toHaveLength(1); expect(s.MC.dup).toBe(1);
  });
  it("счёт «N из M»: файл с устройства и свежескачанный попадают в MC.seen — плашка не стоит на нуле", async () => {
    const s = stand();
    await s.fetchW(U); await new Promise((r) => setTimeout(r, 5));
    expect(s.MC.seen.has(U)).toBe(true);
    const s2 = stand(); s2.store.set(U, new Response(new Uint8Array(5)));
    await s2.fetchW(U); expect(s2.MC.hit).toBe(1); expect(s2.MC.seen.has(U)).toBe(true);
  });
  it("«Фото» (pre=1): очередь идёт БЕЗ сцены, видеоконтекст не нужен; на iPhone — тоже", async () => {
    vi.useFakeTimers();
    for (const ios of [false, true]) {
      const s = stand({ ready: false, pre: true, ios, search: "?embed=1&pre=1" });
      const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(20000); await p;
      expect(s.asked).toEqual(["living", "bedroom", "kids", "kitchen"]); expect(s.MC.state).toBe("done");
    }
  });
  it("Z30 Ф5: страница агента просит очередь без сцены сама (`mcQueue(true)`) — модели идут до «3D»; без просьбы и без сцены — ждёт сцену, как было", async () => {
    vi.useFakeTimers();
    const s = stand({ ready: false });
    const p = s.mcQueue(true); await vi.advanceTimersByTimeAsync(20000); await p;
    expect(s.asked).toEqual(["living", "bedroom", "kids", "kitchen"]); expect(s.MC.state).toBe("done");
    const s2 = stand({ ready: false });
    const p2 = s2.mcQueue({ didTimeout: false }); await vi.advanceTimersByTimeAsync(20000); await p2;   // `requestIdleCallback(mcQueue)` передаёт объект
    expect(s2.asked).toEqual([]); expect(s2.net).toHaveLength(0);
  });
  it("iPhone открыл «Интерьер» (сцена есть, pre снят) — докачка стоит, сцене не мешаем", async () => {
    vi.useFakeTimers();
    const s = stand({ ios: true, search: "?embed=1&pre=1" });
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(2000); await p;
    expect(s.MC.state).toBe("ios-off"); expect(s.net).toHaveLength(0);
  });
  it("iPhone за выключателем mc_ios (А4, директор 17.12): кэш и очередь — как на остальных, но по одному файлу, с потолком; без выключателя — прежнее", async () => {
    const tur = JSON.parse(readFileSync("tools/scout/rules/tur-ekran.json", "utf8")) as Record<string, unknown>;
    expect(tur.mc_ios).toBe(true); expect(tur.mc_ios_mb).toBe(60);                     // включён для всех 17.12 (владелец TG 6356 №45), потолок 60 МБ
    expect(readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8")).toContain("MC_IOS && !MC_IOS_ON) MC.ok = false");   // «Интерьер» не снимает докачку, когда включено
    vi.useFakeTimers();
    const off = stand({ ios: true, ready: true }); expect(off.MC.ok).toBe(false);          // выключатель не включён — как было
    const dev = stand({ ios: false, iosOn: true }); expect(dev.MC.ok).toBe(true);          // не iPhone — выключатель ничего не меняет
    const s = stand({ ios: true, iosOn: true, touch: true });
    expect(s.MC.ok).toBe(true); expect(s.win.__mcWrapped).toBe(true);                    // Cache API и обёртка включены без «Фото»
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(60000); await p;
    expect(s.MC.state).toBe("done"); expect(s.net.length).toBeGreaterThan(0);              // очередь прошла все комнаты
    expect(s.asked[0]).toBe("living");                                                    // порядок прежний: гостиная первой
  });
  it("ссылка ?mc_ios=1 включает А4 на iPhone только на ней; без параметра и не на iPhone — выкл. (проверка владельцем)", async () => {
    vi.useFakeTimers();
    const on = stand({ ios: true, touch: true, search: "?embed=1&mc_ios=1" });                  // iPhone + ссылка владельца, выключатель в файле выкл.
    expect(on.MC.ok).toBe(true); expect(on.win.__mcWrapped).toBe(true);
    const p = on.mcQueue(); await vi.advanceTimersByTimeAsync(60000); await p;
    expect(on.MC.state).toBe("done"); expect(on.net.length).toBeGreaterThan(0);
    const plain = stand({ ios: true, touch: true, search: "?embed=1" });                         // обычный посетитель iPhone — как было
    expect(plain.MC.ok).toBe(false); expect(plain.win.__mcWrapped).toBeUndefined();
    const other = stand({ ios: true, touch: true, search: "?embed=1&mc_ios=0" });               // не «1» — не включает
    expect(other.MC.ok).toBe(false);
    const notIos = stand({ ios: false, touch: true, search: "?embed=1&mc_ios=1" });             // не iPhone — параметр ничего не меняет (кэш и так включён)
    expect(notIos.MC.ok).toBe(true);
    expect(html).toContain("/[?&]mc_ios=1(?:&|$)/.test(location.search)");
    expect(readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8")).toContain("if (q.get('mc_ios') === '1') p.set('mc_ios', '1');");   // оболочка передаёт параметр в тур
  });
  it("iPhone за выключателем: потолок mc_ios_mb останавливает докачку", async () => {
    vi.useFakeTimers();
    const s = stand({ ios: true, iosOn: true, touch: true, iosMb: 0.0025 });              // ≈ 2,6 КБ: файлы по 1000 байт — 3-го уже не берём
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(60000); await p;
    expect(s.MC.state).toBe("cap"); expect(s.net.length).toBeLessThanOrEqual(4); expect(s.MC.bytes).toBeGreaterThan(2000);
  });
  it("iPhone за выключателем: между файлами пауза — за 1 с не больше 3 файлов (кадрам сцены есть место)", async () => {
    vi.useFakeTimers();
    const s = stand({ ios: true, iosOn: true, touch: true });
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(3000); const n3 = s.net.length;
    await vi.advanceTimersByTimeAsync(60000); await p;
    expect(s.net.length).toBeGreaterThan(n3);
    expect(n3).toBeLessThanOrEqual(6);
  });
  it("передний план грузится («Загружаем» в тур-странице) — очередь ждёт, фоном не спорит за канал", async () => {
    vi.useFakeTimers();
    const vk = { open: true, ready: false };
    const s = stand({ vk });
    expect(s.mcFore()).toBe(true);
    const p = s.mcQueue(); await vi.advanceTimersByTimeAsync(3000);
    expect(s.net).toHaveLength(0);
    vk.ready = true; expect(s.mcFore()).toBe(false);
    await vi.advanceTimersByTimeAsync(20000); await p; expect(s.net.length).toBeGreaterThan(0);
  });
  it("выключатель ?mc=0 — без Cache API, обёртки и очереди (сравнить с прежним поведением)", async () => {
    const s = stand({ search: "?mc=0" }); expect(s.MC.ok).toBe(false); expect(s.MC.read).toBe(false); expect(s.win.__mcWrapped).toBeUndefined();
    await s.mcQueue(); expect(s.net).toHaveLength(0);
  });
});
