import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { SvyazVhod } from "@/contracts/catalog-plan-binding";
import { ispolzovanieModeli, tovarHref, tovaryKvartiryView, type ModelUsageInput } from "@/lib/admin/model-usage";
import { ModelUsage, plural } from "@/components/admin/magaziny/ModelUsage";

// Z4134 · план Астры №1046: «где используется версия модели» — тестовые квартиры и комнаты, и переход из квартиры к исходному товару.
// Тест отличает правильное от неправильного: версия модели (не другая), товар (не одноимённый из другого магазина), тестовая квартира (не настоящая),
// версия квартиры отдельно, повторы не множат места, название комнаты из справочника, ссылка ведёт на товар ЭТОГО магазина. Ожидаемые строки — буквами.
// Чистые функции и показ без базы и браузера; связи приходят готовыми (контракт №1041), таблиц нет.

(globalThis as { React?: unknown }).React = React;   // классический JSX, как в соседних тестах экранов

const T = { magazin_mid: 7, tovar_id: 101 };
const svyaz = (o: Partial<SvyazVhod> = {}): SvyazVhod => ({ magazin_mid: 7, tovar_id: 101, model_versiya: 2, zadanie_id: 900, komnata_id: 11, kvartira_id: 1, kvartira_versiya: 1, ...o });
const VHOD: ModelUsageInput = {
  svyazi: [],
  kvartiry: [
    { id: 1, nazvanie: "Тестовая А", testovaya: true },
    { id: 2, nazvanie: "Тестовая Б", testovaya: true },
    { id: 3, nazvanie: "Настоящая Покупателя", testovaya: false },
  ],
  komnaty: [{ id: 11, nazvanie: "Гостиная" }, { id: 12, nazvanie: "Спальня" }],
};
const s = (svyazi: SvyazVhod[]): ModelUsageInput => ({ ...VHOD, svyazi });

describe("где стоит версия модели: только эта версия, только этот товар, только тестовые квартиры", () => {
  it("две квартиры и три места: считаем квартиры и места по комнатам", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz({ komnata_id: 12 }), svyaz({ kvartira_id: 2 })]), T, 2);
    expect(v.kvartir).toBe(2);
    expect(v.komnat).toBe(3);
    expect(v.kvartiry.map((k) => [k.kvartiraId, k.nazvanie, k.komnaty.map((r) => r.nazvanie)])).toEqual([[1, "Тестовая А", ["Гостиная", "Спальня"]], [2, "Тестовая Б", ["Гостиная"]]]);
  });

  it("другая версия модели того же товара в список не попадает, но названа отдельно", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz({ model_versiya: 1, kvartira_id: 2 }), svyaz({ model_versiya: 3, kvartira_id: 2, komnata_id: 12 })]), T, 2);
    expect(v.kvartiry.map((k) => k.kvartiraId)).toEqual([1]);
    expect(v.drugieVersii).toEqual([1, 3]);
    expect(ispolzovanieModeli(s([svyaz({ model_versiya: 1 })]), T, 2).kvartiry).toEqual([]);
  });

  it("одноимённый товар другого магазина (тот же номер товара) не смешивается", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz({ magazin_mid: 8, kvartira_id: 2 })]), T, 2);
    expect(v.kvartiry.map((k) => k.kvartiraId)).toEqual([1]);
    expect(v.klyuchTovara).toBe("m7:t101");
    expect(ispolzovanieModeli(s([svyaz({ magazin_mid: 8 })]), T, 2).kvartir).toBe(0);
  });

  it("настоящая квартира и квартира без записи не показываются; сколько скрыто — считается", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz({ kvartira_id: 3 }), svyaz({ kvartira_id: 99 })]), T, 2);
    expect(v.kvartiry.map((k) => k.kvartiraId)).toEqual([1]);
    expect(v.skrytoNeTestovyh).toBe(2);
    expect(v.kvartir).toBe(1);
  });

  it("версии одной квартиры — отдельные строки, новая выше; квартира считается одна", () => {
    const v = ispolzovanieModeli(s([svyaz({ kvartira_versiya: 1 }), svyaz({ kvartira_versiya: 3 }), svyaz({ kvartira_versiya: 2, komnata_id: 12 })]), T, 2);
    expect(v.kvartiry.map((k) => k.kvartiraVersiya)).toEqual([3, 2, 1]);
    expect(v.kvartir).toBe(1);
    expect(v.komnat).toBe(3);
  });

  it("точный повтор связи не множит места; два задания на одну комнату — одно место с двумя заданиями", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz(), svyaz({ zadanie_id: 901 })]), T, 2);
    expect(v.komnat).toBe(1);
    expect(v.kvartiry[0]!.komnaty[0]!.zadaniya).toEqual([900, 901]);
  });

  it("комнаты упорядочены по номеру, комната без записи — «Комната №N» и помечена неизвестной", () => {
    const v = ispolzovanieModeli(s([svyaz({ komnata_id: 12 }), svyaz({ komnata_id: 55 }), svyaz({ komnata_id: 11 })]), T, 2);
    expect(v.kvartiry[0]!.komnaty.map((r) => [r.komnataId, r.nazvanie, r.neizvestna])).toEqual([[11, "Гостиная", false], [12, "Спальня", false], [55, "Комната №55", true]]);
  });

  it("две версии модели в одной комнате одной версии квартиры — сбой данных виден; чужой товар в него не попадает", () => {
    const v = ispolzovanieModeli(s([svyaz(), svyaz({ model_versiya: 3 }), svyaz({ tovar_id: 5, model_versiya: 1 }), svyaz({ tovar_id: 5, model_versiya: 2 })]), T, 2);
    expect(v.konflikty.map((k) => [k.klyuch_tovara, k.komnata_id, k.versii_modeli])).toEqual([["m7:t101", 11, [2, 3]]]);
  });

  it("исходный товар: ссылка на страницу товара ЭТОГО магазина; из квартиры — товары квартиры, по одному на версию модели", () => {
    expect(tovarHref(T)).toBe("/admin/magaziny/7/tovar/101");
    const v = ispolzovanieModeli(s([svyaz()]), T, 2);
    expect(v.kvartiry[0]!.tovarHref).toBe("/admin/magaziny/7/tovar/101");
    const vse = [svyaz(), svyaz({ komnata_id: 12 }), svyaz({ tovar_id: 5, model_versiya: 1 }), svyaz({ magazin_mid: 8, tovar_id: 5, model_versiya: 1 }), svyaz({ kvartira_id: 2 })];
    const t = tovaryKvartiryView(vse, 1, 1, { "m7:t101": "Диван Тест" });
    expect(t.map((x) => [x.klyuchModeli, x.href, x.nazvanie, x.komnatIds])).toEqual([
      ["m7:t101/v2", "/admin/magaziny/7/tovar/101", "Диван Тест", [11, 12]],
      ["m7:t5/v1", "/admin/magaziny/7/tovar/5", "m7:t5", [11]],
      ["m8:t5/v1", "/admin/magaziny/8/tovar/5", "m8:t5", [11]],
    ]);
    expect(tovaryKvartiryView(vse, 1, 2)).toEqual([]);   // другой версии квартиры связей нет
  });

  it("входные данные не меняются", () => {
    const vhod = s([svyaz({ kvartira_versiya: 2 }), svyaz({ kvartira_versiya: 1 })]);
    const kopiya = JSON.stringify(vhod);
    ispolzovanieModeli(vhod, T, 2);
    tovaryKvartiryView(vhod.svyazi, 1, 1);
    expect(JSON.stringify(vhod)).toBe(kopiya);
  });
});

describe("показ: слова на экране и ссылка на товар", () => {
  const html = (svyazi: SvyazVhod[], nazv?: string) => renderToStaticMarkup(createElement(ModelUsage, { view: ispolzovanieModeli(s(svyazi), T, 2), tovarNazvanie: nazv } as never));

  it("склонение: 1 связь, 2 связи, 5 связей, 11 связей, 21 связь", () => {
    expect([1, 2, 5, 11, 12, 21, 22, 25].map((n) => plural(n, "связь", "связи", "связей"))).toEqual(["связь", "связи", "связей", "связей", "связей", "связь", "связи", "связей"]);
  });

  it("квартиры, комнаты и «Открыть исходный товар» со ссылкой на товар этого магазина", () => {
    const h = html([svyaz(), svyaz({ komnata_id: 12 }), svyaz({ kvartira_id: 2 })], "Диван Тест");
    expect(h).toContain("Где стоит версия 2");
    expect(h).toContain(">Диван Тест<");
    expect(h.match(/data-testid="model-usage-kvartira"/g)).toHaveLength(2);
    expect(h.match(/data-testid="model-usage-komnata"/g)).toHaveLength(3);
    expect(h).toContain("Тестовая А · версия квартиры 1");
    expect(h).toContain(">Гостиная<");
    expect(h).toContain(">Спальня<");
    expect(h.match(/href="\/admin\/magaziny\/7\/tovar\/101"/g)).toHaveLength(2);
    expect(h.match(/Открыть исходный товар/g)).toHaveLength(2);
    expect(h).not.toContain("model-usage-pusto");
    expect(h).not.toContain('role="alert"');
  });

  it("нигде не стоит — честная пустая строка, без списка и без ссылки", () => {
    const h = html([svyaz({ model_versiya: 1 })]);
    expect(h).toContain("Эта версия модели не стоит ни в одной тестовой квартире.");
    expect(h).not.toContain("model-usage-spisok");
    expect(h).not.toContain("Открыть исходный товар");
    expect(h).toContain("Другие версии этого товара тоже стоят в квартирах: версия 1.");
    expect(h).toContain("m7:t101");   // названия нет — показываем ключ, а не пустоту
  });

  it("скрытые нетестовые связи названы числом; сбой данных — тревогой с номерами", () => {
    const h = html([svyaz(), svyaz({ kvartira_id: 3 }), svyaz({ kvartira_id: 3, komnata_id: 12 }), svyaz({ model_versiya: 3 })]);
    expect(h).toContain("Не показаны 2 связи в квартирах, которые не тестовые.");
    expect(h).toContain('role="alert"');
    expect(h).toContain("квартира №1, версия 1, комната №11: версии 2 и 3");
  });
});
