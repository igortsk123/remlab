import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleFidy, handleKarta, handleMagaziny, handleTovary, type Deps } from "@/lib/admin/magaziny/handlers";
import { FIDY_FILE, TOVARY_FILE, resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Ручки «Каталог → Магазины» (Z177-n59a) на примерах снимка из tests/fixtures/magaziny: списки, фильтры, страницы, карточка, права, пустой и битый снимок.
// Вход владельца подставляем (без базы); настоящая cookie + настоящая ручка — в magaziny-db.test.ts (нужна Postgres).

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T15:00:00Z");
const admin: Deps = { isAdmin: async () => true, dir: FIX, now: NOW };
const stranger: Deps = { ...admin, isAdmin: async () => false };
const get = (url: string) => new Request(`https://x.test${url}`);
const HOFF = "900001";

let tmp: string;
beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "magaziny-"));
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(() => resetSnapshotCache());

/** Своя папка снимка: копия примеров, у товаров — `n` лишних строк hoff (для страниц). */
async function dirWith(name: string, extra = 0): Promise<string> {
  const dir = path.join(tmp, name);
  await fs.mkdir(dir, { recursive: true });
  await fs.copyFile(path.join(FIX, FIDY_FILE), path.join(dir, FIDY_FILE));
  const t = JSON.parse(await fs.readFile(path.join(FIX, TOVARY_FILE), "utf8")) as { tovary: Record<string, unknown>[] };
  const base = t.tovary[0]!;
  for (let i = 0; i < extra; i++) t.tovary.push({ ...base, external_id: `gen-${i}`, name: `Тумба ${String(i).padStart(3, "0")}`, article: `T-${i}` });
  await fs.writeFile(path.join(dir, TOVARY_FILE), JSON.stringify(t));
  return dir;
}

describe("права", () => {
  it("не владелец — 404 на всех ручках, без намёка на содержимое", async () => {
    for (const r of [
      await handleMagaziny(get("/api/admin/magaziny"), stranger),
      await handleFidy(get("x"), HOFF, stranger),
      await handleTovary(get("/x"), HOFF, stranger),
      await handleTovary(get("/x"), HOFF, stranger, true),
      await handleKarta(get("/x"), HOFF, `${HOFF}_80412311`, stranger),
    ]) {
      expect(r.status).toBe(404);
      expect(await r.text()).toBe("Not found");
    }
  });
});

describe("GET /magaziny", () => {
  it("плитки и список по примерам: статусы, «требуют внимания», не годны из товаров", async () => {
    const r = await handleMagaziny(get("/"), admin);
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("no-store");
    const b = magaziniOtvet.parse(await r.json());
    expect(b.itogo).toEqual({ tovarov: 23009 + 11750 + 9975 + 3, v3d: 2420, trebuyut_vnimaniya: 2 });
    // сверху — требующие внимания (карантин, затем устарел), дальше по числу товаров
    expect(b.magaziny.map((m) => [m.domain, m.status])).toEqual([
      ["hoff.ru", "Карантин"],
      ["h-f-l.ru", "Устарел"],
      ["tvoydom.ru", "Успех"],
      ["divan.ru", "Успех"],
    ]);
    const hoff = b.magaziny[0]!;
    expect(hoff).toMatchObject({ id: 900001, tovarov: 23009, v3d: 0, nalichie: 16774, ne_godny: 3, fidov: 1, ssylka_sait: "https://hoff.ru", obnovlen: "2026-12-28T13:13:00Z" });
    expect(b.magaziny.find((m) => m.domain === "divan.ru")!.ne_godny).toBe(1);
  });

  it("свежесть: снимок моложе срока — не устарел; фиды старше 3 ч — устарел", async () => {
    const fresh = magaziniOtvet.parse(await (await handleMagaziny(get("/"), admin)).json());
    expect(fresh.svezhest).toEqual({ fidy: "2026-12-29T14:03:00Z", tovary: "2026-12-29T03:30:00Z", fidy_stale_after_h: 3, tovary_stale_after_h: 30, ustarel: false });
    const late = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, now: Date.parse("2026-12-29T17:30:00Z") })).json());
    expect(late.svezhest.ustarel).toBe(true);
  });

  it("пустая папка и битый файл: 200, пустой список, устарел; ручка не падает", async () => {
    const empty = await dirWith("pusto");
    await fs.writeFile(path.join(empty, FIDY_FILE), "{ не json");
    await fs.writeFile(path.join(empty, TOVARY_FILE), JSON.stringify({ snyat: 5 }));
    for (const dir of [path.join(tmp, "net-takoj-papki"), empty]) {
      resetSnapshotCache();
      const r = await handleMagaziny(get("/"), { ...admin, dir });
      expect(r.status).toBe(200);
      const b = magaziniOtvet.parse(await r.json());
      expect(b.magaziny).toEqual([]);
      expect(b.itogo).toEqual({ tovarov: 0, v3d: 0, trebuyut_vnimaniya: 0 });
      expect(b.svezhest).toMatchObject({ fidy: null, tovary: null, ustarel: true });
    }
  });

  it("файл заменили — следующий запрос видит новые данные (кэш по размеру и времени)", async () => {
    const dir = await dirWith("smena");
    const before = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, dir })).json());
    expect(before.magaziny).toHaveLength(4);
    const f = JSON.parse(await fs.readFile(path.join(dir, FIDY_FILE), "utf8")) as { fidy: unknown[]; snyat: string };
    f.fidy = f.fidy.slice(0, 1);
    f.snyat = "2026-12-29T14:30:00Z";
    await fs.writeFile(path.join(dir, FIDY_FILE), JSON.stringify(f));
    const after = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, dir })).json());
    expect(after.magaziny).toHaveLength(1);
    expect(after.svezhest.fidy).toBe("2026-12-29T14:30:00Z");
  });
});

describe("GET /magaziny/[mid]/fidy", () => {
  it("карантин: доля, порог, история, последний успешный", async () => {
    const b = fidyOtvet.parse(await (await handleFidy(get("/"), HOFF, admin)).json());
    expect(b.fidy).toHaveLength(1);
    expect(b.fidy[0]).toMatchObject({
      id: "900001-1", url: null, itog: "shrunk", karantin: true, magazin: 900001, vzyato: 27845, prinyato: 11131, dolya_pct: 66.4, porog_pct: 70, tovarov: 23009,
      poslednij_uspeshnyj: { kogda: "2026-12-28T13:13:00Z", prinyato: 16774 },
    });
    expect(b.fidy[0]!.istoriya.map((h) => h.data)).toEqual(["2026-12-27", "2026-12-28", "2026-12-29"]);
  });

  it("неизвестный и кривой номер магазина — 404", async () => {
    for (const mid of ["5", "abc", "1;drop", "", "0900001x"]) expect((await handleFidy(get("/"), mid, admin)).status).toBe(404);
  });
});

describe("GET /magaziny/[mid]/tovary", () => {
  const list = async (qs = "", deps: Deps = admin, mid = HOFF) => {
    const r = await handleTovary(get(`/api/admin/magaziny/${mid}/tovary${qs}`), mid, deps);
    return { r, b: r.status === 200 ? tovaryOtvet.parse(await r.json()) : null };
  };

  it("без фильтров: только товары этого магазина, битая строка пропущена, 5 стадий у каждого", async () => {
    const { b } = await list();
    expect(b!).toMatchObject({ magazin: { id: 900001, domain: "hoff.ru" }, naideno: 6, vsego: 6, page: 1, per_page: 50, stranic: 1 });
    expect(b!.items.map((t) => t.id)).toEqual(["900001_80412311", "900001_80455120", "900001_70001", "900001_70002", "900001_70003", "900001_70004"]);
    for (const t of b!.items) expect(t.put3d.map((s) => s.stadiya)).toEqual(["vybor", "zagruzka", "gabarity", "stili", "model"]);
    expect(b!.items[0]).toMatchObject({
      nazvanie: "Диван угловой «Монреаль»", artikul: "80412311", cena: 64990, fid: "900001-1", nalichie: "есть", sostoyanie: "model_est", prichina: null,
      preview: "https://cdn.hoff.example/img/80412311.jpg", ssylka_sait: "https://hoff.ru/catalog/80412311/?erid=abc",
    });
  });

  it("превью: протокол-относительный адрес → https; мёртвое фото — без картинки", async () => {
    const { b } = await list();
    expect(b!.items.find((t) => t.id === "900001_80455120")!.preview).toBe("https://imgng.example/80455120/big.jpg");
    expect(b!.items.find((t) => t.id === "900001_70002")!.preview).toBeNull();
  });

  it("причина: первая по справочнику + «+N»; неизвестный код не прячем, но он последний", async () => {
    const { b } = await list();
    const t = b!.items.find((x) => x.id === "900001_80455120")!;
    expect(t.prichina).toBe("ждёт поворота +2");
    expect(t.put3d[4]).toEqual({ stadiya: "model", status: "net", tekst: "модель не допущена" });
    expect(b!.items.find((x) => x.id === "900001_70002")!.prichina).toBe("наличие не проверено");
    expect(b!.items.find((x) => x.id === "900001_70004")!.put3d.map((s) => s.status)).toEqual(["ok", "ok", "ok", "ok", "zhdet"]);
    expect(b!.items.find((x) => x.id === "900001_70001")!.put3d.map((s) => s.status)).toEqual(["ok", "ok", "ok", "ne_nuzhno", "ne_nuzhno"]);
  });

  it("фильтры: название и артикул (без регистра), наличие, состояние, фид — и вместе", async () => {
    expect((await list("?q=ДИВАН")).b!.items.map((t) => t.id)).toEqual(["900001_80412311"]);
    expect((await list("?q=kov-7000")).b!.items.map((t) => t.id)).toEqual(["900001_70001"]);
    expect((await list(`?nalichie=${encodeURIComponent("нет")}`)).b!.items.map((t) => t.id)).toEqual(["900001_70003"]);
    expect((await list(`?nalichie=${encodeURIComponent("?")}`)).b!.items.map((t) => t.id)).toEqual(["900001_70002"]);
    expect((await list("?sostoyanie=ne_goden")).b!.naideno).toBe(3);
    expect((await list("?sostoyanie=goden")).b!.items.map((t) => t.id)).toEqual(["900001_70004"]);
    expect((await list("?fid=900001-1")).b!.naideno).toBe(6);
    expect((await list("?fid=900001-2")).b!.naideno).toBe(0);
    expect((await list("?fid=99272-1")).b!.naideno).toBe(0);   // чужой фид — ничего
    const both = await list(`?sostoyanie=ne_goden&nalichie=${encodeURIComponent("есть")}`);
    expect(both.b!.items.map((t) => t.id)).toEqual(["900001_80455120"]);
    expect(both.b!.vsego).toBe(6);   // «всего» не зависит от фильтров
  });

  it("поиск не схватывает товары другого магазина с тем же артикулом", async () => {
    expect((await list("?q=RV-5001")).b!.naideno).toBe(0);
    expect((await list("?q=RV-5001", admin, "99272")).b!.items.map((t) => t.id)).toEqual(["99272_5001"]);
  });

  it("страницы по 50: 120 товаров = 3 страницы, последняя неполная, за концом — пусто", async () => {
    const dir = await dirWith("stranicy", 120);   // 6 + 120 = 126 товаров hoff
    const d = { ...admin, dir };
    const p1 = (await list("", d)).b!;
    expect(p1).toMatchObject({ naideno: 126, vsego: 126, page: 1, stranic: 3 });
    expect(p1.items).toHaveLength(50);
    const p3 = (await list("?page=3", d)).b!;
    expect(p3.items).toHaveLength(26);
    expect(p3.items[0]!.id).toBe("900001_gen-94");   // первые 100 строк — 6 примеров + gen-0…gen-93
    const p4 = (await list("?page=4", d)).b!;
    expect(p4).toMatchObject({ page: 4, naideno: 126, items: [] });
    const q = (await list("?q=Тумба 01", d)).b!;   // Тумба 010…019
    expect(q.naideno).toBe(10);
  });

  it("кривые фильтры — 400 bad_query; неизвестный магазин — 404", async () => {
    for (const qs of ["?page=0", "?page=abc", "?page=1.5", "?nalichie=maybe", "?sostoyanie=x", `?q=${"я".repeat(101)}`]) {
      const { r } = await list(qs);
      expect(r.status, qs).toBe(400);
      expect(await r.json()).toEqual({ error: "bad_query" });
    }
    expect((await list("", admin, "7")).r.status).toBe(404);
  });

  it("пустой снимок товаров при живом снимке фидов: магазин есть, товаров нет", async () => {
    const dir = await dirWith("bez-tovarov");
    await fs.writeFile(path.join(dir, TOVARY_FILE), JSON.stringify({ snyat: "2026-12-29T03:30:00Z", tovary: [] }));
    const { b } = await list("", { ...admin, dir });
    expect(b!).toMatchObject({ naideno: 0, vsego: 0, stranic: 1, items: [] });
  });
});

describe("GET /magaziny/[mid]/tovary.csv", () => {
  it("те же фильтры, UTF-8 с BOM, «;», формула в названии обезврежена", async () => {
    const r = await handleTovary(get("/x?sostoyanie=ne_goden"), HOFF, admin, true);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("text/csv; charset=utf-8");
    expect(r.headers.get("content-disposition")).toBe('attachment; filename="tovary-hoff.ru-2026-12-29.csv"');
    const bytes = new Uint8Array(await r.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);   // BOM — иначе Excel покажет кракозябры
    const text = new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes);
    expect(text.startsWith("﻿Название;Артикул;Цена, ₽;Наличие;Состояние;Причина;Ссылка в магазине;Код\r\n")).toBe(true);
    const lines = text.trim().split("\r\n");
    expect(lines).toHaveLength(4);   // шапка + 3 не годных
    expect(lines.some((l) => l.startsWith("'=1+1 Стул «Хак»;ST-70002;2490;?;Не годен;наличие не проверено;"))).toBe(true);
    expect(lines.some((l) => l.includes("ждёт поворота +2"))).toBe(true);
  });

  it("плохой фильтр — 400, чужой магазин — 404", async () => {
    expect((await handleTovary(get("/x?page=0"), HOFF, admin, true)).status).toBe(400);
    expect((await handleTovary(get("/x"), "1", admin, true)).status).toBe(404);
  });
});

describe("GET /magaziny/[mid]/tovary/[id]", () => {
  const card = async (mid: string, id: string) => handleKarta(get("/x"), mid, id, admin);

  it("карточка: характеристики, 6 стилей с порогом 6,6, наличие, ссылка на 3D", async () => {
    const r = await card(HOFF, "900001_80412311");
    expect(r.status).toBe(200);
    const t = tovarKartaOtvet.parse(await r.json()).tovar;
    expect(t).toMatchObject({
      id: "900001_80412311", tip: "диван", gabarity: { w: 280, d: 175, h: 86 }, status_kataloga: "active", fid_domain: "hoff.ru", ssylka_3d: "/rt/900001_80412311.glb",
      nalichie_svedeniya: { osnovanie: "kartochka", provereno_kogda: "2026-12-28T15:56:00Z", fid_videl_kogda: "2026-12-29" }, prichiny: [],
    });
    expect(t.stili!.porog).toBe(6.6);
    expect(t.stili!.ocenki).toEqual([
      { stil: "sovremennyj", ocenka: 8.2, proshel: true },
      { stil: "minimalizm", ocenka: 6.9, proshel: true },
      { stil: "neoklassika", ocenka: 4.1, proshel: false },
      { stil: "skandi", ocenka: 7.4, proshel: true },
      { stil: "dzhapandi", ocenka: 6.0, proshel: false },
      { stil: "loft", ocenka: 6.6, proshel: true },   // ровно на пороге — прошёл
    ]);
  });

  it("не годен: все причины по порядку справочника, код как есть + фраза; неизвестный — «причина: код»; часть стилей без оценки", async () => {
    const t = tovarKartaOtvet.parse(await (await card(HOFF, "900001_80455120")).json()).tovar;
    expect(t.prichiny).toEqual([
      { kod: "rep:orientation_review_pending", fraza: "ждёт поворота" },
      { kod: "family_colour_mismatch:дуб→белый", fraza: "цвет не совпал" },
      { kod: "fresh_unknown_code", fraza: "причина: fresh_unknown_code" },
    ]);
    expect(t.ssylka_3d).toBeNull();
    expect(t.nalichie_svedeniya.osnovanie).toBe("fid");   // карточкой не проверяли, наличие — по фиду
    expect(t.stili!.ocenki[0]).toEqual({ stil: "sovremennyj", ocenka: 7, proshel: true });
    expect(t.stili!.ocenki[1]).toEqual({ stil: "minimalizm", ocenka: null, proshel: null });
  });

  it("названия стилей латиницей (как в контракте) тоже читаются; ниже порога — не прошёл", async () => {
    const t = tovarKartaOtvet.parse(await (await card(HOFF, "900001_70003")).json()).tovar;
    expect(t.stili!.ocenki.filter((o) => o.ocenka !== null)).toEqual([
      { stil: "sovremennyj", ocenka: 8, proshel: true },
      { stil: "loft", ocenka: 5, proshel: false },
    ]);
  });

  it("нет оценок — стили null («не оценён»); нет габаритов — null; наличие неизвестно — «нет сведений»", async () => {
    const rug = tovarKartaOtvet.parse(await (await card(HOFF, "900001_70001")).json()).tovar;
    expect(rug.stili).toBeNull();
    const chair = tovarKartaOtvet.parse(await (await card(HOFF, "900001_70002")).json()).tovar;
    expect(chair.gabarity).toBeNull();
    expect(chair.nalichie_svedeniya.osnovanie).toBe("net");
    expect(chair.status_kataloga).toBe("missing");
  });

  it("чужой магазин, неизвестный товар, чужой id — 404", async () => {
    expect((await card(HOFF, "900001_нет-такого")).status).toBe(404);
    expect((await card(HOFF, "99272_5001")).status).toBe(404);   // товар другого магазина под адресом hoff
    expect((await card("99272", "99272_5001")).status).toBe(200);
    expect((await card("2", "99272_5001")).status).toBe(404);
  });
});
