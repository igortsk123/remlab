import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { tovarKartaOtvet, type Itog } from "@/contracts/magaziny";
import { handleKarta, type Deps } from "@/lib/admin/magaziny/handlers";
import { prichinaBraka, type ProverkaStore, type ProverkaZapis } from "@/lib/admin/magaziny/proverka";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Z177-n59р: причина «Брака» («Что не так») видна на карточке товара — «Брак: <причина>» под плашкой, и сразу после отметки, и после перезагрузки.
// Запись шла и раньше (comment → pressMark → mesh_audit_decisions.comment); не хватало ЧТЕНИЯ: chitat → ProverkaZapis.comment → proverka.brak_comment карточки → экран.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const src = (f: string) => readFileSync(f, "utf8");

// База подменена: первый запрос (карточки магазина) и второй (журнал решений, новыми сверху) отдают заданные строки. Порядок «новыми сверху» в SQL — `order by id desc`.
const hoisted = vi.hoisted(() => ({ items: [] as unknown[], resheniya: [] as unknown[], zaprosy: [] as string[], DEC: Symbol("decisions") }));
vi.mock("@/lib/db", async () => {
  const schema = await import("@/db/schema");
  return {
    db: () => ({
      select: () => ({
        from: (tbl: unknown) => {
          const rows = tbl === schema.meshAuditDecisions ? hoisted.resheniya : hoisted.items;
          hoisted.zaprosy.push(tbl === schema.meshAuditDecisions ? "reshenia" : "karty");
          const b: Record<string, unknown> = {};
          for (const m of ["where", "orderBy", "limit"]) b[m] = () => b;
          b.then = (res: (v: unknown) => unknown) => res(rows);
          return b;
        },
      }),
    }),
  };
});
const { meshStore } = await import("@/lib/admin/magaziny/proverka-store-mesh");
const { ProverkaView, ProverkaPanel } = await import("@/components/admin/magaziny/ProverkaPanel");

const R = (generationKey: string, comment: string | null) => ({ generationKey, comment });

describe("prichinaBraka — какую причину показать", () => {
  it("последнее НЕПУСТОЕ по этой модели; журнал — новыми сверху", () => {
    expect(prichinaBraka("brak", "g2", [R("g2", "Кривые ножки"), R("g2", "Не тот цвет")])).toBe("Кривые ножки");
    expect(prichinaBraka("brak", "g2", [R("g2", null), R("g2", "  "), R("g2", "Не тот цвет")])).toBe("Не тот цвет");
  });
  it("решения по ДРУГОЙ модели (прошлое поколение) не берём", () => {
    expect(prichinaBraka("brak", "g2", [R("g1", "Старая причина")])).toBeNull();
    expect(prichinaBraka("brak", "g2", [R("g2", "Новая"), R("g1", "Старая")])).toBe("Новая");
  });
  it("только при браке/замене: проверен, не брак, ждёт — null", () => {
    for (const itog of ["proveren", "ne_brak", "ozhidaet", undefined] as (Itog | undefined)[]) expect(prichinaBraka(itog, "g", [R("g", "Причина")])).toBeNull();
    expect(prichinaBraka("zamena", "g", [R("g", "Причина")])).toBe("Причина");
  });
  it("разметка и управляющие знаки снимаются, длина ≤300, пусто → null", () => {
    expect(prichinaBraka("brak", "g", [R("g", "<b>Кривые</b> <script>x()</script>ножки\n\tцвет")])).toBe("Кривые x() ножки цвет");
    expect(prichinaBraka("brak", "g", [R("g", "а".repeat(500))])?.length).toBe(300);
    expect(prichinaBraka("brak", "g", [R("g", "<br>")])).toBeNull();
    expect(prichinaBraka("brak", "g", [])).toBeNull();
  });
});

const item = (id: number, over: Record<string, unknown> = {}) => ({
  id, sku: `900001:${id}`, generationKey: `gk-${id}`, status: "ok", mark: null as string | null, markWasBad: false, markBy: "+7 *** **-45", markAt: new Date("2026-12-30T05:00:00Z"), updatedAt: new Date("2026-12-30T05:00:00Z"), ...over,
});

describe("chitat (адаптер приёмки мешей) — причина из журнала решений", () => {
  beforeEach(() => { hoisted.items = []; hoisted.resheniya = []; hoisted.zaprosy = []; });
  it("брак: comment из решения ЭТОЙ модели; проверен и ждёт — без причины", async () => {
    hoisted.items = [item(1, { mark: "bad", status: "redo_requested" }), item(2, { mark: "ok" }), item(3), item(4, { mark: "bad", status: "redo_requested" })];
    hoisted.resheniya = [{ itemId: 1, ...R("gk-1", "Кривые ножки") }, { itemId: 1, ...R("gk-1-old", "Старая") }, { itemId: 4, ...R("gk-4", null) }];
    const z = (await meshStore.chitat(900001))!;
    expect(z.get("900001_1")).toMatchObject({ status: "brak", itog: "brak", comment: "Кривые ножки" });
    expect(z.get("900001_2")).toMatchObject({ status: "proveren", comment: null });
    expect(z.get("900001_3")).toMatchObject({ status: "ozhidaet", comment: null });
    expect(z.get("900001_4")).toMatchObject({ status: "brak", comment: null });   // брак без причины — «по желанию»
  });
  it("замена (переделки кончились) — причина тоже; журнал читаем одним запросом на магазин, а без брака — не читаем вовсе", async () => {
    hoisted.items = [item(5, { status: "replace_needed", mark: "bad" }), item(6, { mark: "bad", status: "redo_requested" })];
    hoisted.resheniya = [{ itemId: 5, ...R("gk-5", "Фото не то") }, { itemId: 6, ...R("gk-6", "Цвет") }];
    const z = (await meshStore.chitat(900001))!;
    expect(z.get("900001_5")).toMatchObject({ itog: "zamena", comment: "Фото не то" });
    expect(hoisted.zaprosy).toEqual(["karty", "reshenia"]);
    hoisted.zaprosy = [];
    hoisted.items = [item(7, { mark: "ok" })];
    await meshStore.chitat(900001);
    expect(hoisted.zaprosy).toEqual(["karty"]);
  });
  it("«Не брак» (ок поверх брака, переделки нет) — причина уходит", async () => {
    hoisted.items = [item(8, { mark: "ok", markWasBad: true })];
    hoisted.resheniya = [{ itemId: 8, ...R("gk-8", "Была причина") }];
    expect((await meshStore.chitat(900001))!.get("900001_8")).toMatchObject({ itog: "ne_brak", comment: null });
  });
});

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const HOFF = "900001";
const MODEL = `${HOFF}_80412311`;
type Z = ProverkaZapis & { itog: Itog; gk: string };
const zapis = (over: Partial<Z>): Z => ({ status: "brak", itog: "brak", kto: "+7 *** **-45", kogda: "2026-12-30T05:00:00.000Z", gk: `gk-${MODEL}-1`, ...over });
const karta = async (z: Z) => {
  const store = { async chitat() { return new Map([[MODEL, z]]); } } as unknown as ProverkaStore;
  const d: Deps = { isAdmin: async () => true, dir: FIX, now: Date.parse("2026-12-30T05:30:00Z"), store, kto: () => "x", dopusk: { isAdmin: async () => true, isOwner: () => true, limit: async () => null } };
  return tovarKartaOtvet.parse(await (await handleKarta(new Request("https://x.test/"), HOFF, MODEL, d)).json()).tovar;
};

describe("карточка товара: proverka.brak_comment", () => {
  beforeEach(() => resetSnapshotCache());
  it("при браке — причина из хранилища; после «Не брак»/«Проверен» — null; без причины — null", async () => {
    expect((await karta(zapis({ comment: "Кривые ножки" }))).proverka).toMatchObject({ brak_comment: "Кривые ножки" });
    expect((await karta(zapis({ comment: null }))).proverka?.brak_comment).toBeNull();
    expect((await karta(zapis({ status: "proveren", itog: "ne_brak", comment: "Осталась от прошлого" }))).proverka?.brak_comment).toBeNull();
    expect((await karta(zapis({ status: "proveren", itog: "proveren" }))).proverka?.brak_comment).toBeNull();
  });
});

describe("экран: «Брак: <причина>» под плашкой", () => {
  const view = (over: Record<string, unknown>) => html(createElement(ProverkaView, { status: "ozhidaet_peredelki", itog: "brak", gk: "g", rol: "vladelec", ask: null, msg: null, busy: false, onAsk: () => {}, onYes: () => {}, onNo: () => {}, ...over }));
  it("видна при браке и замене; текст, не разметка", () => {
    expect(view({ prichina: "Кривые ножки" })).toContain("Брак: Кривые ножки");
    expect(view({ prichina: "Кривые ножки", itog: "zamena" })).toContain('data-testid="prichina-braka"');
    const xss = view({ prichina: "<img src=x onerror=alert(1)>" });
    expect(xss).not.toContain("<img");
    expect(xss).toContain("&lt;img");
  });
  it("нет причины / не брак / проверен — строки нет", () => {
    expect(view({ prichina: null })).not.toContain("prichina-braka");
    expect(view({ prichina: "" })).not.toContain("prichina-braka");
    expect(view({ prichina: "Осталась", status: "proveren", itog: "proveren" })).not.toContain("prichina-braka");
    expect(view({ prichina: "Осталась", status: "proveren", itog: "ne_brak" })).not.toContain("prichina-braka");
  });
  it("и у сотрудника (без кнопок) причина видна: это сведение, не действие", () => {
    expect(view({ prichina: "Кривые ножки", rol: "sotrudnik" })).toContain("Брак: Кривые ножки");
  });
  it("панель показывает причину из карточки с первого кадра (после перезагрузки)", () => {
    const h = html(createElement(ProverkaPanel, { mid: 900001, id: MODEL, status: "ozhidaet_peredelki", itog: "brak", gk: "g", prichina: "Не тот цвет", rol: "vladelec" }));
    expect(h).toContain("Брак: Не тот цвет");
  });
  it("карточка передаёт proverka.brak_comment в панель; сразу после отметки причина берётся из поля «Что не так»", () => {
    expect(src("components/admin/magaziny/ProductView.tsx")).toContain("prichina={t.proverka?.brak_comment ?? null}");
    const panel = src("components/admin/magaziny/ProverkaPanel.tsx");
    expect(panel).toContain('if (r.msg?.kind === "ok") setPrichina(d === "brak"');
    expect(panel).toContain("kommentarOf(comment)");
  });
});

describe("причина до и после перезагрузки выглядит одинаково (c5j: «<b>x</b>» сразу и «x» потом)", () => {
  it("kommentarOf (экран, сразу после отметки) = ochistitKomment (сервер, при записи и чтении)", async () => {
    const { kommentarOf } = await import("@/components/admin/magaziny/proverka");
    const { ochistitKomment } = await import("@/lib/admin/magaziny/proverka");
    for (const raw of ["<b>x</b> тест", "  Кривые   ножки \n цвет ", "<br>", "<script>a()</script>б", "а < б > в", "ж\u0000з\ty", "я".repeat(450), "", "   "]) expect(kommentarOf(raw), JSON.stringify(raw)).toBe(ochistitKomment(raw));
    expect(kommentarOf("<b>x</b> тест")).toBe("x тест");
    expect(kommentarOf("<br>")).toBeUndefined();
    expect(kommentarOf("я".repeat(450))?.length).toBe(300);
  });
});
