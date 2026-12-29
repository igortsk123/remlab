import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleKarta, handleMagaziny, handleTovary, type Deps } from "@/lib/admin/magaziny/handlers";
import { MAGAZINY_FILE, resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";

// Z177-n59г: «из них принято» (model_prinyato) и теги спорных товаров с причиной ({tag, prichina}) + фильтр ?teg=.
// Снимок c3 их пока не отдаёт: нет полей → null / пустой список. Появятся — пойдут в ответ как есть (формат до ответа a5).

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const get = (url: string) => new Request(`https://x.test${url}`);
const HOFF = "900001";
const TG = [{ tag: "спорный-размер", prichina: "габарит из названия не сходится с фото" }];

let tmp: string;
let withTags: Deps;
let ids: string[];
beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "magaziny-tegi-"));
  await fs.copyFile(path.join(FIX, tovaryFile(99272)), path.join(tmp, tovaryFile(99272)));
  const m = JSON.parse(await fs.readFile(path.join(FIX, MAGAZINY_FILE), "utf8")) as { magaziny: Record<string, unknown>[] };
  for (const x of m.magaziny) if (x.mid === 900001) x.model_prinyato = 7;
  await fs.writeFile(path.join(tmp, MAGAZINY_FILE), JSON.stringify(m));
  const t = JSON.parse(await fs.readFile(path.join(FIX, tovaryFile(900001)), "utf8")) as { tovary: Record<string, unknown>[] };
  const ok = t.tovary.filter((x) => typeof x.model_id === "string");
  ids = ok.map((x) => String(x.model_id));
  ok[0]!.tegi = TG;
  ok[1]!.tegi = [...TG, { tag: "дубль", prichina: "тот же товар под другим артикулом" }];
  await fs.writeFile(path.join(tmp, tovaryFile(900001)), JSON.stringify(t));
  withTags = { isAdmin: async () => true, dir: tmp, now: NOW };
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(() => resetSnapshotCache());
const plain: Deps = { isAdmin: async () => true, dir: FIX, now: NOW };

describe("model_prinyato", () => {
  it("снимок не отдаёт — null у магазинов и в итогах (экран: «нет данных»)", async () => {
    const j = magaziniOtvet.parse(await (await handleMagaziny(get("/"), plain)).json());
    expect(j.itogo.model_prinyato).toBeNull();
    expect(j.magaziny.every((x) => x.model_prinyato === null)).toBe(true);
  });
  it("отдаёт у части магазинов — у остальных null, в итогах сумма отданных", async () => {
    const j = magaziniOtvet.parse(await (await handleMagaziny(get("/"), withTags)).json());
    expect(j.magaziny.find((x) => x.id === 900001)!.model_prinyato).toBe(7);
    expect(j.magaziny.filter((x) => x.id !== 900001).every((x) => x.model_prinyato === null)).toBe(true);
    expect(j.itogo.model_prinyato).toBe(7);
  });
});

describe("tegi", () => {
  it("снимок без тегов — у каждого товара пустой список, в магазине тегов нет, у карточки тоже", async () => {
    const j = tovaryOtvet.parse(await (await handleTovary(get("/"), HOFF, plain)).json());
    expect(j.items.length).toBeGreaterThan(0);
    expect(j.items.every((t) => t.tegi.length === 0)).toBe(true);
    expect(j.tegi_v_magazine).toEqual([]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, j.items[0]!.id, plain)).json());
    expect(k.tovar.tegi).toEqual([]);
  });
  it("теги идут в список и карточку как {tag, prichina}; в магазине — счёт по тегам", async () => {
    const j = tovaryOtvet.parse(await (await handleTovary(get("/"), HOFF, withTags)).json());
    const a = j.items.find((t) => t.id === ids[0])!;
    const b = j.items.find((t) => t.id === ids[1])!;
    expect(a.tegi).toEqual(TG);
    expect(b.tegi.map((x) => x.tag)).toEqual(["спорный-размер", "дубль"]);
    expect(j.tegi_v_magazine).toEqual([{ tag: "спорный-размер", n: 2 }, { tag: "дубль", n: 1 }]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, ids[1]!, withTags)).json());
    expect(k.tovar.tegi).toHaveLength(2);
  });
  it("?teg= — только товары с этим тегом; чужой тег — пусто; вместе с другими фильтрами и в CSV; длинный тег — 400", async () => {
    const one = tovaryOtvet.parse(await (await handleTovary(get(`/?teg=${encodeURIComponent("дубль")}`), HOFF, withTags)).json());
    expect(one.items.map((t) => t.id)).toEqual([ids[1]]);
    expect(one.naideno).toBe(1);
    expect(one.vsego).toBeGreaterThan(1);
    const two = tovaryOtvet.parse(await (await handleTovary(get(`/?teg=${encodeURIComponent("спорный-размер")}`), HOFF, withTags)).json());
    expect(two.naideno).toBe(2);
    const none = tovaryOtvet.parse(await (await handleTovary(get("/?teg=нет-такого"), HOFF, withTags)).json());
    expect(none.items).toEqual([]);
    const csv = await (await handleTovary(get(`/?teg=${encodeURIComponent("дубль")}`), HOFF, withTags, true)).text();
    expect(csv.trim().split("\n")).toHaveLength(2);   // заголовок + один товар
    expect((await handleTovary(get(`/?teg=${"я".repeat(65)}`), HOFF, withTags)).status).toBe(400);
  });
  it("не владелец — 404 и с ?teg=", async () => {
    expect((await handleTovary(get("/?teg=дубль"), HOFF, { ...withTags, isAdmin: async () => false })).status).toBe(404);
  });
});
