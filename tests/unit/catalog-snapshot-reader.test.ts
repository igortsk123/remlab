// Z3039 (план Астры №126, О9): читатель снимка каталога (`lib/admin/magaziny/snimok.ts`) отличает три случая —
//   1) снимка нет (файла нет)            → null, без исключения;
//   2) снимок есть, но битая запись       → файл целиком не годится = null; одна битая строка товара = пропущена и посчитана в `bad`;
//   3) нормальный файл                    → данные целиком, `bad` = 0.
// Тест нужен, чтобы «пусто потому что нет снимка» и «пусто потому что снимок испорчен» не слились с «всё хорошо».

import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { MAGAZINY_FILE, readMagaziny, readTovary, resetSnapshotCache, tovaryFile } from "@/lib/admin/magaziny/snimok";

const stadiya = { znak: "ok", prichina: "", s: null };
const stadii = { vybor: stadiya, zagruzka: stadiya, gabarity: stadiya, stili: stadiya, model: stadiya };

const tovar = (n: number): Record<string, unknown> => ({
  mid: 7,
  eid: `e${n}`,
  model_id: `m${n}`,
  name: `Диван ${n}`,
  nalichie: "in_stock",
  stadii,
  sostoyanie: "model_est",
  vedomost: {},
});

const tovaryFajl = (rows: unknown[]): string => JSON.stringify({ sdelano: "2026-12-31T10:00:00.000Z", mid: 7, magazin: "hoff.ru", tovary: rows });

const magazinyFajl = (): string =>
  JSON.stringify({
    sdelano: "2026-12-31T10:00:00.000Z",
    magaziny: [
      {
        mid: 7,
        magazin: "hoff.ru",
        tovarov: 3,
        aktivnyh: 3,
        v_nalichii: 2,
        sostoyaniya: { model_est: 1, goden_net_modeli: 1, ne_goden: 1, ne_nuzhna: 0 },
        obnovlen: null,
        status: "ok",
      },
    ],
  });

let tmp = "";
const put = (name: string, text: string): Promise<void> => fs.writeFile(path.join(tmp, name), text, "utf8");

beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "catalog-snapshot-reader-"));
});
afterAll(async () => {
  await fs.rm(tmp, { recursive: true, force: true });
});
beforeEach(async () => {
  resetSnapshotCache();
  for (const f of await fs.readdir(tmp)) await fs.rm(path.join(tmp, f), { force: true });
});

describe("снимок каталога: магазины (magaziny.json)", () => {
  it("снимка нет — null, не исключение", async () => {
    expect(await readMagaziny(tmp)).toBeNull();
  });

  it("папки снимков нет совсем — тоже null", async () => {
    expect(await readMagaziny(path.join(tmp, "net-takoj-papki"))).toBeNull();
  });

  it("битый JSON — null (экран пустой, ручка не падает)", async () => {
    await put(MAGAZINY_FILE, '{"sdelano": "2026-12-31T10:00:00.000Z", "magaziny": [');
    expect(await readMagaziny(tmp)).toBeNull();
  });

  it("JSON не по схеме (нет списка магазинов) — null", async () => {
    await put(MAGAZINY_FILE, JSON.stringify({ sdelano: "2026-12-31T10:00:00.000Z" }));
    expect(await readMagaziny(tmp)).toBeNull();
  });

  it("нормальный файл — данные целиком, умолчания проставлены", async () => {
    await put(MAGAZINY_FILE, magazinyFajl());
    const m = await readMagaziny(tmp);
    expect(m).not.toBeNull();
    expect(m?.magaziny).toHaveLength(1);
    expect(m?.magaziny[0]).toMatchObject({ mid: 7, magazin: "hoff.ru", status: "ok", pusto: false });
    expect(m?.fidy).toEqual({});
  });

  it("файл появился после «снимка нет» и починился после битого — читатель это видит (кэш не залипает)", async () => {
    expect(await readMagaziny(tmp)).toBeNull();
    await put(MAGAZINY_FILE, "{ испорчено");
    expect(await readMagaziny(tmp)).toBeNull();
    await put(MAGAZINY_FILE, magazinyFajl());
    expect((await readMagaziny(tmp))?.magaziny[0]?.mid).toBe(7);
    await fs.rm(path.join(tmp, MAGAZINY_FILE));
    expect(await readMagaziny(tmp)).toBeNull();
  });
});

describe("снимок каталога: товары магазина (tovary-<mid>.json)", () => {
  it("снимка нет — null", async () => {
    expect(await readTovary(7, tmp)).toBeNull();
  });

  it("битый JSON — null", async () => {
    await put(tovaryFile(7), '{"sdelano": "x", "tovary": [{"mid": 7');
    expect(await readTovary(7, tmp)).toBeNull();
  });

  it("шапка файла не по схеме (mid — не число) — null", async () => {
    await put(tovaryFile(7), JSON.stringify({ sdelano: "x", mid: "семь", magazin: "hoff.ru", tovary: [] }));
    expect(await readTovary(7, tmp)).toBeNull();
  });

  it("нормальный файл — все товары, bad = 0, поиск по model_id работает", async () => {
    await put(tovaryFile(7), tovaryFajl([tovar(1), tovar(2), tovar(3)]));
    const t = await readTovary(7, tmp);
    expect(t).not.toBeNull();
    expect(t?.bad).toBe(0);
    expect(t?.tovary.map((x) => x.model_id)).toEqual(["m1", "m2", "m3"]);
    expect(t?.poId.get("m2")?.name).toBe("Диван 2");
    expect(t).toMatchObject({ mid: 7, magazin: "hoff.ru", sdelano: "2026-12-31T10:00:00.000Z" });
  });

  it("пустой, но нормальный файл — это не «снимка нет»: объект с нулём товаров", async () => {
    await put(tovaryFile(7), tovaryFajl([]));
    const t = await readTovary(7, tmp);
    expect(t).not.toBeNull();
    expect(t?.tovary).toEqual([]);
    expect(t?.bad).toBe(0);
  });

  it("битые записи пропущены и посчитаны, годные остались — это не «снимка нет» и не «всё хорошо»", async () => {
    const bezNalichiya = { ...tovar(2), nalichie: "может быть" };
    await put(tovaryFile(7), tovaryFajl([tovar(1), bezNalichiya, "просто строка", null, tovar(3)]));
    const t = await readTovary(7, tmp);
    expect(t).not.toBeNull();
    expect(t?.bad).toBe(3);
    expect(t?.tovary.map((x) => x.model_id)).toEqual(["m1", "m3"]);
    expect(t?.poId.has("m2")).toBe(false);
  });

  it("три случая дают три разных ответа", async () => {
    const net = await readTovary(7, tmp);
    await put(tovaryFile(7), tovaryFajl([tovar(1), { oops: true }]));
    const bitaya = await readTovary(7, tmp);
    await put(tovaryFile(7), tovaryFajl([tovar(1), tovar(2)]));
    const norma = await readTovary(7, tmp);
    expect(net).toBeNull();
    expect(bitaya?.bad).toBe(1);
    expect(norma?.bad).toBe(0);
    expect(bitaya?.tovary).toHaveLength(1);
    expect(norma?.tovary).toHaveLength(2);
  });

  it("mid не целое неотрицательное — файл не читается вовсе, в путь чужого файла не попасть", async () => {
    // файлы с «плохими» номерами лежат на диске и годны по содержимому: без проверки mid читатель бы их отдал
    for (const bad of [-1, 7.5, Number.NaN]) await put(tovaryFile(bad), tovaryFajl([tovar(1)]));
    await put(tovaryFile(7), tovaryFajl([tovar(1)]));
    expect(await readTovary(-1, tmp)).toBeNull();
    expect(await readTovary(7.5, tmp)).toBeNull();
    expect(await readTovary(Number.NaN, tmp)).toBeNull();
    expect((await readTovary(7, tmp))?.tovary).toHaveLength(1);
  });

  it("файл другого магазина не подменяет отсутствующий", async () => {
    await put(tovaryFile(8), tovaryFajl([tovar(1)]));
    expect(await readTovary(7, tmp)).toBeNull();
  });
});
