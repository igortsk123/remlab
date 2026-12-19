import { describe, expect, it } from "vitest";
import { baseSnapshotOf, fromDemoVariant, staleSlots } from "@/lib/configurator/fromDemo";
import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";

const CTX = { apartmentId: "flat215", partnerId: "demo", currency: "RUB" as const, basePrice: 9_578_200 };

const data = {
  room: { w: 439, d: 325, title: "Гостиная 14.4 м²", height_cm: 270,
    openings: [{ kind: "window", wall: "west", offset_cm: 70, width_cm: 150, sill_cm: 85, height_cm: 150 }] },
  variants: [{ id: "set16", title: "Джапанди", style: "джапанди", items: [
    { role: "диван", x: 166.1, y: 280, rot: 180, w: 162, d: 90, h: 79,
      sku: { name: "Диван X", price: 54990, msid: "112923_1", url: "https://xf.gdeslon.ru/cm/x", shop: "divan.ru" } },
    { role: "столик", x: 200, y: 180, rot: 0, w: 80, d: 80, h: 45, sku: { name: "Столик Y", msid: "99272_2", yaw: 180 } },
    { role: "ковёр", x: 200, y: 200, rot: 0, w: 200, d: 150, sku: { name: "Ковёр Z", price: 9291, sid: "r1", img: "img/rug.jpg" } },
    { role: "торшер", x: 40, y: 40, rot: 0, w: 30, d: 30, h: 160, sku: { name: "Без меша" } },
  ], decor: [{ role: "ваза", sku: { name: "Ваза V", price: 2490, msid: "99272_9", w: 20, d: 20, h: 30 } },
             { role: "ваза", sku: { name: "Без размеров", msid: "99272_8" } }] }],
};

describe("мост витрина → конфигуратор", () => {
  // T-20261106-77/2: лампа на тумбе спальни — строка списка, в 3D её нет (`list_only`, `demo_bedroom.LIST_ROLES`): модели у ламп нет
  it("декор «только в списке» в сцену не ставится, даже с моделью и размерами", () => {
    const lamp = { role: "лампа", list_only: true, sku: { name: "Лампа L", price: 1990, msid: "99272_7", w: 15, d: 15, h: 40 } };
    const v = { ...data.variants[0]!, decor: [...data.variants[0]!.decor, lamp] };
    const r = fromDemoVariant({ ...data, variants: [v] }, "set16", CTX);
    expect(r!.apartment.slots.map((s) => s.id).filter((id) => id.startsWith("decor:"))).toEqual(["decor:ваза#0"]);
  });

  it("собирает комнату и мебель того же варианта", () => {
    const r = fromDemoVariant(data, "set16", CTX);
    expect(r).not.toBeNull();
    expect(r!.apartment.rooms).toHaveLength(1);
    expect(r!.apartment.rooms[0]!.w).toBe(439);
    // предмет без меша в сцену не попадает: серая коробка хуже отсутствия; ковёр (фото товара) и ваза с габаритами — товары
    expect(r!.apartment.slots.filter((s) => s.kind === "furniture").map((s) => s.id)).toEqual(["диван#0", "столик#0", "ковёр#0", "decor:ваза#0"]);
    expect(r!.catalogue.options.filter((o) => o.category === "furniture")).toHaveLength(4);
    // стены и пол — свои материалы из паспорта отделки, ПЕРВЫМИ: оболочка не берёт фото ковра (/flat 15.10)
    expect(r!.apartment.slots.filter((s) => s.kind === "surface").map((s) => s.surface).sort()).toEqual(["floor", "wall"]);
    // с фактурой CC0 (render-3d-01) заголовок — «Стены: матовая штукатурка»; без неё (`?finish=0`) — просто «Стены»
    expect(r!.catalogue.materials[0]!.titleRu).toMatch(/^Стены/);
  });

  // demo-05 п.9: ковёр и ваза — в /flat так же, как в окне и в цене
  it("ковёр — плита с фото товара от адреса витрины, с ценой; ваза — настольный декор с ценой", () => {
    const r = fromDemoVariant(data, "set16", { ...CTX, assetBase: "/demo/demo-data.json" })!;
    const rug = r.catalogue.options.find((o) => o.id === "opt:ковёр#0")!;
    expect(rug.price).toBe(9291);
    expect(rug.asset.kind === "kit" && rug.asset.kit).toBe("rug");
    expect(r.catalogue.materials.find((m) => m.id.startsWith("rug:"))!.baseColorUrl).toBe("/demo/img/rug.jpg");
    const vase = r.apartment.slots.find((s) => s.id === "decor:ваза#0")!;
    expect(vase.tabletop).toBe(true);
    expect(r.catalogue.options.find((o) => o.id === "opt:decor:ваза#0")!.price).toBe(2490);
  });

  // T-20261208-41: тур этажей с мебелью по ответу нейросети — у предмета без модели брусок того же размера и на том же месте
  it("метка opus_box: предмет без модели — брусок на своём месте; ковёр без модели — плоский, не брусок", () => {
    const box = { role: "ванна", x: 40, y: 100, rot: 90, w: 170, d: 70, h: 60, strategy: "opus_box", sku: { name: "Ванна" } };
    const rug = { role: "ковёр", x: 200, y: 200, rot: 0, w: 200, d: 150, h: 1, strategy: "opus_box", sku: { name: "Ковёр" } };
    const r = fromDemoVariant({ ...data, variants: [{ ...data.variants[0]!, id: "opus-r1", items: [box, rug], decor: [] }] }, "opus-r1", CTX)!;
    const furniture = r.apartment.slots.filter((s) => s.kind === "furniture");
    expect(furniture.map((s) => s.id)).toEqual(["ванна#0", "ковёр#0"]);
    const flat = r.catalogue.options.find((o) => o.id === "opt:ковёр#0")!;
    expect(flat.asset.kind === "kit" && flat.asset.kit).toBe("rug");
    expect(furniture[0]!.placement).toMatchObject({ x: 40, y: 100, rot: 90, wCm: 170, dCm: 70, hCm: 60 });
    const opt = r.catalogue.options.find((o) => o.id === "opt:ванна#0")!;
    expect(opt.asset.kind === "kit" && opt.asset.kit).toBe("box");
  });

  it("opus_box вида не из списка (кровать, диван, шкаф) — ставится серым бруском на своём месте, не снимается (владелец TG 8026, ❓146)", () => {
    const items = ["кровать", "диван 2", "шкаф", "ванна"].map((role, i) => ({ role, x: 40 + i * 60, y: 100, rot: 0, w: 60, d: 60, h: 60, strategy: "opus_box", sku: { name: role } }));
    const r = fromDemoVariant({ ...data, variants: [{ ...data.variants[0]!, id: "opus-r1", items, decor: [] }] }, "opus-r1", CTX)!;
    const furniture = r.apartment.slots.filter((s) => s.kind === "furniture");
    expect(furniture.map((s) => s.id)).toEqual(["кровать#0", "диван 2#0", "шкаф#0", "ванна#0"]);
    for (const s of furniture) {
      const opt = r.catalogue.options.find((o) => o.id === `opt:${s.id}`)!;
      expect(opt.asset.kind === "kit" && opt.asset.kit).toBe("box");
    }
  });

  it("сохраняет координаты и поворот как есть — конвенции совпадают", () => {
    const r = fromDemoVariant(data, "set16", CTX)!;
    const sofa = r.apartment.slots[0]!;
    expect(sofa.placement).toMatchObject({ x: 166.1, y: 280, rot: 180, wCm: 162, dCm: 90, hCm: 79 });
  });

  it("разворот фронта модели из витрины доезжает до 3D; нет — 0", () => {
    const r = fromDemoVariant(data, "set16", CTX)!;
    const yaw = (i: number) => (r.catalogue.options[i]!.asset as { yawDeg?: number }).yawDeg;
    expect(yaw(0)).toBe(0);
    expect(yaw(1)).toBe(180);
  });

  it("ведёт в магазин партнёрской ссылкой", () => {
    const r = fromDemoVariant(data, "set16", CTX)!;
    expect(r.catalogue.options[0]!.shopUrl).toContain("gdeslon.ru");
  });

  it("квартира — из реестра (id, застройщик, цена), набор — отдельным полем, цены товаров настоящие", () => {
    const r = fromDemoVariant(data, "set16", CTX)!;
    expect(r.apartment).toMatchObject({ id: "flat215", baseVariant: "set16", style: "джапанди", developerId: "demo", basePrice: 9_578_200 });
    expect(r.catalogue.currency).toBe("RUB");
    expect(r.catalogue.options[0]!.price).toBe(54990);
  });

  it("имя места — роль и номер в роли: пересборка с другим порядком не сдвигает выбор", () => {
    const r1 = fromDemoVariant(data, "set16", CTX)!;
    const swapped = { ...data, variants: [{ ...data.variants[0]!, items: [...data.variants[0]!.items].reverse() }] };
    const r2 = fromDemoVariant(swapped, "set16", CTX)!;
    expect(r1.apartment.slots.map((s) => s.id).sort()).toEqual(r2.apartment.slots.map((s) => s.id).sort());
    expect(r1.apartment.slots[0]!.id).toBe("диван#0");
  });

  it("снимок набора: сменилась модель на месте — место помечается, а не подменяется молча", () => {
    const r = fromDemoVariant(data, "set16", CTX)!;
    const snap = baseSnapshotOf(r.apartment, r.catalogue);
    expect(snap).toEqual({ "диван#0": "112923_1", "столик#0": "99272_2", "ковёр#0": "rug:rug:0:r1", "decor:ваза#0": "99272_9" });
    const saved = { version: 3 as const, apartmentId: "flat215", developerId: "demo", selections: {}, placements: {}, baseSnapshot: snap };
    expect(staleSlots(saved, { ...snap, "диван#0": "777_1" })).toEqual(["диван#0"]);
    expect(staleSlots(saved, snap)).toEqual([]);
  });

  it("упаковка: два стула из упаковки «2 шт.» — одна покупка, как в списке витрины", () => {
    const chairs = { ...data, variants: [{ id: "set1", style: "сканди", items: [
      { role: "стул", x: 10, y: 10, rot: 0, w: 45, d: 50, h: 85, sku: { name: "Стул А 2 шт.", price: 9000, pack: 2, msid: "1_1", url: "u" } },
      { role: "стул 2", x: 60, y: 10, rot: 0, w: 45, d: 50, h: 85, sku: { name: "Стул А 2 шт.", price: 9000, pack: 2, msid: "1_1", url: "u" } },
    ] }] };
    const r = fromDemoVariant(chairs, "set1", CTX)!;
    expect(resolveScene(r.apartment, r.catalogue, defaultConfiguration(r.apartment, r.catalogue)).totals.upgrades).toBe(9000);
    // стулья меняются вместе (владелец 30.09): одна группа, одна общая опция
    expect(r.apartment.slots.filter((s) => s.kind === "furniture").map((s) => [s.selectionGroup, s.defaultOptionId])).toEqual([["стул", "opt:стул"], ["стул", "opt:стул"]]);
  });

  // demo-05 п.9: в /flat у предмета — лента замен витрины, как в окне
  it("ленты замен: свой стиль, ближайшие по размеру, с моделью и фото; стулья — доля упаковки на место", () => {
    const feed = (n: number, extra: object) => Array.from({ length: n }, (_, k) => ({ name: `Ф${k}`, sid: `s${k}`, msid: `m${k}`, img: `img/${k}.jpg`,
      w: 150 + k * 10, d: 90, h: 80, price: 10000 + k, url: `u${k}`, shop: "divan.ru", src: "pool", styles: ["джапанди"], ...extra }));
    const withFeeds = { ...data, feeds: { диван: [...feed(14, {}), { name: "Чужой", sid: "x", msid: "mx", img: "i", w: 162, d: 90, h: 80, src: "pool", styles: ["лофт"] }],
      стул: [{ name: "Стул Б 2 шт.", sid: "c1", msid: "mc", img: "img/c.jpg", w: 45, d: 50, h: 85, price: 8000, pack: 2, src: "pool", styles: ["сканди"] }] } };
    const r = fromDemoVariant(withFeeds, "set16", { ...CTX, assetBase: "/demo/demo-data.json" })!;
    const sofa = r.apartment.slots.find((s) => s.id === "диван#0")!;
    expect(sofa.optionIds).toHaveLength(12);                   // текущий + 11 ближайших
    expect(sofa.optionIds).not.toContain("feed:диван:x");      // чужой стиль
    expect(sofa.optionIds[1]).toBe("feed:диван:s1");           // 160×90 — ближе всех к 162×90
    const alt = r.catalogue.options.find((o) => o.id === "feed:диван:s1")!;
    expect(alt).toMatchObject({ price: 10001, listPrice: 10001, previewUrl: "/demo/img/1.jpg", shopUrl: "u1" });
    const chairs = { ...withFeeds, variants: [{ id: "set1", style: "сканди", items: [
      { role: "стул", x: 10, y: 10, rot: 0, w: 45, d: 50, h: 85, sku: { name: "Стул А", price: 5000, msid: "1_1", url: "u" } },
      { role: "стул 2", x: 60, y: 10, rot: 0, w: 45, d: 50, h: 85, sku: { name: "Стул А", price: 5000, msid: "1_1", url: "u" } },
    ] }] };
    const c = fromDemoVariant(chairs, "set1", CTX)!;
    const cfg = defaultConfiguration(c.apartment, c.catalogue);
    expect(resolveScene(c.apartment, c.catalogue, cfg).totals.upgrades).toBe(10000);
    // замена на «2 шт.» обоим стульям — одна упаковка
    const swapped = { ...cfg, selections: { ...cfg.selections, "стул#0": "feed:стул:c1", "стул 2#0": "feed:стул:c1" } };
    expect(resolveScene(c.apartment, c.catalogue, swapped).totals.upgrades).toBe(8000);
    // убрал один стул — упаковку всё равно покупать (Codex 15.10); одна строка сметы на упаковку
    const oneHidden = resolveScene(c.apartment, c.catalogue, { ...swapped, hidden: ["стул 2#0"] });
    expect(oneHidden.totals.upgrades).toBe(8000);
    expect(resolveScene(c.apartment, c.catalogue, swapped).items.filter((i) => i.price > 0)).toHaveLength(1);
    // поддельный подбор с разными стульями в группе — сервер приводит группу к первому месту
    const mixed = { ...cfg, selections: { ...cfg.selections, "стул#0": "feed:стул:c1", "стул 2#0": "opt:стул" } };
    const fixed = resolveScene(c.apartment, c.catalogue, mixed);
    expect(fixed.selections["стул 2#0"]).toBe("feed:стул:c1");
    expect(fixed.totals.upgrades).toBe(8000);
  });

  // demo-18 п.1: форму места мост берёт из расстановки — замена Г-дивана только Г-диваном (той же стороны, если она названа)
  it("ленты замен: на месте углового дивана — только угловые той же стороны, разные модели раньше цветов", () => {
    const sofa = (sid: string, msid: string, extra: object) => ({ name: sid, sid, msid, img: "i", w: 186, d: 151, h: 80, price: 1, src: "pool",
      styles: ["джапанди"], ...extra });
    const corner = { ...data, variants: [{ ...data.variants[0]!, items: [{ ...data.variants[0]!.items[0]!, w: 186, d: 151, corner: true,
      corner_left: false, sku: { name: "Г", sid: "g0", msid: "G" } }] }],
      feeds: { диван: [sofa("п", "P", {}), sofa("г1", "G", { corner: true }), sofa("г2", "G2", { corner: true }),
        sofa("л", "L", { corner: true, corner_left: true }), sofa("пр", "R", { corner: true, corner_left: false })] } };
    const r = fromDemoVariant(corner, "set16", CTX)!;
    expect(r.apartment.slots.find((s) => s.id === "диван#0")!.optionIds.slice(1)).toEqual(["feed:диван:г2", "feed:диван:пр", "feed:диван:г1"]);
  });

  // demo-05 п.8: «Фото» в /flat снимает ракурсами окна — они приходят в данных варианта (`tools/flat3d/demo-cams.mjs`)
  it("ракурсы окна из данных варианта — камеры квартиры с позой v2", () => {
    const withCams = { ...data, variants: [{ ...data.variants[0]!, cams: [{ name: "C1", x: 436, y: 242, rot: -80, fov: 78, pose: 2 },
      { name: "C2", x: 3, y: 43, rot: 144, fov: 72, pose: 2 }] }] };
    const r = fromDemoVariant(withCams, "set16", CTX)!;
    expect(r.apartment.cameras).toEqual([
      { id: "cam1", roomId: "living", titleRu: "Ракурс 1", x: 436, y: 242, rot: -80, fov: 78, pose: 2 },
      { id: "cam2", roomId: "living", titleRu: "Ракурс 2", x: 3, y: 43, rot: 144, fov: 72, pose: 2 },
    ]);
    expect(fromDemoVariant(data, "set16", CTX)!.apartment.cameras).toEqual([]);
  });

  it("три стула из упаковки «2 шт.» — две покупки", () => {
    const three = { ...data, variants: [{ id: "set1", style: "сканди", items: [0, 1, 2].map((k) => ({ role: k ? `стул ${k + 1}` : "стул",
      x: 10 + k * 50, y: 10, rot: 0, w: 45, d: 50, h: 85, sku: { name: "Стул А 2 шт.", price: 9000, pack: 2, msid: "1_1", url: "u" } })) }] };
    const r = fromDemoVariant(three, "set1", CTX)!;
    expect(resolveScene(r.apartment, r.catalogue, defaultConfiguration(r.apartment, r.catalogue)).totals.upgrades).toBe(18000);
  });

  it("неизвестный вариант — null, страница откроет обычную квартиру", () => {
    expect(fromDemoVariant(data, "setX", CTX)).toBeNull();
  });
});

// demo-06: пол от застройщика в /flat — варианты группы карточки опциями пола; доплата — застройщику, не в сертификат
describe("пол от застройщика в /flat", () => {
  it("из карточки flat215: 5 вариантов пола, по умолчанию «в цене», выбор паркета — доплата застройщику отдельно", async () => {
    const { findApartment } = await import("@/lib/partners/registry");
    const { floorChoiceOf, developerSelections, parseOptParam } = await import("@/lib/configurator/source");
    const hit = findApartment("flat215")!;
    const fc = floorChoiceOf(hit)!;
    expect(fc.variants).toHaveLength(5);
    expect(fc.settlement).toBe("developer_surcharge");
    const r = fromDemoVariant(data, "set16", { ...CTX, floorChoice: fc })!;
    const floor = r.apartment.slots.find((s) => s.id === "floor")!;
    expect(floor.optionIds).toHaveLength(5);
    expect(floor.defaultOptionId).toBe("opt:floor:laminate-oak-light");
    // оболочка красится материалом пола по умолчанию — он среди первых материалов каталога
    // (при флаге пола из сканов `data/flat3d/floor-scans.json` — его скан `scan-<id>`, T-20261111-24/2)
    expect(r.catalogue.materials[1]!.id).toMatch(/^(scan-)?laminate-oak-light$/);
    const base = resolveScene(r.apartment, r.catalogue, defaultConfiguration(r.apartment, r.catalogue));
    expect(base.totals.bySettlement.developer_surcharge).toBe(0);
    const sel = developerSelections(hit, r.apartment, parseOptParam("flooring:parquet-herringbone,bad,x:"));
    expect(sel).toEqual({ floor: "opt:floor:parquet-herringbone" });
    const cfg = defaultConfiguration(r.apartment, r.catalogue);
    const sc = resolveScene(r.apartment, r.catalogue, { ...cfg, selections: { ...cfg.selections, ...sel } });
    expect(sc.surfaces.find((s) => s.slotId === "floor")!.material.id).toMatch(/^(scan-)?parquet-herringbone$/);
    expect(sc.totals.bySettlement.developer_surcharge).toBe(86000);
    expect(sc.totals.bySettlement.allowance).toBe(base.totals.bySettlement.allowance);   // сертификат не тронут
    expect(sc.totals.upgrades).toBe(base.totals.upgrades + 86000);
    // чужая группа или вариант — не применяются
    expect(developerSelections(hit, r.apartment, { flooring: "nope" })).toEqual({});
  });

  it("UK-квартира 3D: пол — в пакет (demo-23 шаг 3, TG 878), мебель — в сертификат", async () => {
    const { resolveFlat } = await import("@/lib/configurator/source");
    const f = await resolveFlat("demo-uk-1");
    expect(f.ok).toBe(true);
    if (!f.ok) return;
    const floors = f.catalogue.options.filter((o) => o.category === "flooring");
    expect(floors.length).toBeGreaterThan(0);
    expect(floors.every((o) => o.settlement === "allowance")).toBe(true);
    expect(f.catalogue.options.filter((o) => o.category === "furniture").every((o) => !o.settlement)).toBe(true);
  });
});

// demo-02 приёмка 16.10 п.11б: цветовой вариант на модели семейства — подкраской; мусор в данных подкраску не включает
describe("подкраска цветового варианта", () => {
  it("sku.tint → asset.tintRgb у предмета; неверные значения отбрасываются", async () => {
    const { tintOf } = await import("@/lib/configurator/fromDemo");
    expect(tintOf([0.6, 0.61, 0.59])).toEqual({ tintRgb: [0.6, 0.61, 0.59] });
    expect(tintOf([0.6, 9, 0.5])).toEqual({});
    expect(tintOf("x")).toEqual({});
    const d = structuredClone(data) as unknown as { variants: { items: { sku: Record<string, unknown> }[] }[] };
    d.variants[0]!.items[0]!.sku = { ...d.variants[0]!.items[0]!.sku, tint: [0.6, 0.61, 0.59] };
    const r = fromDemoVariant(d as unknown as typeof data, "set16", CTX)!;
    const sofa = r.catalogue.options.find((o) => o.id === "opt:диван#0")!;
    expect(sofa.asset.kind === "mesh" && sofa.asset.tintRgb).toEqual([0.6, 0.61, 0.59]);
  });
});

// ADR-0298: британский двойник — цены витрины (рубли) пересчитываются по курсу один раз, в мосту
describe("курс показа в мосту", () => {
  it("fxRate пересчитывает цены товаров, лент, ковра и декора с округлением", () => {
    const r = fromDemoVariant(data, "set16", { ...CTX, currency: "GBP", fxRate: 0.0089 })!;
    const sofa = r.catalogue.options.find((o) => o.id === "opt:диван#0")!;
    expect(sofa.price).toBe(Math.round(54990 * 0.0089));
    expect(r.catalogue.options.find((o) => o.id === "opt:ковёр#0")!.price).toBe(Math.round(9291 * 0.0089));
    expect(r.catalogue.currency).toBe("GBP");
  });
  it("/flat британского двойника: каталог в £, пол — в пакет", async () => {
    const { resolveFlat } = await import("@/lib/configurator/source");
    const f = await resolveFlat("demo-uk-215", "set16", async () => data);
    expect(f.ok).toBe(true);
    if (!f.ok) return;
    expect(f.catalogue.currency).toBe("GBP");
    // у двойника британская маска (demo-31): товар витрины × 1.5 к курсу; пол застройщика — в своей валюте, без курса и наценки
    expect(f.catalogue.options.find((o) => o.id === "opt:диван#0")!.price).toBe(Math.round(54990 * 0.0089 * 1.5));
    const floors = f.catalogue.options.filter((o) => o.id.startsWith("opt:floor:"));
    expect(floors.every((o) => o.settlement === "allowance")).toBe(true);
    const { floorChoiceOf } = await import("@/lib/configurator/source");
    const { findApartment } = await import("@/lib/partners/registry");
    expect(floors.map((o) => o.price)).toEqual(floorChoiceOf(findApartment("demo-uk-215")!)!.variants.map((v) => v.price));
  });
});

// demo-07: стены застройщика в /flat — опции места `wall`, акцентная стена «за диваном» считается расчётом сцены
describe("стены от застройщика в /flat", () => {
  it("группа стен (включённая) → 5 опций места wall; ?opt=walls:accent-sage — акцент за диваном, доплата застройщику", async () => {
    const { readFileSync } = await import("node:fs");
    const { findApartment, partners } = await import("@/lib/partners/registry");
    const { finishChoiceOf, developerSelections } = await import("@/lib/configurator/source");
    const raw = [JSON.parse(readFileSync("data/partners/demo.json", "utf8")), JSON.parse(readFileSync("data/partners/demo-uk.json", "utf8"))];
    for (const p of raw) for (const a of p.apartments) for (const g of a.options ?? []) if (g.id === "walls") g.enabled = true;
    const hit = findApartment("flat215", partners(raw))!;
    const wc = finishChoiceOf(hit, "wall")!;
    expect(wc.variants).toHaveLength(5);
    const r = fromDemoVariant(data, "set16", { ...CTX, wallChoice: wc })!;
    expect(r.apartment.slots.find((s) => s.id === "wall")!.optionIds).toHaveLength(5);
    const sel = developerSelections(hit, r.apartment, { walls: "accent-sage" });
    expect(sel).toEqual({ wall: "opt:wall:accent-sage" });
    const cfg = defaultConfiguration(r.apartment, r.catalogue);
    const sc = resolveScene(r.apartment, r.catalogue, { ...cfg, selections: { ...cfg.selections, ...sel } });
    const wall = sc.surfaces.find((s) => s.slotId === "wall")!;
    expect(wall.accent?.material.id).toBe("wall-paint-sage");
    expect(wall.accent?.side).toBe("north");          // диван тестовой расстановки — rot 180 у дальней стены
    expect(sc.totals.bySettlement.developer_surcharge).toBe(15000);
  });
  it("по умолчанию группа стен выключена — в /flat стены по паспорту", async () => {
    const { findApartment } = await import("@/lib/partners/registry");
    const { finishChoiceOf } = await import("@/lib/configurator/source");
    expect(finishChoiceOf(findApartment("flat215")!, "wall")).toBeUndefined();
  });
});

// demo-18 п.2: у места ковра — лента ковров стиля; выбор меняет фото, цену и размер плиты
describe("мост витрина → конфигуратор: замены ковра", () => {
  const rug = (sid: string, w: number, d: number, extra: object = {}) => ({ name: `Ковёр ${sid}`, sid, msid: sid, img: `img/${sid}.jpg`,
    w, d, h: 1, price: 5000 + w, url: `u${sid}`, shop: "divan.ru", src: "pool", styles: ["джапанди"], ...extra });
  const withRugs = { ...data, feeds: { ковёр: [rug("r1", 200, 150), rug("a", 230, 160), rug("b", 200, 140), rug("short", 180, 140),
    rug("loft", 230, 160, { styles: ["лофт"] }), rug("nophoto", 230, 160, { img: undefined })] } };

  it("варианты ковра — своего стиля, с фото, длинная сторона не короче дивана, без текущего", () => {
    const r = fromDemoVariant(withRugs, "set16", { ...CTX, assetBase: "/demo/demo-data.json" })!;
    const slot = r.apartment.slots.find((s) => s.id === "ковёр#0")!;
    // диван 162: «short» 180 проходит; чужой стиль, без фото и текущий (r1) — нет; ближе по размеру — раньше
    expect(slot.optionIds).toEqual(["opt:ковёр#0", "feed:ковёр:b", "feed:ковёр:short", "feed:ковёр:a"]);
    const a = r.catalogue.options.find((o) => o.id === "feed:ковёр:a")!;
    expect(a).toMatchObject({ price: 5230, previewUrl: "/demo/img/a.jpg", shopUrl: "ua", descRu: "230×160 см" });
    expect(a.asset).toMatchObject({ kind: "kit", kit: "rug", wCm: 230, dCm: 160 });
    const mat = r.catalogue.materials.find((m) => m.id === (a.asset.kind === "kit" ? a.asset.materials.body : ""))!;
    expect(mat).toMatchObject({ baseColorUrl: "/demo/img/a.jpg", tileCm: [230, 160], surfaces: ["rug"] });
    // срез белого поля (`wall_art.annotate_crop`): плита красится срезом, карточка показывает плитку; нет среза — как было
    const cut = { ...withRugs, feeds: { ковёр: [rug("a", 230, 160, { img_art: "img/a-art.jpg" }), rug("b", 200, 140)] },
      variants: [{ ...data.variants[0]!, items: data.variants[0]!.items.map((it) => (it.role === "ковёр" ? { ...it, sku: { ...it.sku, img_art: "img/rug-art.jpg" } } : it)) }] };
    const c = fromDemoVariant(cut, "set16", { ...CTX, assetBase: "/demo/demo-data.json" })!;
    const body = (id: string) => { const o = c.catalogue.options.find((x) => x.id === id)!; return c.catalogue.materials.find((m) => m.id === (o.asset.kind === "kit" ? o.asset.materials.body : ""))!; };
    expect(body("opt:ковёр#0").baseColorUrl).toBe("/demo/img/rug-art.jpg");
    expect(body("feed:ковёр:a").baseColorUrl).toBe("/demo/img/a-art.jpg");
    expect(body("feed:ковёр:b").baseColorUrl).toBe("/demo/img/b.jpg");
    expect(c.catalogue.options.find((o) => o.id === "feed:ковёр:a")!.previewUrl).toBe("/demo/img/a.jpg");
    // диван шире ковра — ковёр не короче дивана (контракт зонного ковра)
    const wide = { ...withRugs, variants: [{ ...data.variants[0]!, items: data.variants[0]!.items.map((it) => (it.role === "диван" ? { ...it, w: 210 } : it)) }] };
    const w = fromDemoVariant(wide, "set16", CTX)!;
    expect(w.apartment.slots.find((s) => s.id === "ковёр#0")!.optionIds).toEqual(["opt:ковёр#0", "feed:ковёр:a"]);
  });

  it("выбор ковра меняет размер плиты (вдоль длинной стороны места), фото и цену", () => {
    const turned = { ...withRugs, variants: [{ ...data.variants[0]!,
      items: data.variants[0]!.items.map((it) => (it.role === "ковёр" ? { ...it, w: 150, d: 200, rot: 90 } : it)) }] };
    const r = fromDemoVariant(turned, "set16", CTX)!;
    const cfg = defaultConfiguration(r.apartment, r.catalogue);
    const at = (sel: Record<string, string>) => resolveScene(r.apartment, r.catalogue, { ...cfg, selections: { ...cfg.selections, ...sel } });
    const base = at({});
    const rug0 = base.items.find((i) => i.slotId === "ковёр#0")!;
    expect(rug0.placement).toMatchObject({ wCm: 150, dCm: 200, rot: 90 });
    const sw = at({ "ковёр#0": "feed:ковёр:a" });
    const rug1 = sw.items.find((i) => i.slotId === "ковёр#0")!;
    // место стоит длинной стороной по d — ковёр 230×160 ложится так же, центр и поворот места не меняются
    expect(rug1.placement).toMatchObject({ wCm: 160, dCm: 230, rot: 90, x: rug0.placement.x, y: rug0.placement.y });
    expect(rug1.asset.kind === "kit" && rug1.asset.materials.body).toBe("rug:feed:a");
    expect(sw.totals.upgrades - base.totals.upgrades).toBe(5230 - 9291);
  });

  // T-115/3: ковры спальни в ленте приходят с `h: null` (плоский товар). Ковёр — плита-«кит» с фото на плоскости (не меш по msid):
  // подпись «Д×Ш см» и размер плиты — из w/d, высота нигде не нужна; без высоты замены не пропадают и не дают «×0 см», NaN, null
  it("ковёр спальни без высоты (h = null): варианты есть, подпись без высоты, плита — по w/d, без NaN", () => {
    const flat = (sid: string, w: number, d: number) => rug(sid, w, d, { h: null, styles: ["минимализм"] });
    const bedItems = [{ role: "кровать", x: 100, y: 100, rot: 0, w: 160, d: 200, h: 50, sku: { name: "Кровать", msid: "bed1" } },
      { role: "ковёр", x: 200, y: 200, rot: 0, w: 300, d: 200, strategy: "procedural_plane",
        sku: { name: "Ковёр cur", price: 7000, sid: "cur", msid: "cur", img: "img/cur.jpg" } }];
    const bed = { ...data, variants: [{ id: "bedroom-2-minimal", title: "Минимализм", style: "минимализм", room_id: "bedroom-2", items: bedItems, decor: [] }],
      feeds: { "bedroom:ковёр": [flat("cur", 300, 200), flat("a", 300, 200), flat("b", 220, 150)] } };
    const r = fromDemoVariant(bed as never, "bedroom-2-minimal", { ...CTX, assetBase: "/demo/demo-data.json" })!;
    const slot = r.apartment.slots.find((s) => s.id.endsWith("ковёр#0"))!;
    expect(slot.optionIds.slice(1)).toHaveLength(2);
    for (const oid of slot.optionIds) {
      const o = r.catalogue.options.find((x) => x.id === oid)!;
      expect(o.descRu).toMatch(/^\d+×\d+ см$/);
      expect(o.asset).toMatchObject({ kind: "kit", kit: "rug" });
      expect(o.asset).not.toHaveProperty("hCm");
    }
    const cfg = defaultConfiguration(r.apartment, r.catalogue);
    const sw = resolveScene(r.apartment, r.catalogue, { ...cfg, selections: { ...cfg.selections, [slot.id]: slot.optionIds[1]! } });
    const p = sw.items.find((i) => i.slotId === slot.id)!.placement;
    expect([p.wCm, p.dCm, p.x, p.y].every((n) => Number.isFinite(n) && n !== 0)).toBe(true);
  });

  // T-20261107-25/9 (план dims-effective-01): у стульев К2 глубина каталога — копия ширины; сцена берёт глубину по мешу (`d`),
  // подпись «Ш×Г×В» покупателю — каталожную (`d_catalog`), как у магазина
  it("стул К2: место и модель — по глубине сцены, подпись — каталожная глубина; без d_catalog — как раньше", () => {
    const k2 = { ...data, feeds: { стул: [{ name: "Стул Б", sid: "k2", msid: "mk2", img: "img/k2.jpg", w: 49, d: 54, d_catalog: 49,
      h: 82, price: 3000, src: "pool", style: "сканди", styles: ["сканди"] }] },
    variants: [{ id: "set1", style: "сканди", items: [
      { role: "стул", x: 10, y: 10, rot: 0, w: 49, d: 54, d_catalog: 49, h: 82, sku: { name: "Стул А", price: 5000, msid: "1_1", url: "u" } },
      { role: "столик", x: 200, y: 180, rot: 0, w: 80, d: 60, h: 45, sku: { name: "Столик Y", msid: "99272_2" } },
    ] }] };
    const r = fromDemoVariant(k2, "set1", CTX)!;
    const chair = r.apartment.slots.find((s) => s.id === "стул#0")!;
    expect(chair.placement).toMatchObject({ wCm: 49, dCm: 54, hCm: 82 });
    const own = r.catalogue.options.find((o) => o.titleRu === "Стул А")!;
    expect(own.descRu).toBe("49×49×82 см");
    const alt = r.catalogue.options.find((o) => o.id === "feed:стул:k2")!;
    expect(alt.descRu).toBe("49×49×82 см");
    expect(alt.asset).toMatchObject({ kind: "mesh", meshId: "mk2", wCm: 49, dCm: 54, hCm: 82 });
    expect(r.catalogue.options.find((o) => o.titleRu === "Столик Y")!.descRu).toBe("80×60×45 см");
  });
});
