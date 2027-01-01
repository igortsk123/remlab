// Z3168: словарь RU → EN экрана vozvrat (кабинет партнёра → «Возврат остатка»). Проверяется: ключи RU и EN совпадают в обе стороны, в английском нет кириллицы,
// нет пустых строк, подстановки одинаковы; русский словарь покрывает все надписи 10 состояний макета и не содержит лишних; английский = перевод макета
// (slov-en.tsv); множественное число; спорные слова перечислены все и у каждого есть второй вариант.
import { describe, expect, it } from "vitest";
import { VOZVRAT_EN, VOZVRAT_RU, VOZVRAT_SPORNOE, type VozvratKey } from "@/lib/lk/en/vozvrat";

/** Надписи 10 состояний из maket-vse/sverka-en-dannye/izvlecheno.json (ключ vozvrat, без меню и без примеров данных «ООО «Лофт»», «АО «Банк Пример»»,
 *  «№ 2 и № 3», «Макет · данные условные»), по порядку на экране, и их перевод из maket-vse/vozdukh/vozvrat/slov-en.tsv (спорные — первым вариантом). */
const MAKET_RU = [
  "Возврат остатка",
  "Деньги за неиспользованные планировки.",
  "планировок на лимите",
  "можно вернуть",
  "не вернём",
  "срок вышел 01.12.2026",
  "Пакеты",
  "Пакет",
  "Цена",
  "Осталось",
  "Срок",
  "К возврату",
  "до 20.11.2027",
  "до 02.07.2027",
  "использован",
  "сгорел 01.12.2026",
  "Запрос",
  "Весь остаток",
  "Часть",
  "Куда вернуть",
  "Получатель",
  "ИНН",
  "КПП",
  "БИК",
  "Банк",
  "Расчётный счёт",
  "Корр. счёт",
  "Вернём 262 880 ₽ · 1 252 планировок",
  "Срок — по договору",
  "Запросить возврат",
  "Запросы",
  "Сумма",
  "Планировок",
  "Статус",
  "Отклонён",
  "Сумма больше остатка пакета № 2",
  "Отправлен",
  "21.10 · п/п № 318",
  "Отозван",
  "Вы отозвали",
  "Цена — та, по которой пакет куплен. Срок пакета — 12 месяцев.",
  "Подсказка",
  "Деньги вернём на счёт вашей организации: ИНН должен совпасть с договором. Лимит уменьшится; вернуть планировки можно только новым пакетом.",
  "Сколько вернуть",
  "Выйдет 99 880 ₽: планировки целые, на 120 ₽ меньше.",
  "Вернём 99 880 ₽ · 437 планировок",
  "Подтвердите возврат",
  "Вернём",
  "Куда",
  "р/с •••• 4417",
  "Лимит после",
  "На 120 ₽ меньше запрошенного: планировки целые.",
  "Понимаю: вернуть планировки можно только новым пакетом.",
  "Отмена",
  "Подтвердить",
  "Больше остатка. Можно не больше 262 880 ₽.",
  "Исправьте сумму",
  "Договора пока нет",
  "Возврат — по договору. Напишите в чат: мы загрузим его.",
  "Написать в чат",
  "Запросов не было",
  "Когда отправите запрос, он появится здесь.",
  "Остатка нет",
  "Пакеты использованы или сгорели. Вернуть нечего.",
  "Открыть «Лимит»",
  "Запрос не отправился.",
  "Ничего не списано. Если не выйдет — напишите в чат, код R-7F3K.",
  "Повторить",
  "ИНН не указан.",
  "Возврат — только на счёт организации с этим ИНН. Его заполняет администратор в «Компании».",
  "Открыть «Компанию»",
  "не указан",
  "Один запрос за раз: пока этот рассматривают, новый не подать.",
  "Подан",
  "Ждёт проверки · срок по договору",
  "Отозвать",
  "В работе",
  "Менеджер проверяет · срок по договору",
  "Отозвать запрос?",
  "Срок пакета от 01.12.2025 вышел, пока запрос ждал. Если отозвать, 18 планировок вернутся в него и сразу сгорят. Если оставить — деньги за них вернём.",
  "Оставить запрос"
] as const;
const MAKET_EN = [
  "Remainder refund",
  "Money for unused floor plans.",
  "floor plans on your allowance",
  "can be refunded",
  "won't be refunded",
  "term ended 01/12/2026",
  "Bundles",
  "Bundle",
  "Price",
  "Remaining",
  "Valid until",
  "To refund",
  "until 20/11/2027",
  "until 02/07/2027",
  "used up",
  "expired 01/12/2026",
  "Request",
  "Whole remainder",
  "Part of it",
  "Where to refund",
  "Recipient",
  "INN (tax ID)",
  "KPP (tax registration reason code)",
  "BIK (bank ID code)",
  "Bank",
  "Settlement account",
  "Correspondent account",
  "We'll refund 262,880 ₽ · 1,252 floor plans",
  "Deadline — per the contract",
  "Request a refund",
  "Requests",
  "Amount",
  "Floor plans",
  "Status",
  "Declined",
  "Amount exceeds the balance of bundle No. 2",
  "Sent",
  "21 Oct · payment order no. 318",
  "Withdrawn",
  "You withdrew it",
  "The price is the one the bundle was bought at. A bundle is valid for 12 months.",
  "Help",
  "We'll return the money to your organisation's account: the INN must match the contract. Allowance will go down; floor plans can be restored only with a new bundle.",
  "How much to refund",
  "It comes to 99,880 ₽: floor plans are counted whole, so it is 120 ₽ less.",
  "We'll refund 99,880 ₽ · 437 floor plans",
  "Confirm the refund",
  "We'll refund",
  "Refund to",
  "acct •••• 4417",
  "Allowance after",
  "120 ₽ less than requested: floor plans are counted whole.",
  "I understand: floor plans can only be restored with a new bundle.",
  "Cancel",
  "Confirm",
  "More than the remainder. The maximum is 262,880 ₽.",
  "Correct the amount",
  "No contract yet",
  "Refunds are made under the contract. Message us in chat — we'll upload it.",
  "Message us in chat",
  "There have been no requests",
  "Once you send a request, it will appear here.",
  "No remainder",
  "Bundles have been used up or have expired. There is nothing to refund.",
  "Open \"Allowance\"",
  "The request wasn't sent.",
  "Nothing was deducted. If it doesn't work, message us in chat, code R-7F3K.",
  "Try again",
  "INN not provided.",
  "Refunds go only to the account of the organisation with this INN. The administrator fills it in under \"Company\".",
  "Open \"Company\"",
  "not provided",
  "One request at a time: while this one is being reviewed, you can't submit a new one.",
  "Submitted",
  "Awaiting review · deadline per the contract",
  "Withdraw",
  "In progress",
  "Manager is reviewing · deadline per the contract",
  "Withdraw the request?",
  "The bundle from 01/12/2025 expired while your request was waiting. If you withdraw it, the 18 floor plans go back into it and expire immediately. If you keep it, we'll refund the money for them.",
  "Keep the request"
] as const;

type Vals = Record<string, string>;
/** Какие строки покажет экран макета: ключ и значения подстановок по-русски и по-английски (числа и даты — как в примере макета). */
const SHOWN: { k: VozvratKey; ru?: Vals; en?: Vals }[] = [
  { k: "page.title" }, { k: "page.lead" }, { k: "summary.onLimit" }, { k: "summary.refundable" }, { k: "summary.notRefundable" },
  { k: "summary.expired", ru: { date: "01.12.2026" }, en: { date: "01/12/2026" } },
  { k: "packs.title" }, { k: "col.pack" }, { k: "col.price" }, { k: "col.remaining" }, { k: "col.validUntil" }, { k: "col.toRefund" },
  { k: "pack.until", ru: { date: "20.11.2027" }, en: { date: "20/11/2027" } },
  { k: "pack.until", ru: { date: "02.07.2027" }, en: { date: "02/07/2027" } },
  { k: "pack.used" }, { k: "pack.burned", ru: { date: "01.12.2026" }, en: { date: "01/12/2026" } },
  { k: "request.title" }, { k: "request.whole" }, { k: "request.part" },
  { k: "account.title" }, { k: "account.recipient" }, { k: "account.inn" }, { k: "account.kpp" }, { k: "account.bik" }, { k: "account.bank" },
  { k: "account.settlement" }, { k: "account.correspondent" },
  // Макет пишет «1 252 планировок» (по правилам — «планировки», форма few): строку берём как в макете, форма many.
  { k: "total.refund.many", ru: { amount: "262 880", n: "1 252" }, en: { amount: "262,880", n: "1,252" } },
  { k: "total.deadline" }, { k: "total.submit" }, { k: "requests.title" }, { k: "col.amount" }, { k: "col.plans" }, { k: "col.status" },
  { k: "status.declined" }, { k: "status.declined.overPack", ru: { no: "2" }, en: { no: "2" } }, { k: "status.sent" },
  { k: "status.sent.payment", ru: { date: "21.10", no: "318" }, en: { date: "21 Oct", no: "318" } },
  { k: "status.withdrawn" }, { k: "status.withdrawn.byYou" }, { k: "packs.help.text" }, { k: "help.label" }, { k: "account.help.text" },
  { k: "request.amount.aria" }, { k: "request.rounded", ru: { amount: "99 880", diff: "120" }, en: { amount: "99,880", diff: "120" } },
  { k: "total.refund.many", ru: { amount: "99 880", n: "437" }, en: { amount: "99,880", n: "437" } },
  { k: "confirm.aria" }, { k: "confirm.refund" }, { k: "confirm.to" }, { k: "confirm.account", ru: { last4: "4417" }, en: { last4: "4417" } },
  { k: "confirm.limitAfter" }, { k: "confirm.rounded", ru: { diff: "120" }, en: { diff: "120" } }, { k: "confirm.understand" },
  { k: "confirm.cancel" }, { k: "confirm.submit" },
  { k: "amount.tooBig", ru: { amount: "262 880" }, en: { amount: "262,880" } }, { k: "total.fixAmount" },
  { k: "noContract.title" }, { k: "noContract.text" }, { k: "action.chat" }, { k: "requests.empty.title" }, { k: "requests.empty.text" },
  { k: "noRemainder.title" }, { k: "noRemainder.text" }, { k: "noRemainder.openLimit" },
  { k: "error.title" }, { k: "error.text", ru: { code: "R-7F3K" }, en: { code: "R-7F3K" } }, { k: "error.retry" },
  { k: "noInn.title" }, { k: "noInn.text" }, { k: "noInn.openCompany" }, { k: "account.notSet" }, { k: "requests.oneAtATime" },
  { k: "status.submitted" }, { k: "status.submitted.note" }, { k: "action.withdraw" }, { k: "status.inProgress" }, { k: "status.inProgress.note" },
  { k: "withdraw.aria" }, { k: "withdraw.expired.many", ru: { date: "01.12.2025", n: "18" }, en: { date: "01/12/2025", n: "18" } }, { k: "withdraw.keep" },
];
/** Формы множественного числа, которых в примере макета нет (1 и 2–4). */
const PLURAL_ONLY: VozvratKey[] = ["total.refund.one", "total.refund.few", "withdraw.expired.one", "withdraw.expired.few"];

const fill = (s: string, vals: Vals = {}) =>
  s.replace(/\{(\w+)\}/g, (_, k: string) => {
    if (!(k in vals)) throw new Error(`нет значения для {${k}} в «${s}»`);
    return vals[k]!;
  });
const slots = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const ruKeys = Object.keys(VOZVRAT_RU).sort() as VozvratKey[];
const enKeys = Object.keys(VOZVRAT_EN).sort() as VozvratKey[];
const CYR = /[\u0400-\u04FF]/;

describe("Z3168 · EN-словарь vozvrat (Возврат остатка)", () => {
  it("каждый ключ русского словаря есть в английском, и лишних ключей в английском нет", () => {
    for (const k of ruKeys) expect(Object.prototype.hasOwnProperty.call(VOZVRAT_EN, k), `нет EN для «${k}»`).toBe(true);
    expect(enKeys).toEqual(ruKeys);
  });

  it("в английских строках нет кириллицы", () => {
    for (const k of enKeys) expect(VOZVRAT_EN[k], k).not.toMatch(CYR);
  });

  it("пустых строк нет ни в русском, ни в английском", () => {
    for (const k of ruKeys) {
      expect(VOZVRAT_RU[k].trim(), `RU ${k}`).not.toBe("");
      expect(VOZVRAT_EN[k].trim(), `EN ${k}`).not.toBe("");
    }
  });

  it("подстановки в русском и английском одинаковы — перевод не теряет сумму, число или дату", () => {
    for (const k of ruKeys) expect(slots(VOZVRAT_EN[k]), k).toEqual(slots(VOZVRAT_RU[k]));
  });

  it("каждый ключ словаря виден на экране макета или это форма множественного числа — лишних ключей нет", () => {
    const used = new Set<VozvratKey>([...SHOWN.map((s) => s.k), ...PLURAL_ONLY]);
    expect([...used].sort()).toEqual(ruKeys);
  });

  it("русский словарь = надписи 10 состояний макета: все на месте, лишних нет", () => {
    expect(SHOWN.map((s) => fill(VOZVRAT_RU[s.k], s.ru))).toEqual([...MAKET_RU]);
  });

  it("английский словарь = перевод макета (slov-en.tsv vozvrat): все на месте, лишних нет", () => {
    expect(SHOWN.map((s) => fill(VOZVRAT_EN[s.k], s.en))).toEqual([...MAKET_EN]);
  });

  it("множественное число: три формы по-русски, в английском единственное только у одного", () => {
    const forms = (d: Record<VozvratKey, string>, base: "total.refund" | "withdraw.expired") =>
      (["one", "few", "many"] as const).map((f, i) => fill(d[`${base}.${f}` as VozvratKey], { amount: "500", date: "01.12.2025", n: String([1, 3, 5][i]) }));
    expect(forms(VOZVRAT_RU, "total.refund")).toEqual(["Вернём 500 ₽ · 1 планировка", "Вернём 500 ₽ · 3 планировки", "Вернём 500 ₽ · 5 планировок"]);
    expect(forms(VOZVRAT_EN, "total.refund")).toEqual(["We'll refund 500 ₽ · 1 floor plan", "We'll refund 500 ₽ · 3 floor plans", "We'll refund 500 ₽ · 5 floor plans"]);
    const ru = forms(VOZVRAT_RU, "withdraw.expired");
    expect(ru[0]).toContain("1 планировка вернётся в него и сразу сгорит. Если оставить — деньги за неё вернём.");
    expect(ru[1]).toContain("3 планировки вернутся в него и сразу сгорят. Если оставить — деньги за них вернём.");
    expect(ru[2]).toContain("5 планировок вернутся в него и сразу сгорят. Если оставить — деньги за них вернём.");
    const en = forms(VOZVRAT_EN, "withdraw.expired");
    expect(en[0]).toContain("the 1 floor plan goes back into it and expires immediately. If you keep it, we'll refund the money for it.");
    expect(en[1]).toContain("the 3 floor plans go back into it and expire immediately. If you keep it, we'll refund the money for them.");
    expect(en[2]).toContain("the 5 floor plans go back into it and expire immediately. If you keep it, we'll refund the money for them.");
  });

  it("спорные слова: каждая строка с «пакет»/«лимит» в списке, выбран первый вариант, второй — той же строкой с другим словом", () => {
    const withWord = ruKeys.filter((k) => /пакет|лимит/i.test(VOZVRAT_RU[k]));
    expect(Object.keys(VOZVRAT_SPORNOE).sort()).toEqual(withWord);
    for (const k of withWord) {
      const s = VOZVRAT_SPORNOE[k]!;
      const en = VOZVRAT_EN[k];
      expect(en, k).toMatch(/bundle|allowance/i);
      expect(en, k).not.toMatch(/\bpacks?\b|\bbalance after\b|your balance|"Balance"/i);
      expect(s.drugoj, k).toMatch(/\bpacks?\b|balance/i);
      expect(s.drugoj, k).not.toMatch(/bundle|allowance/i);
      expect(s.drugoj, k).not.toMatch(CYR);
      expect(slots(s.drugoj), k).toEqual(slots(en));
      const words = s.slovo.split(", ");
      for (const w of words) expect(VOZVRAT_RU[k].toLowerCase(), `${k}: слово «${w}»`).toContain(w);
    }
  });

  it("примеры данных и служебные строки макета в словарь не попали", () => {
    const all = ruKeys.map((k) => VOZVRAT_RU[k]).join("\n");
    for (const s of ["Лофт", "Банк Пример", "Макет", "данные условные", "262 880", "99 880", "4417", "R-7F3K", "2026", "2027"]) expect(all, s).not.toContain(s);
  });
});
