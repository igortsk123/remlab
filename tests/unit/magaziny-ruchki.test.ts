import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleFidy, handleKarta, handleMagaziny, handleTovary, safeDecode, type Deps } from "@/lib/admin/magaziny/handlers";
import { MAGAZINY_FILE, resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";

// Ручки «Каталог → Магазины» (Z177-n59a) на примерах снимка c3 из tests/fixtures/magaziny (формат `tools/scout/magaziny_snimok.py`, числа — с настоящего снимка 29.12):
// списки, фильтры, страницы, карточка, права, пустой и битый снимок. Вход владельца подставляем (без базы); настоящая cookie — в magaziny-db.test.ts.

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");   // снимок сделан в 16:07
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

/** Своя папка снимка: копия примеров, у товаров hoff — `extra` лишних строк (для страниц). */
async function dirWith(name: string, extra = 0): Promise<string> {
  const dir = path.join(tmp, name);
  await fs.mkdir(dir, { recursive: true });
  await fs.copyFile(path.join(FIX, MAGAZINY_FILE), path.join(dir, MAGAZINY_FILE));
  await fs.copyFile(path.join(FIX, tovaryFile(99272)), path.join(dir, tovaryFile(99272)));
  const t = JSON.parse(await fs.readFile(path.join(FIX, tovaryFile(900001)), "utf8")) as { tovary: Record<string, unknown>[] };
  const base = t.tovary[0]!;
  for (let i = 0; i < extra; i++) t.tovary.push({ ...base, eid: `gen-${i}`, model_id: `900001_gen-${i}`, name: `Тумба ${String(i).padStart(3, "0")}`, article: `T-${i}` });
  await fs.writeFile(path.join(dir, tovaryFile(900001)), JSON.stringify(t));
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
  it("плитки и список: статусы, «требуют внимания», «Модель есть», наличие без данных = null", async () => {
    const r = await handleMagaziny(get("/"), admin);
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("no-store");
    const b = magaziniOtvet.parse(await r.json());
    expect(b.itogo).toEqual({ tovarov: 23009 + 11750 + 9975 + 1166 + 3, model_est: 740 + 1805, model_prinyato: null, trebuyut_vnimaniya: 4 });
    // сверху — требующие внимания (карантин, давно не обновлялся, не запускался), дальше по числу товаров
    expect(b.magaziny.map((m) => [m.domain, m.status])).toEqual([
      ["hoff.ru", "Карантин"],
      ["h-f-l.ru", "Давно не обновлялся"],
      ["novyj.example", "Не запускался"],
      ["pustoj.example", "Пусто"],
      ["tvoydom.ru", "Успех"],
      ["divan.ru", "Успех"],
      ["mdm-complect.ru", "Успех"],
    ]);
    const by = (d: string) => b.magaziny.find((m) => m.domain === d)!;
    expect(by("hoff.ru")).toMatchObject({
      id: 900001, tovarov: 23009, aktivnyh: 16774, v_nalichii: null, model_est: 0, ne_godny: 7356, fidov: 1, ssylka_sait: "https://hoff.ru", obnovlen: "2026-12-28T13:13:09.936Z",
      sostoyaniya: { model_est: 0, goden: 0, ne_goden: 7356, ne_nuzhna: 15653 },
    });
    expect(by("tvoydom.ru")).toMatchObject({ aktivnyh: 11727, v_nalichii: 6852, model_est: 740 });
    expect(by("mdm-complect.ru").v_nalichii).toBeNull();   // фид наличие не отдаёт — «нет данных», не 0
    expect(by("h-f-l.ru")).toMatchObject({ aktivnyh: 0, v_nalichii: 0, obnovlen: null });   // активных нет — честный 0
    expect(b.fidy_bez_magazina).toEqual([{ fid: "e2fccbea46", offerov: 0, data_fajla: "2026-12-29 13:10" }]);
    expect([by("h-f-l.ru").pusto, by("pustoj.example").pusto, by("divan.ru").pusto]).toEqual([true, true, false]);   // h-f-l: «Давно не обновлялся» и пусто сразу
    expect(by("divan.ru")).not.toHaveProperty("v3d");
    expect(by("divan.ru")).not.toHaveProperty("nalichie");
  });

  it("свежесть: список читает только снимок фидов; старше 3 ч — устарел, цифры при этом на месте", async () => {
    const fresh = magaziniOtvet.parse(await (await handleMagaziny(get("/"), admin)).json());
    expect(fresh.svezhest).toEqual({ fidy: "2026-12-29T16:07:14.000Z", tovary: null, fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false });
    const late = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, now: Date.parse("2026-12-29T19:30:00Z") })).json());
    expect(late.svezhest.ustarel).toBe(true);
    expect(late.magaziny).toHaveLength(7);
  });

  it("пустая папка и битый файл: 200, пустой список, устарел («Снимка ещё нет»); ручка не падает", async () => {
    const broken = await dirWith("bitoj");
    await fs.writeFile(path.join(broken, MAGAZINY_FILE), "{ не json");
    const wrong = await dirWith("chuzhoj");
    await fs.writeFile(path.join(wrong, MAGAZINY_FILE), JSON.stringify({ snyat: 5 }));
    for (const dir of [path.join(tmp, "net-takoj-papki"), broken, wrong]) {
      resetSnapshotCache();
      const r = await handleMagaziny(get("/"), { ...admin, dir });
      expect(r.status).toBe(200);
      const b = magaziniOtvet.parse(await r.json());
      expect(b.magaziny).toEqual([]);
      expect(b.itogo).toEqual({ tovarov: 0, model_est: 0, model_prinyato: null, trebuyut_vnimaniya: 0 });
      expect(b.svezhest).toMatchObject({ fidy: null, tovary: null, ustarel: true });
    }
  });

  it("файл заменили — следующий запрос видит новые данные (кэш по размеру и времени)", async () => {
    const dir = await dirWith("smena");
    const before = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, dir })).json());
    expect(before.magaziny).toHaveLength(7);
    const f = JSON.parse(await fs.readFile(path.join(dir, MAGAZINY_FILE), "utf8")) as { magaziny: unknown[]; sdelano: string };
    f.magaziny = f.magaziny.slice(0, 1);
    f.sdelano = "2026-12-29T16:40:00+00:00";
    await fs.writeFile(path.join(dir, MAGAZINY_FILE), JSON.stringify(f));
    const after = magaziniOtvet.parse(await (await handleMagaziny(get("/"), { ...admin, dir })).json());
    expect(after.magaziny).toHaveLength(1);
    expect(after.svezhest.fidy).toBe("2026-12-29T16:40:00.000Z");
  });
});

describe("GET /magaziny/[mid]/fidy", () => {
  it("карантин: доля, порог, история от старых к новым, последний успешный — по времени из снимка", async () => {
    const r = await handleFidy(get("/"), HOFF, admin);
    const b = fidyOtvet.parse(await r.json());
    expect(b.svezhest.ustarel).toBe(false);
    expect(b.fidy).toHaveLength(1);
    expect(b.fidy[0]).toMatchObject({
      id: "900001-1", url: null, zagruzhen: "2026-12-29T11:38:39.238Z", itog: "shrunk", karantin: true, prinuditelno: false, magazin: 900001,
      vzyato: 27845, prinyato: 11131, bylo: 16774, dolya_pct: 66.4, porog_pct: 70, tovarov: 23009,
      poslednij_uspeshnyj: { kogda: "2026-12-28T13:13:09.936Z", prinyato: 16774 },
      fajl: { data_fajla: "2026-12-29 13:18", offerov: 27845, sostoyanie: "fresh" },
    });
    expect(b.fidy[0]!.istoriya.map((h) => [h.data, h.itog])).toEqual([["2026-12-27", "ok"], ["2026-12-28", "ok"], ["2026-12-29", "shrunk"]]);
  });

  it("успешный фид; давно не обновлялся → stale; не запускался → net_zapuskov", async () => {
    const ok = fidyOtvet.parse(await (await handleFidy(get("/"), "99272", admin)).json()).fidy[0]!;
    expect(ok).toMatchObject({ itog: "ok", karantin: false, dolya_pct: 100, poslednij_uspeshnyj: { kogda: "2026-12-29T11:38:39.238Z", prinyato: 11727 } });
    const old = fidyOtvet.parse(await (await handleFidy(get("/"), "110353", admin)).json()).fidy[0]!;
    expect(old).toMatchObject({ itog: "stale", zagruzhen: "2026-11-03T10:40:49.591Z", dolya_pct: null, poslednij_uspeshnyj: { kogda: null, prinyato: null } });
    const none = fidyOtvet.parse(await (await handleFidy(get("/"), "777001", admin)).json()).fidy[0]!;
    const rasp = "каждый день в 10:40 по Лондону; загрузка: через ≈1 ч после старта; 26–29.12: 11:17–13:13";
    expect([ok, old, none].map((f) => [f.raspisanie, f.sleduyushchij_start, f.prinyat_dostupno])).toEqual(Array(3).fill([rasp, "2026-12-30T10:40:00.000Z", false]));
    expect([ok.fajl, old.fajl]).toEqual([null, null]);
    expect(none).toMatchObject({ itog: "net_zapuskov", zagruzhen: null, karantin: false, istoriya: [], vzyato: 0 });
  });

  it("неизвестный и кривой номер магазина — 404", async () => {
    for (const mid of ["5", "abc", "1;drop", "", "0900001x", "../magaziny"]) expect((await handleFidy(get("/"), mid, admin)).status).toBe(404);
  });
});

describe("GET /magaziny/[mid]/tovary", () => {
  const list = async (qs = "", deps: Deps = admin, mid = HOFF) => {
    const r = await handleTovary(get(`/api/admin/magaziny/${mid}/tovary${qs}`), mid, deps);
    return { r, b: r.status === 200 ? tovaryOtvet.parse(await r.json()) : null };
  };
  const ids = async (qs: string) => (await list(qs)).b!.items.map((t) => t.id);

  it("без фильтров: товары этого магазина, битая строка пропущена, 5 стадий у каждого, свежесть из файла товаров", async () => {
    const { b } = await list();
    expect(b!).toMatchObject({ magazin: { id: 900001, domain: "hoff.ru" }, naideno: 7, vsego: 7, page: 1, per_page: 50, stranic: 1 });
    expect(b!.svezhest).toEqual({ fidy: "2026-12-29T16:07:14.000Z", tovary: "2026-12-29T16:07:14.000Z", fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false });
    expect(b!.items.map((t) => t.id)).toEqual(["900001_80412311", "900001_80455120", "900001_70001", "900001_70002", "900001_70003", "900001_70004", "900001_70005"]);
    for (const t of b!.items) expect(t.put3d.map((s) => s.stadiya)).toEqual(["vybor", "zagruzka", "gabarity", "stili", "model"]);
    expect(b!.items[0]).toMatchObject({
      nazvanie: "Диван угловой «Монреаль»", artikul: "80412311", cena: 64990, fid: "900001-1", nalichie: "есть", sostoyanie: "model_est", prichina: null, zamechanie: null,
      preview: "https://imgng.example/80412311/big.jpg", ssylka_sait: "https://hoff.ru/catalog/80412311/?erid=abc",
    });
  });

  it("превью: протокол-относительный адрес → https; нет фото — без картинки", async () => {
    const { b } = await list();
    expect(b!.items.find((t) => t.id === "900001_80455120")!.preview).toBe("https://cdn.hoff.example/img/80455120.jpg");
    expect(b!.items.find((t) => t.id === "900001_70002")!.preview).toBeNull();
  });

  it("причина — строка снимка как есть; у «Модель есть» вместо причины замечание; стадии ✓/✕/⏳/○", async () => {
    const { b } = await list();
    const by = (id: string) => b!.items.find((x) => x.id === `900001_${id}`)!;
    expect(by("80455120").prichina).toBe("ждёт поворота +2");
    expect(by("80455120").put3d[4]).toEqual({ stadiya: "model", status: "net", tekst: "ждёт поворота +2", kogda: null });
    expect(by("70002").prichina).toBe("пропал из фида");
    expect(by("70002").put3d.map((s) => s.status)).toEqual(["net", "ne_doshel", "ne_doshel", "ne_doshel", "ne_doshel"]);
    expect(by("70004").put3d.map((s) => s.status)).toEqual(["ok", "ok", "ok", "ok", "zhdet"]);
    expect(by("70001").put3d.map((s) => s.status)).toEqual(["ok", "ok", "ok", "ok", "ne_nuzhno"]);
    // модель есть, сейчас нет в наличии: замечание, не причина; стадия «модель» честно ✓
    expect(by("70005")).toMatchObject({ sostoyanie: "model_est", prichina: null, zamechanie: "нет в наличии", nalichie: "нет" });
    expect(by("70005").put3d[4]).toMatchObject({ status: "ok", tekst: null });
  });

  it("фильтры: название и артикул (без регистра), наличие, состояние, фид — и вместе", async () => {
    expect(await ids("?q=ДИВАН")).toEqual(["900001_80412311"]);
    expect(await ids("?q=kov-7000")).toEqual(["900001_70001"]);
    expect(await ids(`?nalichie=${encodeURIComponent("нет")}`)).toEqual(["900001_70003", "900001_70005"]);
    expect(await ids(`?nalichie=${encodeURIComponent("?")}`)).toEqual(["900001_70002"]);
    expect(await ids("?sostoyanie=ne_goden")).toEqual(["900001_80455120", "900001_70002", "900001_70003"]);
    expect(await ids("?sostoyanie=goden")).toEqual(["900001_70004"]);
    expect(await ids("?sostoyanie=model_est")).toEqual(["900001_80412311", "900001_70005"]);
    expect((await list("?fid=900001-1")).b!.naideno).toBe(7);
    expect((await list("?fid=900001-2")).b!.naideno).toBe(0);
    expect((await list("?fid=99272-1")).b!.naideno).toBe(0);   // чужой фид — ничего
    const both = await list(`?sostoyanie=ne_goden&nalichie=${encodeURIComponent("есть")}`);
    expect(both.b!.items.map((t) => t.id)).toEqual(["900001_80455120"]);
    expect(both.b!.vsego).toBe(7);   // «всего» не зависит от фильтров
  });

  it("поиск не схватывает товары другого магазина с тем же артикулом", async () => {
    expect((await list("?q=RV-5001")).b!.naideno).toBe(0);
    expect((await list("?q=RV-5001", admin, "99272")).b!.items.map((t) => t.id)).toEqual(["99272_5001"]);
  });

  it("страницы по 50: 127 товаров = 3 страницы, последняя неполная, за концом — пусто", async () => {
    const dir = await dirWith("stranicy", 120);   // 7 + 120 = 127 товаров hoff
    const d = { ...admin, dir };
    const p1 = (await list("", d)).b!;
    expect(p1).toMatchObject({ naideno: 127, vsego: 127, page: 1, stranic: 3 });
    expect(p1.items).toHaveLength(50);
    const p3 = (await list("?page=3", d)).b!;
    expect(p3.items).toHaveLength(27);
    expect(p3.items[0]!.id).toBe("900001_gen-93");   // первые 100 строк — 7 примеров + gen-0…gen-92
    const p4 = (await list("?page=4", d)).b!;
    expect(p4).toMatchObject({ page: 4, naideno: 127, items: [] });
    expect((await list("?q=Тумба 01", d)).b!.naideno).toBe(10);   // Тумба 010…019
  });

  it("кривые фильтры — 400 bad_query; неизвестный магазин — 404", async () => {
    for (const qs of ["?page=0", "?page=abc", "?page=1.5", "?nalichie=maybe", "?sostoyanie=x", `?q=${"я".repeat(101)}`]) {
      const { r } = await list(qs);
      expect(r.status, qs).toBe(400);
      expect(await r.json()).toEqual({ error: "bad_query" });
    }
    expect((await list("", admin, "7")).r.status).toBe(404);
  });

  it("файла товаров нет, а магазин есть: 200, товаров 0, товары — null и «устарел»", async () => {
    const dir = await dirWith("bez-tovarov");
    await fs.writeFile(path.join(dir, tovaryFile(900001)), "битый");
    const { b } = await list("", { ...admin, dir });
    expect(b!).toMatchObject({ naideno: 0, vsego: 0, stranic: 1, items: [] });
    expect(b!.svezhest).toMatchObject({ fidy: "2026-12-29T16:07:14.000Z", tovary: null, ustarel: true });
  });

  it("товары старше 26 ч — «устарел» при свежих фидах; цифры на месте", async () => {
    const dir = await dirWith("starye-tovary");
    const f = JSON.parse(await fs.readFile(path.join(dir, tovaryFile(900001)), "utf8")) as { sdelano: string };
    f.sdelano = "2026-12-28T10:00:00+00:00";   // 31 ч до NOW
    await fs.writeFile(path.join(dir, tovaryFile(900001)), JSON.stringify(f));
    const { b } = await list("", { ...admin, dir });
    expect(b!.svezhest).toMatchObject({ tovary: "2026-12-28T10:00:00.000Z", ustarel: true });
    expect(b!.naideno).toBe(7);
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
    expect(text.startsWith("﻿Название;Артикул;Цена, ₽;Наличие;Состояние;Причина или замечание;Ссылка в магазине;Код\r\n")).toBe(true);
    const lines = text.trim().split("\r\n");
    expect(lines).toHaveLength(4);   // шапка + 3 не годных
    expect(lines.some((l) => l.startsWith("'=1+1 Стул «Хак»;ST-70002;2490;?;Не годен;пропал из фида;"))).toBe(true);
    expect(lines.some((l) => l.includes("ждёт поворота +2"))).toBe(true);
  });

  it("у «Модель есть» в CSV — замечание; плохой фильтр — 400, чужой магазин — 404", async () => {
    const text = await (await handleTovary(get("/x?sostoyanie=model_est"), HOFF, admin, true)).text();
    expect(text).toContain("Модель есть;нет в наличии;");
    expect((await handleTovary(get("/x?page=0"), HOFF, admin, true)).status).toBe(400);
    expect((await handleTovary(get("/x"), "1", admin, true)).status).toBe(404);
  });
});

describe("GET /magaziny/[mid]/tovary/[id]", () => {
  const card = async (mid: string, id: string) => handleKarta(get("/x"), mid, id, admin);
  const body = async (id: string) => tovarKartaOtvet.parse(await (await card(HOFF, id)).json()).tovar;

  it("карточка готового: тип, главный стиль, наличие, ссылка на 3D, замечания словами; баллы по стилям, возраст; габаритов в снимке нет", async () => {
    const r = await card(HOFF, "900001_80412311");
    expect(r.status).toBe(200);
    const o = tovarKartaOtvet.parse(await r.json());
    expect(o.svezhest.ustarel).toBe(false);
    expect(o.tovar).toMatchObject({
      id: "900001_80412311", tip: "диван", stil: "sovremennyj", status_kataloga: "active", fid_domain: "hoff.ru", etap: 10, kod: "on_site",
      ssylka_3d: "/test/mesh-pilot10/900001_80412311/model.glb", prichiny: [], zamechanie: null,
      nalichie_svedeniya: { osnovanie: "kartochka", provereno_kogda: "2026-12-28T15:56:00.000Z", fid_videl_kogda: "2026-12-29T00:00:00.000Z" },
      zamechaniya: ["наличие не проверено", "ждёт оценки фото", "причина: brand_new_code"],
    });
    // баллов по стилям, габаритов, возраста в этапе снимок не отдаёт: элементы экрана остаются, данные — null («нет данных»), не выдуманные числа
    expect(o.tovar).toMatchObject({ gabarity: null, vozrast_v_etape_dnej: 9 });   // модель: метка 20.12 10:00 → 9 суток к 29.12 17:00; габаритов в снимке нет
    expect(o.tovar.stili).toEqual({
      porog: 6.6, ocenen_kogda: null,
      ocenki: [
        { stil: "sovremennyj", ocenka: 8.2, proshel: true }, { stil: "minimalizm", ocenka: 6.9, proshel: true }, { stil: "neoklassika", ocenka: 4.1, proshel: false },
        { stil: "skandi", ocenka: 6, proshel: false }, { stil: "dzhapandi", ocenka: 6.5, proshel: false }, { stil: "loft", ocenka: 6.6, proshel: true },   // ровно на пороге — прошёл
      ],
    });
  });

  it("не годен: все причины допуска по порядку справочника, код как есть + фраза; неизвестный — «причина: код»", async () => {
    const t = await body("900001_80455120");
    expect(t.prichiny).toEqual([
      { kod: "rep:orientation_review_pending", fraza: "ждёт поворота" },
      { kod: "family_colour_mismatch:дуб→белый", fraza: "цвет не совпал" },
      { kod: "fresh_unknown_code", fraza: "причина: fresh_unknown_code" },
    ]);
    expect(t.ssylka_3d).toBeNull();
    expect(t.stil).toBeNull();
    expect(t.stili).toBeNull();   // баллов нет («ждёт оценки») — не нули, а «нет данных»
    expect(t.vozrast_v_etape_dnej).toBeNull();   // у стадии «модель» метки нет
    expect(t.nalichie_svedeniya.osnovanie).toBe("fid");   // карточкой не проверяли, наличие — по фиду
  });

  it("не годен по этапу ведомости: причина из кода этапа; пропал из фида — status missing, наличие «нет сведений»", async () => {
    const t = await body("900001_70002");
    expect(t.prichiny).toEqual([{ kod: "feed_missing", fraza: "пропал из фида" }]);
    expect(t.status_kataloga).toBe("missing");
    expect(t.nalichie_svedeniya.osnovanie).toBe("net");
    expect(t.tip).toBeNull();
  });

  it("годен без модели — причина «в очереди на модель»; модель не нужна — причин нет; стиль лофт", async () => {
    expect((await body("900001_70004")).prichiny).toEqual([{ kod: "model_queued", fraza: "в очереди на модель" }]);
    const rug = await body("900001_70001");
    expect(rug).toMatchObject({ prichiny: [], stil: "loft", sostoyanie: "ne_nuzhna" });
  });

  it("модель есть, но не в наличии: замечание; ссылки на модель нет, пока снимок не отметил её опубликованной", async () => {
    expect(await body("900001_70005")).toMatchObject({ zamechanie: "нет в наличии", zamechaniya: ["нет в наличии"], ssylka_3d: null, prichiny: [] });
  });

  it("чужой магазин, неизвестный товар, чужой id — 404", async () => {
    expect((await card(HOFF, "900001_нет-такого")).status).toBe(404);
    expect((await card(HOFF, "99272_5001")).status).toBe(404);   // товар другого магазина под адресом hoff
    expect((await card("99272", "99272_5001")).status).toBe(200);
    expect((await card("2", "99272_5001")).status).toBe(404);
    // кривой % в адресе: без исключения; не владелец — 404 раньше разбора, владелец — 404 «нет товара»
    const bad = "900001_%E0%A4%A";
    expect(() => safeDecode(bad)).not.toThrow();
    expect(safeDecode(bad)).toBe(bad);
    expect(safeDecode("900001_%D0%B0")).toBe("900001_а");
    expect((await card(HOFF, safeDecode(bad))).status).toBe(404);
    expect((await handleKarta(get("/"), HOFF, safeDecode(bad), { ...admin, isAdmin: async () => false })).status).toBe(404);
  });
});

// Настоящий снимок c3 (не в репозитории): REAL_SNAPSHOT_DIR=~/remlab-logs/T-20261229-z195/snimok — каждая строка должна читаться, битых 0.
describe.skipIf(!process.env.REAL_SNAPSHOT_DIR)("настоящий снимок c3", () => {
  it("все магазины читаются, все товары разбираются без битых строк, карточка и список строятся", async () => {
    const dir = process.env.REAL_SNAPSHOT_DIR!;
    const { readMagaziny, readTovary } = await import("@/lib/admin/magaziny/snimok");
    const m = await readMagaziny(dir);
    expect(m).not.toBeNull();
    let rows = 0;
    for (const mag of m!.magaziny) {
      const t = await readTovary(mag.mid, dir);
      if (!t) continue;
      expect(t.bad, `битых строк в ${mag.magazin}`).toBe(0);
      rows += t.tovary.length;
      const d = { isAdmin: async () => true, dir, now: Date.parse(m!.sdelano) + 3_600_000 };
      const r = tovaryOtvet.parse(await (await handleTovary(get("/x"), String(mag.mid), d)).json());
      expect(r.vsego).toBe(mag.tovarov);
      if (t.tovary[0]) tovarKartaOtvet.parse(await (await handleKarta(get("/x"), String(mag.mid), t.tovary[0].model_id, d)).json());
      fidyOtvet.parse(await (await handleFidy(get("/x"), String(mag.mid), d)).json());
    }
    expect(rows).toBeGreaterThan(0);
  }, 120_000);
});
