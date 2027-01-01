import { describe, expect, it } from "vitest";
import {
  VOTVETY_VHOD,
  mb,
  nesoglasovannosti,
  rashozhdeniyaMaketa,
  sobratVOtvety,
  tekstEkrana,
  type VOtvetyVhod,
} from "./fixtures/lk/m7/v-otvety";

// Z3135 (план Астры № 643, тип А): экран M7 «Проверка подключения», состояние «v-otvety» — пройдены все четыре шага.
// Ожидаемый текст — строки из maket-vse/sverka-en-dannye/izvlecheno.json (m7 / v-otvety), без меню, в порядке макета.
const TEKST_MAKETA = [
  "Проверка подключения",
  "Только на тест-сайте. Запросы идут через настоящий API.",
  "Проверяем от имени",
  "ООО «Ромашка»",
  "Остаток",
  "Остаток",
  "Осталось 142 из 200 планировок",
  "Показать сырой ответ",
  'HTTP 200 { "remaining": 142, "limit": 200 }',
  "Загрузить планировку",
  "Файл",
  "Выбрать файл или фото",
  "Файл выбран · 2,4 МБ",
  "Номер · необязательно",
  "проверка-<время>",
  "Загрузить планировку",
  "Принято. Номер проверка-20261230-2015, осталось 141.",
  "Показать сырой ответ",
  'HTTP 201 { "id": "…", "remaining": 141 }',
  "Статус",
  "Планировка",
  "проверка-20261230-2015",
  "Статус",
  "Готово",
  "Показать сырой ответ",
  'HTTP 200 { "status": "ready", "tourUrl": "https://…/tour/…" }',
  "Открыть тур",
  "Открыть тур",
  "Откроется в новой вкладке.",
  "Макет · данные условные",
  "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).",
  "Подсказка",
];

const kopiya = (p: Partial<VOtvetyVhod> = {}): VOtvetyVhod => ({ ...structuredClone(VOTVETY_VHOD), ...p });

describe("M7 v-otvety: вид из входа", () => {
  it("текст экрана совпадает с макетом строка в строку", () => {
    expect(tekstEkrana(sobratVOtvety(VOTVETY_VHOD))).toEqual(TEKST_MAKETA);
  });

  it("четыре шага по порядку; тур активен, остальные ответы показаны", () => {
    const v = sobratVOtvety(VOTVETY_VHOD);
    expect(v.shagi).toEqual([
      { n: 1, zagolovok: "Остаток" },
      { n: 2, zagolovok: "Загрузить планировку" },
      { n: 3, zagolovok: "Статус" },
      { n: 4, zagolovok: "Открыть тур" },
    ]);
    expect(v.tur.aktivna).toBe(true);
    expect(v.status.otvet).toBe("Готово");
  });

  it("числа в ответах согласованы: остаток, остаток после загрузки, лимит", () => {
    const v = sobratVOtvety(VOTVETY_VHOD);
    expect(v.ostatok.otvet).toBe("Осталось 142 из 200 планировок");
    expect(v.ostatok.syroj).toBe('HTTP 200\n{ "remaining": 142, "limit": 200 }');
    expect(v.zagruzka.otvet).toBe("Принято. Номер проверка-20261230-2015, осталось 141.");
    expect(v.zagruzka.syroj).toBe('HTTP 201\n{ "id": "…", "remaining": 141 }');
  });

  it("предсказуемость: тот же вход — тот же вид, другой вход — другой текст во всех местах, где он виден", () => {
    expect(sobratVOtvety(kopiya())).toEqual(sobratVOtvety(VOTVETY_VHOD));
    const v = sobratVOtvety(kopiya({ kompaniya: "ООО «Лютик»", limit: 50, ostatokDo: 7, ostatokPosle: 6, fajlMb: 10, nomer: "a-1" }));
    expect(v.ot.kompaniya).toBe("ООО «Лютик»");
    expect(v.ostatok.otvet).toBe("Осталось 7 из 50 планировок");
    expect(v.zagruzka.fajlVybran).toBe("Файл выбран · 10 МБ");
    expect(v.zagruzka.otvet).toBe("Принято. Номер a-1, осталось 6.");
    expect(v.status.nomer).toBe("a-1");
  });

  it("размер с запятой", () => {
    expect([mb(2.4), mb(10), mb(0.5)]).toEqual(["2,4", "10", "0,5"]);
  });

  it("последний остаток: из 1 остаётся 0 — это ещё «v-otvety»", () => {
    const v = sobratVOtvety(kopiya({ ostatokDo: 1, ostatokPosle: 0 }));
    expect(v.zagruzka.otvet).toBe("Принято. Номер проверка-20261230-2015, осталось 0.");
  });
});

describe("M7 v-otvety: несогласованный вход отклоняется с причиной", () => {
  it("исходный вход согласован", () => {
    expect(nesoglasovannosti(VOTVETY_VHOD)).toEqual([]);
  });

  const plohie: Array<[string, VOtvetyVhod, RegExp]> = [
    ["компания пустая", kopiya({ kompaniya: "  " }), /компании пустое/],
    ["лимит 0", kopiya({ limit: 0 }), /лимит 0/],
    ["лимит дробный", kopiya({ limit: 200.5 }), /лимит 200.5/],
    ["остаток отрицательный", kopiya({ ostatokDo: -1, ostatokPosle: -2 }), /остаток до загрузки -1/],
    ["остаток дробный", kopiya({ ostatokDo: 142.5 }), /остаток до загрузки 142.5/],
    ["остаток после отрицательный", kopiya({ ostatokPosle: -1 }), /остаток после загрузки -1/],
    ["остаток больше лимита", kopiya({ ostatokDo: 201, ostatokPosle: 200 }), /больше лимита/],
    ["остаток 0 — загрузить нельзя", kopiya({ ostatokDo: 0, ostatokPosle: 0 }), /загрузить нельзя/],
    ["после загрузки не на единицу меньше", kopiya({ ostatokPosle: 140 }), /должно остаться 141, а не 140/],
    ["после загрузки столько же", kopiya({ ostatokPosle: 142 }), /должно остаться 141/],
    ["размер файла 0", kopiya({ fajlMb: 0 }), /размер файла 0/],
    ["размер файла отрицательный", kopiya({ fajlMb: -1 }), /размер файла -1/],
    ["размер файла не число", kopiya({ fajlMb: Number.NaN }), /размер файла NaN/],
    ["номер пустой", kopiya({ nomer: "" }), /номер «»/],
    ["номер с пробелом", kopiya({ nomer: "проверка 1" }), /без пробелов/],
    ["номер длиннее 64", kopiya({ nomer: "x".repeat(65) }), /от 1 до 64/],
    ["статус не ready", kopiya({ status: "processing" as never }), /только при «ready»/],
  ];
  it.each(plohie)("%s", (_nazvanie, vhod, ozhidanie) => {
    const bed = nesoglasovannosti(vhod);
    expect(bed.length).toBeGreaterThan(0);
    expect(bed.join(" | ")).toMatch(ozhidanie);
    expect(() => sobratVOtvety(vhod)).toThrow(/не согласован/);
  });

  it("номер ровно 64 знака — годен", () => {
    expect(nesoglasovannosti(kopiya({ nomer: "x".repeat(64) }))).toEqual([]);
  });
});

describe("M7 v-otvety: расхождения макета названы", () => {
  it("кнопки и поля — span; номера шагов в izvlecheno.json нет", () => {
    const r = rashozhdeniyaMaketa();
    expect(r).toHaveLength(3);
    expect(r.filter((x) => x.includes("span"))).toHaveLength(2);
    expect(r.some((x) => x.includes("номера шагов 1–4"))).toBe(true);
  });
});
