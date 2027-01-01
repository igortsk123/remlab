// Z3858 (план Астры, задача 144): проверка контроля целей нажатия `e2e/helpers/lk-targets.ts`. Страницы собираются на месте (`page.setContent`) — сервер и база не нужны.
// Приёмка: кнопки и ссылки меньше 44 на 375 и 768 попадают в отчёт. Проверяем и сам помощник (что он видит малое, не шумит на годном, считает пропущенное),
// и то, что отчёт ложится на диск рядом с кадром под правильным именем.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { CEL_WIDTHS, kontrolCelej, MIN_CEL, maloPo, narusheniyaCelej, otchetName, otchetText, sostavitOtchet, type Cel, type CeliPage, type OtchetCelej } from "./helpers/lk-targets";

const CEL: Cel = { vid: "knopka", nazvanie: "Ок", w: 44, h: 44, x: 0, y: 0, vTekste: false, html: "<button>" };
const cel = (o: Partial<Cel>): Cel => ({ ...CEL, ...o });

test.describe("контроль целей: чистые правила", () => {
  test("44×44 годна, меньше — мала, и видно по какой стороне", () => {
    expect(MIN_CEL).toBe(44);
    expect(maloPo({ w: 44, h: 44 })).toBeNull();
    expect(maloPo({ w: 120, h: 48 })).toBeNull();
    expect(maloPo({ w: 43, h: 44 })).toBe("shirina");
    expect(maloPo({ w: 44, h: 43 })).toBe("vysota");
    expect(maloPo({ w: 30, h: 30 })).toBe("obe");
  });

  test("дробный размер от масштаба страницы: 43,96 годна, 43,9 мала", () => {
    expect(maloPo({ w: 43.96, h: 44 })).toBeNull();
    expect(maloPo({ w: 43.9, h: 44 })).toBe("shirina");
  });

  test("отчёт: малые в порядке страницы, ссылки в тексте не в нарушениях, пропущенное посчитано", () => {
    const o = sostavitOtchet(
      { celi: [cel({ nazvanie: "А" }), cel({ nazvanie: "Б", h: 30 }), cel({ nazvanie: "В", vid: "ssylka", h: 18, vTekste: true }), cel({ nazvanie: "Г", w: 20, h: 20 })], propushcheno: { skryto: 2, otklyucheno: 1, vneStranicy: 3 } },
      375,
    );
    expect(o.vsego).toBe(4);
    expect(o.malye.map((c) => c.nazvanie)).toEqual(["Б", "В", "Г"]);
    expect(o.malye.map((c) => c.malo)).toEqual(["vysota", "vysota", "obe"]);
    expect(o.narusheniya.map((c) => c.nazvanie)).toEqual(["Б", "Г"]);
    expect(o.propushcheno).toEqual({ skryto: 2, otklyucheno: 1, vneStranicy: 3 });
    expect(o.kadr).toBeNull();
    expect(o.min).toBe(44);
  });

  test("отчёт словами называет вид, название, размер и сторону; годный набор — одна строка", () => {
    const o = sostavitOtchet({ celi: [cel({ nazvanie: "Сохранить", w: 90, h: 32 })], propushcheno: { skryto: 0, otklyucheno: 0, vneStranicy: 0 } }, 768);
    const t = otchetText(o).split("\n");
    expect(t).toHaveLength(2);
    expect(t[0]).toContain("768: малых целей 1 из 1");
    expect(t[1]).toContain("кнопка «Сохранить» 90×32 — низка");
    const chisto = otchetText(sostavitOtchet({ celi: [cel({})], propushcheno: { skryto: 0, otklyucheno: 0, vneStranicy: 0 } }, 375));
    expect(chisto.split("\n")).toHaveLength(1);
    expect(chisto).toContain("малых целей 0 из 1");
  });

  test("строки нарушений — только вне строки текста, с шириной впереди", () => {
    const a = sostavitOtchet({ celi: [cel({ nazvanie: "Б", h: 30 }), cel({ nazvanie: "В", vid: "ssylka", h: 18, vTekste: true })], propushcheno: { skryto: 0, otklyucheno: 0, vneStranicy: 0 } }, 375);
    const b = sostavitOtchet({ celi: [cel({ nazvanie: "Г", vid: "ssylka", w: 30 })], propushcheno: { skryto: 0, otklyucheno: 0, vneStranicy: 0 } }, 768);
    expect(narusheniyaCelej([a, b])).toEqual(["375: кнопка «Б» 44×30 — низка", "768: ссылка «Г» 30×44 — узка"]);
    expect(narusheniyaCelej([])).toEqual([]);
  });

  test("имя отчёта — имя кадра с .celi.json; чужой экран, чужая роль и чужая ширина — ошибка", () => {
    expect(otchetName({ ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru", shirina: 375 })).toBe("m4__fid__owner__ru__w375.celi.json");
    expect(() => otchetName({ ekran: "net-takogo", sostoyanie: "fid", rol: "owner", yazyk: "ru", shirina: 375 })).toThrow(/нет в реестре/);
    expect(() => otchetName({ ekran: "m4", sostoyanie: "fid", rol: "net-roli", yazyk: "ru", shirina: 375 })).toThrow(/роли/);
    expect(() => otchetName({ ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru", shirina: 400 })).toThrow(/ширина 400/);
  });

  test("неверный кадр — ошибка ДО того, как тронуты окно и диск", async ({}, testInfo) => {
    const calls: string[] = [];
    const fake: CeliPage = {
      setViewportSize: async () => void calls.push("окно"),
      evaluate: async () => {
        calls.push("измерение");
        return { celi: [], propushcheno: { skryto: 0, otklyucheno: 0, vneStranicy: 0 } } as never;
      },
    };
    const dir = testInfo.outputPath("celi-ne-sozdana");
    await expect(kontrolCelej(fake, dir, { ekran: "net-takogo", sostoyanie: "fid", rol: "owner", yazyk: "ru" })).rejects.toThrow(/нет в реестре/);
    expect(calls).toEqual([]);
    expect(existsSync(dir)).toBe(false);
  });
});

// Страница-образец: на ней есть и годное, и малое разных видов, и то, что мерить нельзя. Цифры ожидания выписаны из этой разметки, не из ответа помощника.
const HTML = `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>
  body{margin:0;font:16px/1.2 sans-serif} div{margin:6px 0}
  .r{width:44px;height:30px} @media (min-width:768px){.r{height:48px}}
</style></head><body>
  <div><button style="width:44px;height:44px">Ок</button></div>
  <div><button style="width:40px;height:44px">Узкая</button></div>
  <div><button style="width:80px;height:30px">Низкая</button></div>
  <div><a href="#" aria-label="Значок" style="display:inline-block;width:30px;height:30px"></a></div>
  <p>Читайте <a href="#">условия</a> сервиса</p>
  <div><button class="r">Адаптив</button></div>
  <div><input type="submit" value="Отправить" style="width:100px;height:30px"></div>
  <div><a href="#" style="display:inline-block;width:60px;height:30px">Назад</a></div>
  <p>Нажмите <button style="width:60px;height:30px">Ещё</button> здесь</p>
  <div><button hidden style="width:10px;height:10px">Скрыта</button></div>
  <div><button style="display:none;width:10px;height:10px">НетВиден</button></div>
  <div><button style="visibility:hidden;width:10px;height:10px">Прозрачна</button></div>
  <div inert><button style="width:20px;height:20px">Заморожена</button></div>
  <div><button aria-label="Пустая" style="width:0;height:0;padding:0;border:0;overflow:hidden"></button></div>
  <div><button disabled style="width:20px;height:20px">Выключена</button></div>
  <div><a href="#" aria-disabled="true" style="display:inline-block;width:20px;height:20px">Закрыта</a></div>
  <a href="#content" style="position:absolute;left:-9999px;width:100px;height:20px">К содержимому</a>
</body></html>`;

test.describe("контроль целей: настоящая страница", () => {
  test("на 375 и 768 малые цели попадают в отчёт, годные и пропущенные считаются отдельно", async ({ page }, testInfo) => {
    await page.setContent(HTML);
    const dir = testInfo.outputPath("celi");
    const otchety = await kontrolCelej(page, dir, { ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru" });

    expect(CEL_WIDTHS).toEqual([375, 768]);
    expect(otchety.map((o) => o.shirina)).toEqual([375, 768]);
    const [t, p] = otchety as [OtchetCelej, OtchetCelej];

    // 375: «Адаптив» ещё низкая. Малые: Узкая, Низкая, Значок, условия (в тексте), Адаптив, Отправить, Назад, Ещё. Годная одна — «Ок».
    // «Назад» — ссылка с текстом, но одна в строке: исключения «в тексте» у неё нет. «Ещё» — кнопка среди слов: исключение только для ссылок.
    expect(t.vsego).toBe(9);
    expect(t.malye.map((c) => c.nazvanie)).toEqual(["Узкая", "Низкая", "Значок", "условия", "Адаптив", "Отправить", "Назад", "Ещё"]);
    expect(t.malye.map((c) => c.malo)).toEqual(["shirina", "vysota", "obe", "vysota", "vysota", "vysota", "vysota", "vysota"]);
    expect(t.narusheniya.map((c) => c.nazvanie)).toEqual(["Узкая", "Низкая", "Значок", "Адаптив", "Отправить", "Назад", "Ещё"]);
    expect(t.malye.find((c) => c.nazvanie === "условия")?.vTekste).toBe(true);
    expect(t.malye.find((c) => c.nazvanie === "Узкая")).toMatchObject({ vid: "knopka", w: 40, h: 44 });
    expect(t.malye.find((c) => c.nazvanie === "Значок")).toMatchObject({ vid: "ssylka", w: 30, h: 30, vTekste: false });
    expect(t.propushcheno).toEqual({ skryto: 5, otklyucheno: 2, vneStranicy: 1 });

    // 768: «Адаптив» подрос до 48 и в отчёт уже не попадает — значит окно действительно менялось, а не мерили одну и ту же ширину дважды.
    expect(p.vsego).toBe(9);
    expect(p.malye.map((c) => c.nazvanie)).toEqual(["Узкая", "Низкая", "Значок", "условия", "Отправить", "Назад", "Ещё"]);
    expect(p.narusheniya.map((c) => c.nazvanie)).toEqual(["Узкая", "Низкая", "Значок", "Отправить", "Назад", "Ещё"]);
    expect(p.propushcheno).toEqual(t.propushcheno);

    expect(narusheniyaCelej(otchety)).toHaveLength(13);
    expect(narusheniyaCelej(otchety)[0]).toBe("375: кнопка «Узкая» 40×44 — узка");
  });

  test("отчёты лежат на диске под именем кадра и совпадают с возвращёнными", async ({ page }, testInfo) => {
    await page.setContent(HTML);
    const dir = testInfo.outputPath("celi-disk");
    const otchety = await kontrolCelej(page, dir, { ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru" });
    expect(readdirSync(dir).sort()).toEqual(["m4__fid__owner__ru__w375.celi.json", "m4__fid__owner__ru__w768.celi.json"]);
    const s375 = JSON.parse(readFileSync(path.join(dir, "m4__fid__owner__ru__w375.celi.json"), "utf8")) as OtchetCelej;
    expect(s375).toEqual(otchety[0]);
    expect(s375.kadr).toEqual({ ekran: "m4", sostoyanie: "fid", rol: "owner", yazyk: "ru", shirina: 375 });
    expect(s375.narusheniya.length).toBe(7);
  });

  test("ширина берётся из списка вызывающего, а не из кадра; у страницы без малых целей отчёт пуст", async ({ page }, testInfo) => {
    await page.setContent(`<!doctype html><body style="margin:0"><button style="width:120px;height:48px">Сохранить</button><a href="/x" style="display:block;width:200px;height:44px">Назад</a></body>`);
    const dir = testInfo.outputPath("celi-chisto");
    const [o] = await kontrolCelej(page, dir, { ekran: "m4", sostoyanie: "pusto", rol: "owner", yazyk: "en" }, [1600]);
    expect(o).toMatchObject({ shirina: 1600, vsego: 2, malye: [], narusheniya: [] });
    expect(readdirSync(dir)).toEqual(["m4__pusto__owner__en__w1600.celi.json"]);
    expect(otchetText(o as OtchetCelej).split("\n")).toHaveLength(1);
  });
});
