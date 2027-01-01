// Z3167: словарь RU → EN экрана m9c (кабинет партнёра → «Компания» → «Сертификат покупателю»). Проверяется: ключи RU и EN совпадают в обе стороны, в английском нет
// кириллицы, нет пустых строк; русский словарь покрывает все надписи состояний кабинета из макета и не содержит лишних; английский = перевод макета (slov-en.tsv и глоссарий).
import { describe, expect, it } from "vitest";
import { M9C_EN, M9C_RU, type M9cKey } from "@/lib/lk/en/m9c";

/** Надписи состояний lk-odnoj … lk-podskazka из maket-vse/sverka-en-dannye/izvlecheno.json (ключ m9c) без меню, без пометки «Макет · данные условные» и без Админа (adm-*): [русский, английский]. */
const MAKET: ReadonlyArray<readonly [string, string]> = [
  ["Компания", "Company"],
  ["Реквизиты и сотрудники", "Company details and staff"],
  ["Реквизиты · без изменений", "Company details · unchanged"],
  ["Сотрудники · без изменений", "Staff · unchanged"],
  ["Сертификат покупателю", "Certificate for the buyer"],
  ["Как задан", "How it's set"],
  ["Сумма", "Amount"],
  ["Текст покупателю:", "Message to the buyer:"],
  ["стандартный", "standard"],
  ["Одной суммой", "One amount"],
  ["Отдельно", "Separately"],
  ["На мебель", "For furniture"],
  ["На отделку", "For finishing"],
  ["Изменить", "{Change|Edit}"],
  ["Сохранить", "Save"],
  ["Отмена", "Cancel"],
  ["Задать сертификат", "Set a certificate"],
  ["Повторить", "Try again"],
  ["Подсказка", "Help"],
  ["Сколько вы дарите покупателю квартиры на мебель и отделку. Он видит три числа: сколько выбрано, сколько даёт застройщик и сколько доплатить. Своё слово покупателю — кнопка «Изменить»; пока его нет, показываем стандартный текст.",
    "How much you give the buyer of the flat for furniture and finishing. They see three numbers: how much is chosen, how much the developer covers and how much is left to pay. Use \"{Change|Edit}\" to add your own message; until then the standard text is shown."],
  ["Покупатель сам делит сумму между мебелью и отделкой.", "The buyer splits the amount between furniture and finishing themselves."],
  ["Остаток одной части на другую не переходит.", "The remainder of one part doesn't carry over to the other."],
  ["Покупатель делит сам", "The buyer splits it"],
  ["На мебель и на отделку", "For furniture and finishing"],
  ["Текст покупателю", "Message to the buyer"],
  ["по желанию", "optional"],
  ["Пусто — покажем стандартный", "Leave blank to show the standard one"],
  ["Новая сумма — для новых подборов, сохранённые не меняются.", "The new amount applies to new selections; saved ones don't change."],
  ["Введите сумму больше нуля", "Enter an amount greater than zero"],
  ["Сертификата пока нет", "No certificate yet"],
  ["Покупатель его не увидит.", "The buyer won't see it."],
  ["Меняет администратор вашей компании.", "Your company's administrator can change it."],
  ["Не получилось загрузить.", "Couldn't load."],
  ["Проверьте соединение.", "Check your connection."],
];

const ruKeys = Object.keys(M9C_RU).sort();
const enKeys = Object.keys(M9C_EN).sort();
const slots = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("Z3167 · EN-словарь m9c (Сертификат покупателю)", () => {
  it("каждый ключ русского словаря есть в английском, и лишних ключей в английском нет", () => {
    for (const k of ruKeys) expect(Object.prototype.hasOwnProperty.call(M9C_EN, k), `нет EN для «${k}»`).toBe(true);
    expect(enKeys).toEqual(ruKeys);
  });

  it("в английских строках нет кириллицы", () => {
    for (const k of enKeys) expect(M9C_EN[k as M9cKey], k).not.toMatch(/[\u0400-\u04FF]/);
  });

  it("пустых строк нет ни в русском, ни в английском", () => {
    for (const k of ruKeys) {
      expect(M9C_RU[k as M9cKey].trim(), `RU ${k}`).not.toBe("");
      expect(M9C_EN[k as M9cKey].trim(), `EN ${k}`).not.toBe("");
    }
  });

  it("подстановки {имя} в русском и английском одинаковы (у спорных слов вариант {A|B} — не подстановка)", () => {
    for (const k of ruKeys) expect(slots(M9C_EN[k as M9cKey]), k).toEqual(slots(M9C_RU[k as M9cKey]));
  });

  it("русский словарь = надписи кабинета из макета: все на месте, лишних нет", () => {
    expect(Object.values(M9C_RU).sort()).toEqual(MAKET.map(([ru]) => ru).sort());
  });

  it("английский словарь = перевод макета: пара «русская строка → английская» совпадает по каждому ключу", () => {
    const pairs = ruKeys.map((k) => [M9C_RU[k as M9cKey], M9C_EN[k as M9cKey]] as const);
    expect(pairs.sort((a, b) => a[0].localeCompare(b[0]))).toEqual([...MAKET].sort((a, b) => a[0].localeCompare(b[0])));
  });

  it("спорные слова оставлены как в макете и не решены: «Изменить» — вариантами Change|Edit, «Подсказка» — Help", () => {
    expect(M9C_EN["action.edit"]).toBe("{Change|Edit}");
    expect(M9C_EN["help.cert"]).toContain("{Change|Edit}");
    expect(M9C_EN["help.label"]).toBe("Help");
  });

  it("примеры данных и служебные строки макета в словарь не попали", () => {
    const all = [...Object.values(M9C_RU), ...Object.values(M9C_EN)].join("\n");
    for (const bad of ["Лофт-Дом", "Loft", "Северный", "Южный", "Макет", "данные условные", "Мебель-Юг"]) expect(all, bad).not.toContain(bad);
  });
});
