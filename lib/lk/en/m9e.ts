// Словарь экрана «Отчёт → Воронка» кабинета партнёра, макет M9e (Z3163, план Астры 5.6): русские и английские надписи «ключ → строка».
// Только то, что видит пользователь: заголовки, подписи полей, кнопки, названия шагов и столбцов воронки, подсказки, пустое состояние и ошибки.
// Не переводим и сюда не кладём: имена из примера (Анна Петрова, Иван Сидоров, Олег Смирнов), пример периода «С 1 по 30 декабря» (его соберёт код из дат),
// пометку макета «Макет · данные условные…» и пункты общего меню (Месячный акт, Отчёт для акта, Доход по ссылкам, Возврат остатка) — у меню свой словарь.
// Источник русских строк — maket-vse/sverka-en-dannye/izvlecheno.json (ключ m9e), английских — maket-vse/vozdukh/m9e/slov-en.tsv; «Отчёт → Report», «Показать → Show»
// и «Повторить → Retry» — по действующим словарям кабинета (kompaniya-4, PlansView). Глоссарий действующий: Готово = Done и прочие слова не менялись.
// Спорные слова НЕ решены, оставлены как в макете и перечислены в `SPORNYE_M9E`: решение за человеком. Словарь к страницам пока не подключён (отдельная задача).

export type Yazyk = "ru" | "en";

export const RU_M9E = {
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
} as const;

export type KlyuchM9e = keyof typeof RU_M9E;

export const EN_M9E: Readonly<Record<KlyuchM9e, string>> = {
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

/** Спорные слова: в макете оставлены как есть, решение за человеком. Ключ словаря → что именно спорно. */
export const SPORNYE_M9E: Readonly<Partial<Record<KlyuchM9e, string>>> = {
  "pusto.tekst": "«Задания»: Floor plans (agent-1, agent-2) или Jobs (kompaniya-1) — в строке оставлен знак {Floor plans|Jobs}, выбрать один вариант до подключения к странице",
  "podskazka.aria": "«Подсказка»: Hint или Help",
  "vkladka.akt": "«акт»: Statement (в макете) или Usage report (kompaniya-4) — термин не согласован",
};

/** Строка по ключу и языку. */
export function tekstM9e(key: KlyuchM9e, yazyk: Yazyk): string {
  return yazyk === "en" ? EN_M9E[key] : RU_M9E[key];
}
