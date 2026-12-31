import { describe, expect, it } from "vitest";
import { tovarKartaOtvet } from "@/contracts/magaziny";
import {
  BEZ_ARTIKULA_I_CENY, BEZ_MODELI, GLAVNOE, NA_PEREDELKE, NALICHIE_NEIZVESTNO, OSHIBKA, PROVEREN, PUSTO, SOSTOYANIYA_TOVAR, STROKI_MAKETA, ozhidaemyVid, sobratKartu, type TovarVhod,
} from "./fixtures/lk/m4/tovar";

// Z3097 · плана Астры №163: данные состояния «tovar» экрана M4 воспроизводимы и предсказуемы; тест отличает правильное от неправильного.

describe("фикстура M4 · tovar: сборка из входа", () => {
  it.each(Object.entries(SOSTOYANIYA_TOVAR))("ответ «%s» проходит схему настоящей ручки", (_имя, vhod) => {
    const r = tovarKartaOtvet.safeParse(sobratKartu(vhod));
    expect(r.success, JSON.stringify(r.error?.issues)).toBe(true);
  });

  it("одинаковый вход — одинаковый ответ (без часов и случайных чисел), вход не меняется", () => {
    const before = JSON.stringify(GLAVNOE);
    const a = JSON.stringify(sobratKartu(GLAVNOE));
    const b = JSON.stringify(sobratKartu(GLAVNOE));
    expect(a).toBe(b);
    expect(JSON.stringify(GLAVNOE)).toBe(before);
    expect(JSON.stringify(ozhidaemyVid(GLAVNOE))).toBe(JSON.stringify(ozhidaemyVid(GLAVNOE)));
  });

  it("ответ берёт значения из входа", () => {
    const k = sobratKartu(GLAVNOE).tovar;
    expect(k).toMatchObject({ id: "101_nrd-5521", nazvanie: "Диван угловой Нордик левый", artikul: "NRD-5521", cena: 71300, nalichie: "есть", sostoyanie: "model_est", status_proverki: "ozhidaet_proverki", itog: "ozhidaet", fid_domain: "hoff.ru", stil: "skandi", tip: "Диван" });
    expect(k.put3d.map((s) => s.stadiya)).toEqual(["vybor", "zagruzka", "gabarity", "stili", "model"]);
    expect(k.gabarity).toEqual({ w: 280, d: 175, h: 86 });
  });

  it("«Модель есть» — с ключом модели и ссылкой на 3D; у остальных их нет, статуса проверки нет", () => {
    const m = sobratKartu(GLAVNOE).tovar;
    expect(m.gk).toBe("gk-101_nrd-5521");
    expect(m.ssylka_3d).toContain("example.test");
    const n = sobratKartu(BEZ_MODELI).tovar;
    expect([n.gk, n.ssylka_3d, n.status_proverki, n.itog]).toEqual([null, null, null, null]);
  });

  it("баллы стилей: проходной — от 6,6; нет баллов — «нет данных», а не нули", () => {
    const s = sobratKartu(GLAVNOE).tovar.stili!;
    expect(s.porog).toBe(6.6);
    expect(s.ocenki.map((o) => o.proshel)).toEqual([true, true, false, true, false, false]);
    expect(sobratKartu(BEZ_MODELI).tovar.stili).toBeNull();
  });

  it("без секретов и настоящих людей: ссылки только example.test, «кто отметил» — маска, нет почты и телефонов", () => {
    for (const v of Object.values(SOSTOYANIYA_TOVAR)) {
      const text = JSON.stringify(sobratKartu(v)) + JSON.stringify(ozhidaemyVid(v));
      expect(text).not.toMatch(/@|\+7\s?\d|\d{10,}|api[_-]?key|token|secret|password/i);
      for (const url of text.match(/https?:\/\/[^"\s]+/g) ?? []) expect(url).toMatch(/^https:\/\/example\.test\//);
    }
    expect(sobratKartu(PROVEREN).tovar.proverka?.kto).toBe("+7 ••• 12-34");
  });
});

describe("фикстура M4 · tovar: ожидаемый вид", () => {
  it("главное состояние совпадает с макетом строка в строку", () => {
    const v = ozhidaemyVid(GLAVNOE);
    expect(v.zagolovok).toBe("Диван угловой Нордик левый");
    expect(v.lead).toBe("hoff.ru · артикул NRD-5521");
    expect(v.plashki).toEqual(["Есть в наличии", "Модель есть", "Ожидает проверки"]);
    expect(v.knopkiVladelca).toEqual(["✓ Проверен", "✕ Брак"]);
    expect(v.knopkiSotrudnika).toEqual([]);
    expect(v.podskazkaOtmetki).toBe("Отметка общая с «Проверкой мешей»");
    expect(v.vkladki).toEqual(["Характеристики", "Путь в 3D", "Стили", "Наличие"]);
    expect(v.gabarity).toBe("280 × 175 × 86");
    expect(v.schetchiki).toEqual({ etapovProshlo: 5, etapovVsego: 5, stilejProshlo: 3, stilejVsego: 6 });
  });

  it("подписи, которые есть в макете, действительно есть в строках макета", () => {
    const v = ozhidaemyVid(GLAVNOE);
    for (const t of [v.zagolovok, ...v.plashki, ...v.knopkiVladelca, ...v.vkladki, v.podskazkaOtmetki!, GLAVNOE.tip!, GLAVNOE.fidName]) expect(STROKI_MAKETA, t).toContain(t);
    expect(STROKI_MAKETA.some((s) => s.startsWith(v.lead))).toBe(true);
  });

  it.each([
    ["проверен — кнопок нет, плашка «Проверен»", PROVEREN, ["Есть в наличии", "Модель есть", "Проверен"], [], null],
    ["на переделке — одна кнопка «Не брак»", NA_PEREDELKE, ["Есть в наличии", "Модель есть", "Ожидает переделки"], ["Не брак"], "Отметка общая с «Проверкой мешей»"],
    ["без модели — нет статуса проверки и кнопок, «нет в наличии»", BEZ_MODELI, ["Нет в наличии", "Не годен"], [], null],
    ["наличие неизвестно — «Нет данных», а не «Нет в наличии»", NALICHIE_NEIZVESTNO, ["Нет данных", "Модель есть", "Ожидает проверки"], ["✓ Проверен", "✕ Брак"], "Отметка общая с «Проверкой мешей»"],
  ])("%s", (_имя, vhod: TovarVhod, plashki, knopki, podskazka) => {
    const v = ozhidaemyVid(vhod);
    expect(v.plashki).toEqual(plashki);
    expect(v.knopkiVladelca).toEqual(knopki);
    expect(v.podskazkaOtmetki).toBe(podskazka);
    expect(v.knopkiSotrudnika).toEqual([]);
  });

  it("пустые поля: «нет данных» вместо габаритов, «—» вместо артикула; счётчики по входу", () => {
    expect(ozhidaemyVid(BEZ_MODELI).gabarity).toBe("нет данных");
    expect(ozhidaemyVid(BEZ_MODELI).schetchiki).toEqual({ etapovProshlo: 1, etapovVsego: 5, stilejProshlo: null, stilejVsego: 6 });
    expect(ozhidaemyVid(BEZ_ARTIKULA_I_CENY).lead).toBe("hoff.ru · артикул —");
    expect(sobratKartu(BEZ_ARTIKULA_I_CENY).tovar).toMatchObject({ artikul: null, cena: null });
  });

  it("вид зависит от входа: каждое состояние отличается от главного (тест не пропустит «всегда одно и то же»)", () => {
    const glavnoe = JSON.stringify(ozhidaemyVid(GLAVNOE));
    for (const [imya, vhod] of Object.entries(SOSTOYANIYA_TOVAR)) {
      if (vhod === GLAVNOE) continue;
      expect(JSON.stringify(ozhidaemyVid(vhod)), imya).not.toBe(glavnoe);
    }
  });

  it("пустое состояние и ошибка: тексты макета и коды ответов", () => {
    expect(PUSTO).toEqual({ zagolovok: "Товара нет", podskazka: "Такого артикула нет в снимке магазина — возможно, ссылка устарела.", status: 404 });
    expect(OSHIBKA).toEqual({ tekst: "Не загрузилось: товар", knopka: "Повторить", status: 500 });
  });
});
