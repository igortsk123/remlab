import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { LK_EXTRA_WIDTHS, LK_LANGS, LK_WIDTHS, kadrName, kadrOshibki, naborKadrov, razobratKadr, snyatKadr, viewportOf, type Kadr, type PageLike } from "../../e2e/helpers/lk-screenshots";

// Z3483 (план Астры, задача 142): имя кадра несёт экран, состояние, роль, язык и ширину; экран и роль — из реестра Z3049. Без браузера: страница — подставная.
const K: Kadr = { ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru", shirina: 375 };
const REESTR = JSON.parse(readFileSync("e2e/fixtures/lk-screens.json", "utf8")) as { roli: string[]; ekrany: { id: string; roli: string[] }[] };

const fake = () => {
  const calls: string[] = [];
  const page: PageLike = {
    setViewportSize: async (s) => { calls.push(`viewport ${s.width}x${s.height}`); },
    screenshot: async (o) => { calls.push(`shot ${path.basename(o.path)} full=${o.fullPage}`); },
  };
  return { page, calls };
};

describe("имя кадра", () => {
  it("содержит экран, состояние, роль, язык и ширину — ровно в таком порядке", () => {
    expect(kadrName(K)).toBe("m4__fid__owner__ru__w375.png");
    expect(kadrName({ ekran: "m9b", sostoyanie: "pusto-tovarov", rol: "company_admin", yazyk: "en", shirina: 1920 })).toBe("m9b__pusto-tovarov__company_admin__en__w1920.png");
  });

  it("каждая часть меняет имя: разные кадры — разные файлы", () => {
    const base = kadrName(K);
    const other: Kadr[] = [{ ...K, ekran: "m9b" }, { ...K, ekran: "m9b", rol: "company_admin" },{ ...K, sostoyanie: "fidy" }, { ...K, yazyk: "en" }, { ...K, shirina: 768 }];
    const names = [base, ...other.map(kadrName)];
    expect(new Set(names).size).toBe(names.length);
  });

  it("разбирается обратно в тот же кадр — для всех экранов, ролей и обоих языков на всех ширинах", () => {
    let n = 0;
    for (const e of REESTR.ekrany)
      for (const rol of e.roli)
        for (const yazyk of LK_LANGS)
          for (const shirina of [...LK_WIDTHS, ...LK_EXTRA_WIDTHS]) {
            const k: Kadr = { ekran: e.id, sostoyanie: "pusto-tovarov", rol, yazyk, shirina };
            expect(razobratKadr(kadrName(k))).toEqual(k);
            expect(razobratKadr(path.join("/tmp/kadry", kadrName(k)))).toEqual(k);
            n += 1;
          }
    expect(n).toBeGreaterThan(22 * 2 * 6);
  });

  it("чужое имя и подделка не разбираются", () => {
    for (const bad of ["m4.png", "m4__fid__owner__ru.png", "m4__fid__owner__ru__375.png", "m4__fid__owner__ru__w375.jpg", "m4__fid__owner__de__w375.png", "m4__fid__owner__ru__w400.png", "zz__fid__owner__ru__w375.png"])
      expect(() => razobratKadr(bad), bad).toThrow();
  });
});

describe("что считается годным кадром", () => {
  it("годный кадр — без нарушений; основные ширины 375, 768, 1600, 1920, дополнительные 1280 и 2560", () => {
    expect(kadrOshibki(K)).toEqual([]);
    expect([...LK_WIDTHS]).toEqual([375, 768, 1600, 1920]);
    expect([...LK_EXTRA_WIDTHS]).toEqual([1280, 2560]);
    for (const shirina of [...LK_WIDTHS, ...LK_EXTRA_WIDTHS]) expect(kadrOshibki({ ...K, shirina })).toEqual([]);
  });

  it("неизвестный экран, чужая роль на экране, неизвестная роль, язык, ширина и кривое состояние — отказ со своей причиной", () => {
    expect(kadrOshibki({ ...K, ekran: "zz" }).join()).toContain("нет в реестре");
    expect(kadrOshibki({ ...K, rol: "realtor" }).join()).toContain("не видит экран"); // M4 видит только owner
    expect(kadrOshibki({ ...K, rol: "hacker" }).join()).toContain("роли «hacker» нет в реестре");
    expect(kadrOshibki({ ...K, yazyk: "de" as never }).join()).toContain("ru или en");
    expect(kadrOshibki({ ...K, shirina: 800 }).join()).toContain("ширина 800");
    for (const bad of ["", "Fid", "fid_1", "fid--x", "-fid", "fid x", "фид"]) expect(kadrOshibki({ ...K, sostoyanie: bad }).join(), bad).toContain("состояние");
    expect(() => kadrName({ ...K, shirina: 800, yazyk: "de" as never })).toThrow(/800[\s\S]*ru или en|ru или en[\s\S]*800/);
  });
});

describe("снятие кадра", () => {
  it("окно нужной ширины, снимок во всю страницу, файл с правильным именем в нужной папке", async () => {
    const dir = path.join(mkdtempSync(path.join(os.tmpdir(), "lk-kadry-")), "вложенная");
    const { page, calls } = fake();
    const file = await snyatKadr(page, dir, { ...K, shirina: 1600 });
    expect(file).toBe(path.join(dir, "m4__fid__owner__ru__w1600.png"));
    expect(existsSync(dir)).toBe(true);
    expect(calls).toEqual(["viewport 1600x900", "shot m4__fid__owner__ru__w1600.png full=true"]);
  });

  it("негодный кадр — ошибка ДО съёмки: окно не тронуто, папка не создана", async () => {
    const dir = path.join(mkdtempSync(path.join(os.tmpdir(), "lk-kadry-")), "net");
    const { page, calls } = fake();
    await expect(snyatKadr(page, dir, { ...K, rol: "realtor" })).rejects.toThrow(/не видит экран/);
    expect(calls).toEqual([]);
    expect(existsSync(dir)).toBe(false);
  });

  it("высота окна: телефон 667, планшет 1024, ПК 900; ширина — как просили", () => {
    expect(viewportOf(375)).toEqual({ width: 375, height: 667 });
    expect(viewportOf(768)).toEqual({ width: 768, height: 1024 });
    for (const w of [1280, 1600, 1920, 2560]) expect(viewportOf(w)).toEqual({ width: w, height: 900 });
  });
});

describe("набор кадров состояния", () => {
  it("каждая роль экрана × четыре ширины, на выбранном языке; порядок ролей — как в реестре", () => {
    const e = REESTR.ekrany.find((x) => x.id === "m9d")!;
    const nabor = naborKadrov("m9d", "spisok", "en");
    expect(nabor).toHaveLength(e.roli.length * 4);
    expect(nabor.map((k) => k.rol).filter((r, i, a) => a.indexOf(r) === i)).toEqual(e.roli);
    expect(new Set(nabor.map((k) => k.yazyk))).toEqual(new Set(["en"]));
    expect(nabor.slice(0, 4).map((k) => k.shirina)).toEqual([375, 768, 1600, 1920]);
    expect(new Set(nabor.map(kadrName)).size).toBe(nabor.length);
    expect(naborKadrov("m4", "fid", "ru", [...LK_WIDTHS, ...LK_EXTRA_WIDTHS])).toHaveLength(6);
    expect(() => naborKadrov("zz", "fid", "ru")).toThrow(/нет в реестре/);
  });

  it("все 22 экрана реестра дают годные кадры на всех ширинах", () => {
    for (const e of REESTR.ekrany) for (const k of naborKadrov(e.id, "spisok", "ru", [...LK_WIDTHS, ...LK_EXTRA_WIDTHS])) expect(kadrOshibki(k), `${e.id}/${k.rol}`).toEqual([]);
  });
});
