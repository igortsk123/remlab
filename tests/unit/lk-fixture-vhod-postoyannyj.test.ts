// Z3158 (план Астры №862, тип А): состояние «postoyannyj» входа в Админ собирается из известного входа, результат предсказуем.
import { describe, expect, it } from "vitest";

import {
  PHONE_PATTERN,
  POSTOYANNYJ_CODE_LENGTH,
  POSTOYANNYJ_INPUT,
  POSTOYANNYJ_TEXTS,
  codeDigits,
  postoyannyjStateView,
  postoyannyjView,
} from "./fixtures/lk/vhod/postoyannyj";

describe("вход в Админ: состояние postoyannyj", () => {
  it("из известного входа получается ровно этот вид (слова макета, порядок, оба поля пустые, подсказка закрыта)", () => {
    expect(postoyannyjView({ phone: "", code: "", hintOpen: false })).toEqual({
      state: "postoyannyj",
      step: "postoyannyj",
      brand: "RemLab Админ",
      heading: "Постоянный код",
      lead: "Телефон и код из 6 цифр",
      fields: [
        { kind: "phone", label: "Телефон", placeholder: "+7 900 123-45-67", value: "", empty: true, error: null },
        { kind: "code", label: "Постоянный код", placeholder: "6 цифр", digits: 0, empty: true, complete: false, masked: true },
      ],
      submit: { label: "Войти", disabled: false },
      link: { kind: "telegram-code", label: "Получить код в Телеграме" },
      noAccess: "Нет доступа? Попросите подключить ваш телефон.",
      hint: { open: false, text: null, buttonLabel: "Подсказка" },
      demoNote: "Макет · данные условные",
      ready: false,
      counts: { fields: 2, buttons: 1, links: 1, errors: 0, texts: 9 },
    });
    expect(postoyannyjStateView()).toEqual(postoyannyjView(POSTOYANNYJ_INPUT));
  });

  it("воспроизводимо: тот же вход — тот же вид; вход не меняется; два вызова не делят общие объекты", () => {
    const input = { phone: "+7 900 123-45-67", code: "123456", hintOpen: true };
    const before = JSON.stringify(input);
    const a = postoyannyjView(input);
    const b = postoyannyjView(input);
    expect(a).toEqual(b);
    expect(JSON.stringify(input)).toBe(before);
    a.fields[0].value = "испорчено";
    a.hint.open = false;
    expect(postoyannyjView(input).fields[0].value).toBe("+7 900 123-45-67");
    expect(postoyannyjView(input).hint.open).toBe(true);
  });

  it("подсказка раскрыта (postoyannyj-podskazka) — текст есть и считается; закрыта — текста нет, остальное то же", () => {
    const closed = postoyannyjView({ phone: "", code: "", hintOpen: false });
    const open = postoyannyjView({ phone: "", code: "", hintOpen: true });
    expect(open.state).toBe("postoyannyj-podskazka");
    expect(open.hint).toEqual({ open: true, text: "Постоянный код из 6 цифр вам выдали. Бот не нужен.", buttonLabel: "Подсказка" });
    expect(closed.hint).toEqual({ open: false, text: null, buttonLabel: "Подсказка" });
    expect(open.counts.texts).toBe(closed.counts.texts + 1);
    expect({ ...open, state: closed.state, hint: closed.hint, counts: closed.counts }).toEqual(closed);
  });

  it("номер: пусто — не ошибка; не по виду макета — ошибка с подписью макета; по виду — чисто", () => {
    const empty = postoyannyjView({ phone: "   ", code: "", hintOpen: false });
    expect(empty.fields[0]).toMatchObject({ value: "", empty: true, error: null });
    for (const bad of ["+7 900 123-4", "89001234567", "+7 900 123-45-6x", "+7 900 1234-567"]) {
      const v = postoyannyjView({ phone: bad, code: "", hintOpen: false });
      expect(v.fields[0], bad).toMatchObject({ empty: false, error: POSTOYANNYJ_TEXTS.phoneError });
      expect(v.counts.errors, bad).toBe(1);
      expect(v.counts.texts, bad).toBe(10);
      expect(v.ready, bad).toBe(false);
    }
    const good = postoyannyjView({ phone: "  +7 900 123-45-67 ", code: "", hintOpen: false });
    expect(good.fields[0]).toMatchObject({ value: "+7 900 123-45-67", empty: false, error: null });
    expect(good.counts.errors).toBe(0);
    expect(POSTOYANNYJ_TEXTS.phoneError).toBe("Проверьте номер: он должен быть вида +7 900 123-45-67.");
    expect(PHONE_PATTERN.test(POSTOYANNYJ_TEXTS.phonePlaceholder)).toBe(true);
  });

  it("номер: лишние знаки вокруг номера отвергаются — шаблон привязан и к началу, и к концу", () => {
    const lishnie = [
      "+7 900 123-45-678", // лишняя цифра в конце
      "+7 900 123-45-67x", // буква в конце
      "1+7 900 123-45-67", // знак в начале
      "++7 900 123-45-67", // второй плюс в начале
      "8 +7 900 123-45-67", // номер внутри строки
      "+7 900 123-45-67\nabc", // вторая строка после номера
      "abc\n+7 900 123-45-67", // строка перед номером
      "7 900 123-45-67", // нет плюса в начале
    ];
    for (const bad of lishnie) {
      expect(PHONE_PATTERN.test(bad), JSON.stringify(bad)).toBe(false);
      const v = postoyannyjView({ phone: bad, code: "123456", hintOpen: false });
      expect(v.fields[0], JSON.stringify(bad)).toMatchObject({ empty: false, error: POSTOYANNYJ_TEXTS.phoneError });
      expect(v.ready, JSON.stringify(bad)).toBe(false);
    }
    expect(PHONE_PATTERN.test("+7 900 123-45-67")).toBe(true);
  });

  it("код: считаются только цифры; ровно 6 цифр и больше ничего — полный; 5, 7 и «12345a» — нет", () => {
    expect(POSTOYANNYJ_CODE_LENGTH).toBe(6);
    expect(codeDigits("")).toBe(0);
    expect(codeDigits("12 34")).toBe(4);
    const view = (code: string) => postoyannyjView({ phone: "+7 900 123-45-67", code, hintOpen: false }).fields[1];
    expect(view("123456")).toMatchObject({ digits: 6, empty: false, complete: true });
    expect(view("12345")).toMatchObject({ digits: 5, complete: false });
    expect(view("1234567")).toMatchObject({ digits: 7, complete: false });
    expect(view("12345a")).toMatchObject({ digits: 5, complete: false });
    expect(view("12 3456")).toMatchObject({ digits: 6, complete: false });
    expect(view("")).toMatchObject({ digits: 0, empty: true, complete: false });
  });

  it("готово к отправке — только когда номер подходит, код полный и отправка не идёт; занято закрывает одну кнопку «Войти»", () => {
    const ok = { phone: "+7 900 123-45-67", code: "123456", hintOpen: false };
    expect(postoyannyjView(ok).ready).toBe(true);
    expect(postoyannyjView({ ...ok, phone: "+7 900 123-4" }).ready).toBe(false);
    expect(postoyannyjView({ ...ok, phone: "" }).ready).toBe(false);
    expect(postoyannyjView({ ...ok, code: "12345" }).ready).toBe(false);
    const busy = postoyannyjView({ ...ok, busy: true });
    expect(busy.ready).toBe(false);
    expect(busy.submit).toEqual({ label: "Войти", disabled: true });
    expect({ ...busy, ready: true, submit: { label: "Войти", disabled: false } }).toEqual(postoyannyjView(ok));
    expect(postoyannyjView({ ...ok, busy: false }).submit.disabled).toBe(false);
  });

  it("сам код и введённые цифры в вид не попадают: только число цифр и пометка «скрыто»", () => {
    const secret = "987654";
    const v = postoyannyjView({ phone: "+7 900 123-45-67", code: secret, hintOpen: true });
    expect(JSON.stringify(v)).not.toContain(secret);
    expect(v.fields[1]).toEqual({
      kind: "code",
      label: "Постоянный код",
      placeholder: "6 цифр",
      digits: 6,
      empty: false,
      complete: true,
      masked: true,
    });
  });

  it("на экране нет ни адресов, ни ключей, ни настоящих людей: только слова макета", () => {
    const all = JSON.stringify(postoyannyjStateView());
    expect(all).not.toMatch(/https?:|@|\d{7,}|token|secret/i);
    // каждое слово макета, кроме подписи ошибки и текста подсказки, попадает на закрытый пустой экран; подсказка — на раскрытый
    const open = JSON.stringify(postoyannyjView({ ...POSTOYANNYJ_INPUT, hintOpen: true }));
    const onlyOnDemand = new Set(["phoneError", "hint"]);
    for (const [key, text] of Object.entries(POSTOYANNYJ_TEXTS)) {
      if (onlyOnDemand.has(key)) continue;
      expect(all, key).toContain(text);
    }
    expect(open).toContain(POSTOYANNYJ_TEXTS.hint);
    expect(all).not.toContain(POSTOYANNYJ_TEXTS.hint);
    expect(all).not.toContain(POSTOYANNYJ_TEXTS.phoneError);
  });
});
