import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { PHONE_HINT, checkPhoneInput, formatPhone, maskPhone, normalizePhone } from "@/lib/lk/phone";

// Z4041 (план Астры №32): поле «Телефон» входа — действующие записи принимаются и приводятся к 7XXXXXXXXXX, ошибочные получают понятную подсказку. Чистые функции, без базы и без экрана.
// Ожидаемое выписано вручную, не выводом кода. Пять видов записи из `lk-partner-phone.test.ts` здесь не повторяются — тут остальные привычные записи, границы длины и подсказки.

const N = "79001234567";

describe("телефон РФ: привычные записи → 7XXXXXXXXXX", () => {
  const OK = [
    "+7(900)123-45-67",
    "+7 900 123 45 67",
    "+7 (900) 123 45 67",
    "8(900)123-45-67",
    "8-900-123-45-67",
    "8 900 1234567",
    "7 900 123-45-67",
    "900 123 45 67",
    "(900) 123-45-67",
    "900.123.45.67",
    "+7\u00a0900\u00a0123-45-67",      // неразрывный пробел — при копировании с сайтов и из мессенджеров
    "\t+7 900 123-45-67\n",
    "+7 900 123-45-67 ",
    "тел. +7 900 123-45-67",           // подпись перед номером — буквы не цифры, мешать не должны
  ];
  it.each(OK)("«%s»", (raw) => expect(normalizePhone(raw)).toBe(N));
  it("все они дают один и тот же номер; повторная нормализация и подгонка под экран его не меняют", () => {
    expect(new Set(OK.map((x) => normalizePhone(x)))).toEqual(new Set([N]));
    expect(normalizePhone(N)).toBe(N);
    expect(normalizePhone(formatPhone(N))).toBe(N);
  });
  it("код города не меняется: 8 800 и 8 495 принимаются так же, как мобильные", () => {
    expect(normalizePhone("8 800 555 35 35")).toBe("78005553535");
    expect(normalizePhone("8 (495) 123-45-67")).toBe("74951234567");
    expect(normalizePhone("4951234567")).toBe("74951234567");
  });
});

describe("телефон РФ: ошибочное — null, а не полуправда", () => {
  const BAD: [string, unknown][] = [
    ["пусто", ""],
    ["одни пробелы", "   "],
    ["одни знаки", "+()- "],
    ["9 цифр", "900123456"],
    ["лишняя цифра в конце (12 цифр)", "+7 900 123-45-67 1"],
    ["11 цифр, но не на 7 и не на 8", "9 900 123 45 67"],
    ["11 цифр на 6", "6 900 123 45 67"],
    ["12 цифр", "+7 900 123-45-67-8"],
    ["добавочный номер прилип", "+7 900 123-45-67 доб. 12"],
    ["чужая страна", "+1 202 555 0100"],
    ["Великобритания", "+44 20 7946 0958"],
    ["буквы вместо цифр", "восемь девятьсот"],
    ["41 знак", "+7 900 123-45-67".padStart(41, " ")],
    ["число вместо строки", 79001234567],
    ["null", null],
    ["undefined", undefined],
    ["объект", { phone: N }],
  ];
  it.each(BAD)("%s", (_name, raw) => expect(normalizePhone(raw)).toBeNull());
  it("граница длины: ровно 40 знаков с верным номером — принят, 41 — нет (защита от гигантского ввода)", () => {
    const base = "+7 900 123-45-67";                 // 16 знаков
    expect(normalizePhone(base.padStart(40, " "))).toBe(N);
    expect(normalizePhone(base.padStart(41, " "))).toBeNull();
  });
});

describe("подсказка поля: checkPhoneInput", () => {
  it("верный номер — ok и номер в виде 7XXXXXXXXXX, без подсказки", () => {
    expect(checkPhoneInput("+7 (900) 123-45-67")).toEqual({ ok: true, phone: N });
    expect(checkPhoneInput("8 900 123 45 67")).toEqual({ ok: true, phone: N });
    expect(checkPhoneInput("9001234567")).toEqual({ ok: true, phone: N });
  });
  it("пусто и одни пробелы (в т. ч. неразрывные и табы) — «введите номер», а не «проверьте»", () => {
    for (const t of ["", " ", "   ", "\t\n", "\u00a0\u00a0"]) expect(checkPhoneInput(t), JSON.stringify(t)).toEqual({ ok: false, problem: "empty", hint: "Введите номер телефона." });
  });
  it("не номер — «проверьте номер» с образцом вида +7 900 123-45-67", () => {
    for (const t of ["123", "abc", "+7 900 12", "+1 202 555 0100", "7900123456789", "x".repeat(41)]) {
      expect(checkPhoneInput(t), t).toEqual({ ok: false, problem: "bad", hint: "Проверьте номер: он должен быть вида +7 900 123-45-67." });
    }
    expect(checkPhoneInput(null)).toMatchObject({ ok: false, problem: "bad" });
    expect(checkPhoneInput(undefined)).toMatchObject({ ok: false, problem: "bad" });
  });
  it("образец в подсказке сам проходит проверку и выглядит так, как номер показывают на экране (один вид везде)", () => {
    const sample = /\+7 900 123-45-67/.exec(PHONE_HINT.bad)![0];
    expect(checkPhoneInput(sample)).toEqual({ ok: true, phone: N });
    expect(formatPhone(N)).toBe(sample);
  });
  it("слова подсказок — те же, что показывает экран входа: lib/lk/login-state.ts (тексты экрана входа) не разошёлся с lib/lk/phone.ts", () => {
    const src = readFileSync(path.join(process.cwd(), "lib/lk/login-state.ts"), "utf8");
    expect(src).toContain(`emptyPhone: ${JSON.stringify(PHONE_HINT.empty)}`);
    expect(src).toContain(`badPhone: ${JSON.stringify(PHONE_HINT.bad)}`);
  });
});

describe("вид номера: formatPhone и maskPhone", () => {
  it("formatPhone даёт «+7 900 123-45-67» из нормализованного, и обратно в тот же номер", () => {
    for (const p of [N, "78005553535", "74951234567"]) expect(normalizePhone(formatPhone(p))).toBe(p);
    expect(formatPhone("78005553535")).toBe("+7 800 555-35-35");
    expect(formatPhone("74951234567")).toBe("+7 495 123-45-67");
  });
  it("formatPhone не выдумывает: не номер возвращает как есть (короткий, длинный, с 8, с плюсом)", () => {
    for (const s of ["", "bad", "7900123456", "790012345678", "89001234567", "+79001234567"]) expect(formatPhone(s)).toBe(s);
  });
  it("maskPhone прячет середину: видны код и две последние цифры, а середины «123» и «45» в тексте нет; не номер — «***» без утечки", () => {
    const m = maskPhone(N);
    expect(m).toBe("+7 900 ***-**-67");
    expect(m).not.toContain("123");
    expect(m).not.toContain("45");
    for (const s of ["", "bad", "7900123456", "89001234567", "+79001234567"]) expect(maskPhone(s)).toBe("***");
  });
});
