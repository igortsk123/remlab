import { describe, expect, it } from "vitest";
import { EN_M9E, RU_M9E, SPORNYE_M9E, tekstM9e, type KlyuchM9e } from "@/lib/lk/en/m9e";

// Z3163 (план Астры 5.6): словарь экрана «Отчёт → Воронка» (макет M9e) на русском и английском.
// Эталоны ниже — отдельные копии: русские строки из maket-vse/sverka-en-dannye/izvlecheno.json (m9e, без меню, имён из примера, примера периода и пометки макета),
// английские — из maket-vse/vozdukh/m9e/slov-en.tsv и действующих словарей кабинета. Они не берутся из словаря, поэтому ошибка перевода или потерянная строка заметна.
const ETALON_RU: Record<string, string> = {
  "otchet.zagolovok": "Отчёт",
  "otchet.podzagolovok": "Списания и путь ссылок покупателей",
  "vkladka.akt": "Для акта",
  "vkladka.voronka": "Воронка",
  "pole.s": "С",
  "pole.po": "По",
  "knopka.pokazat": "Показать",
  "shag.otpravili-ssylku": "Отправили ссылку",
  "shag.otkryli-kvartiru": "Открыли квартиру",
  "shag.vybirali-mebel": "Выбирали мебель",
  "shag.pereshli-v-magazin": "Перешли в магазин",
  "voronka.dannye-s": "Данные собираем с 20 декабря.",
  "sotrudniki.zagolovok": "По сотрудникам",
  "sotrudniki.kolonka-sotrudnik": "Сотрудник",
  "sotrudniki.kolonka-otpravili": "Отправили",
  "sotrudniki.kolonka-otkryli": "Открыли",
  "sotrudniki.kolonka-vybirali": "Выбирали",
  "sotrudniki.kolonka-magazin": "Магазин",
  "sotrudniki.itogo": "Всего",
  "podskazka.tekst": "Сколько ссылок дошло до каждого шага; % — доля от предыдущего шага. Шаг считается, только если пройдены все прежние. Считаем ссылки и визиты, а не людей: имён и телефонов покупателей мы не храним. Чем всё закончилось — сделкой или нет, вы считаете сами.",
  "podskazka.aria": "Подсказка",
  "podskazka.otpravili": "ссылку получил покупатель",
  "podskazka.otkryli": "хотя бы раз",
  "podskazka.vybirali": "меняли товары в квартире",
  "podskazka.magazin": "ушли по товару в магазин",
  "pusto.zagolovok": "За этот период ссылок не отправляли",
  "pusto.tekst": "Выберите другие даты или отправьте ссылку из «Заданий».",
  "oshibka.zagolovok": "Не получилось посчитать.",
  "oshibka.tekst": "Попробуйте ещё раз.",
  "oshibka.povtorit": "Повторить",
  "daty.oshibka": "Дата «По» раньше даты «С»",
};

const ETALON_EN: Record<string, string> = {
  "otchet.zagolovok": "Report",
  "otchet.podzagolovok": "Deductions and the path of buyer links",
  "vkladka.akt": "For the statement",
  "vkladka.voronka": "Funnel",
  "pole.s": "From",
  "pole.po": "To",
  "knopka.pokazat": "Show",
  "shag.otpravili-ssylku": "Sent the link",
  "shag.otkryli-kvartiru": "Opened the flat",
  "shag.vybirali-mebel": "Browsed furniture",
  "shag.pereshli-v-magazin": "Went to the shop",
  "voronka.dannye-s": "We've been collecting data since 20 December.",
  "sotrudniki.zagolovok": "By staff member",
  "sotrudniki.kolonka-sotrudnik": "Staff member",
  "sotrudniki.kolonka-otpravili": "Sent",
  "sotrudniki.kolonka-otkryli": "Opened",
  "sotrudniki.kolonka-vybirali": "Browsed",
  "sotrudniki.kolonka-magazin": "Shop",
  "sotrudniki.itogo": "Total",
  "podskazka.tekst": "How many links reached each step; % is the share of the previous step. A step counts only if all earlier steps were completed. We count links and visits, not people: we don't store buyers' names or phone numbers. How it all ended — a deal or not — you track yourself.",
  "podskazka.aria": "Hint",
  "podskazka.otpravili": "the buyer received the link",
  "podskazka.otkryli": "at least once",
  "podskazka.vybirali": "swapped items in the flat",
  "podskazka.magazin": "went to the shop for an item",
  "pusto.zagolovok": "No links were sent in this period",
  "pusto.tekst": 'Choose other dates or send a link from "{Floor plans|Jobs}".',
  "oshibka.zagolovok": "Couldn't calculate",
  "oshibka.tekst": "Please try again.",
  "oshibka.povtorit": "Retry",
  "daty.oshibka": 'The "To" date is earlier than the "From" date',
};

const CYRILLIC = /[\u0400-\u04FF]/;
const klyuchi = Object.keys(RU_M9E) as KlyuchM9e[];

describe("EN-словарь экрана m9e «Отчёт → Воронка»", () => {
  it("русский словарь — ровно 31 строка макета, слово в слово (с «ё»)", () => {
    expect(RU_M9E).toEqual(ETALON_RU);
    expect(klyuchi).toHaveLength(31);
  });

  it("английский словарь — ровно те переводы, что в макете и действующих словарях", () => {
    expect(EN_M9E).toEqual(ETALON_EN);
  });

  it("каждый ключ русского словаря есть в английском, и наоборот лишних ключей нет", () => {
    expect(Object.keys(EN_M9E).sort()).toEqual([...klyuchi].sort());
    for (const k of klyuchi) expect(Object.prototype.hasOwnProperty.call(EN_M9E, k), k).toBe(true);
  });

  it("в английских строках нет кириллицы, включая «ё» и «ёлочки»", () => {
    for (const k of klyuchi) expect(CYRILLIC.test(EN_M9E[k]), `${k}: ${EN_M9E[k]}`).toBe(false);
  });

  it("пустых строк нет ни в русском, ни в английском; пробелов по краям нет", () => {
    for (const k of klyuchi) {
      for (const s of [RU_M9E[k], EN_M9E[k]]) {
        expect(s.trim(), k).not.toBe("");
        expect(s, k).toBe(s.trim());
      }
    }
  });

  it("в русских строках есть кириллица (не подложен английский вместо русского)", () => {
    for (const k of klyuchi) expect(CYRILLIC.test(RU_M9E[k]), k).toBe(true);
  });

  it("английская строка не равна русской ни у одного ключа", () => {
    for (const k of klyuchi) expect(EN_M9E[k], k).not.toBe(RU_M9E[k]);
  });

  it("не переводились и в словарь не попали: имена из примера, пример периода, пометка макета, пункты общего меню", () => {
    const vse = [...Object.values(RU_M9E), ...Object.values(EN_M9E)].join("\n");
    for (const lishnee of ["Анна Петрова", "Иван Сидоров", "Олег Смирнов", "Anna Petrova", "Ivan Sidorov", "Oleg Smirnov", "С 1 по 30 декабря", "Макет", "Месячный акт", "Monthly statement", "Отчёт для акта", "Доход по ссылкам", "Возврат остатка"]) {
      expect(vse.includes(lishnee), lishnee).toBe(false);
    }
  });

  it("спорные слова не решены: в строке про «Задания» оставлен знак выбора {Floor plans|Jobs}, все спорные ключи — настоящие и описаны", () => {
    expect(EN_M9E["pusto.tekst"]).toContain("{Floor plans|Jobs}");
    expect(Object.keys(SPORNYE_M9E).sort()).toEqual(["podskazka.aria", "pusto.tekst", "vkladka.akt"]);
    for (const [k, prichina] of Object.entries(SPORNYE_M9E)) {
      expect(klyuchi.includes(k as KlyuchM9e), k).toBe(true);
      expect(prichina!.length, k).toBeGreaterThan(10);
    }
    // знак выбора стоит только в спорной строке: в остальных его нет
    for (const k of klyuchi) if (k !== "pusto.tekst") expect(EN_M9E[k].includes("{"), k).toBe(false);
  });

  it("tekstM9e отдаёт русский или английский по языку", () => {
    expect(tekstM9e("knopka.pokazat", "ru")).toBe("Показать");
    expect(tekstM9e("knopka.pokazat", "en")).toBe("Show");
    expect(tekstM9e("pole.s", "en")).toBe("From");
    expect(tekstM9e("pole.po", "en")).toBe("To");
    expect(tekstM9e("daty.oshibka", "en")).toBe('The "To" date is earlier than the "From" date');
  });
});
