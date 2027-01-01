// Z3150 (план Астры №850): данные состояния vhod/kod-oshibka («Вход в Админ», неверный код) собираются из известных входных, вид предсказуем.
// Тест отличает правильное от неправильного: сверка с отдельным ожидаемым видом, доступность кнопок, счётчики, отличия от соседних состояний, границы входных, секреты.
import { describe, expect, it } from "vitest";
import { VHOD_KOD_OSHIBKA_EXPECTED, VHOD_KOD_OSHIBKA_INPUT, buildVhodKodOshibka, type VhodKodOshibkaInput, type VhodKodOshibkaView } from "./fixtures/lk/vhod/kod-oshibka";

/** Все строки, которые человек увидит на экране. */
const visible = (v: VhodKodOshibkaView): string[] => [
  v.brand.mark, v.brand.name, v.heading, v.lead.text, v.lead.phone, v.tip.label, v.tip.text,
  ...v.buttons.map((b) => b.label), ...v.fields.flatMap((f) => [f.label, f.placeholder]), v.message.text, ...v.links, v.note,
].filter((x) => x !== "");
const bad = (o: Record<string, unknown>) => () => buildVhodKodOshibka({ ...VHOD_KOD_OSHIBKA_INPUT, ...o } as unknown as VhodKodOshibkaInput);

describe("vhod / kod-oshibka: данные состояния «код из Телеграма введён неверно»", () => {
  it("из входных данных собирается ровно ожидаемый вид (сверка с отдельным литералом)", () => {
    expect(buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT)).toEqual(VHOD_KOD_OSHIBKA_EXPECTED);
  });

  it("воспроизводимо: два вызова — равные, но не один объект; правка результата не портит следующую сборку; вход не меняется", () => {
    const before = JSON.stringify(VHOD_KOD_OSHIBKA_INPUT);
    const a = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    expect(a).toEqual(buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT));
    expect(a).not.toBe(buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT));
    a.buttons[1]!.enabled = false;
    a.fields[0]!.invalid = false;
    a.links.pop();
    a.brand.name = "испорчено";
    expect(buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT)).toEqual(VHOD_KOD_OSHIBKA_EXPECTED);
    expect(JSON.stringify(VHOD_KOD_OSHIBKA_INPUT)).toBe(before);
  });

  it("это именно ошибка кода: поле «Код» подсвечено, есть сообщение «Неверный код…» (alert), error=true, empty=false", () => {
    const v = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    expect(v.fields).toEqual([{ label: "Код", placeholder: "6 цифр", invalid: true }]);
    expect(v.message).toEqual({ text: "Неверный код. Проверьте код из бота или введите постоянный.", role: "alert" });
    expect(v.error).toBe(true);
    expect(v.empty).toBe(false);
    expect(v.heading).toBe("Код из Телеграма");
  });

  it("обе кнопки доступны, главная одна — «Войти»; ошибка не блокирует ввод (блокировка — другое состояние)", () => {
    const v = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    expect(v.buttons.filter((b) => b.enabled).map((b) => b.label)).toEqual(["Открыть бота", "Войти"]);
    expect(v.buttons.filter((b) => b.primary).map((b) => b.label)).toEqual(["Войти"]);
    expect(v.buttons.some((b) => !b.enabled)).toBe(false);
  });

  it("ссылки: «Отправить код ещё раз», «Изменить номер», «Войти постоянным кодом» — по порядку; таймера «Ещё раз — через N с» нет (он в состоянии kod)", () => {
    const v = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    expect(v.links).toEqual(["Отправить код ещё раз", "Изменить номер", "Войти постоянным кодом"]);
    expect(visible(v).join("\n")).not.toMatch(/через \d+ с|Ещё раз —/);
  });

  it("не путается с соседними состояниями: нет плашки «Слишком много попыток» / «Вход откроется в» (kod-blok)", () => {
    const text = visible(buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT)).join("\n");
    expect(text).not.toMatch(/Слишком много попыток|Вход откроется/);
    expect(text).not.toMatch(/Проверьте номер/);                      // ошибка номера — состояние forma-oshibka
  });

  it("счётчики равны тому, что на экране: 1 поле (1 с ошибкой), 2 кнопки (обе доступны), 3 ссылки, 1 сообщение", () => {
    const v = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    expect(v.counters).toEqual({ fields: 1, invalidFields: 1, buttons: 2, enabledButtons: 2, disabledButtons: 0, links: 3, messages: 1 });
    expect(v.fields).toHaveLength(v.counters.fields);
    expect(v.fields.filter((f) => f.invalid)).toHaveLength(v.counters.invalidFields);
    expect(v.buttons).toHaveLength(v.counters.buttons);
    expect(v.buttons.filter((b) => b.enabled)).toHaveLength(v.counters.enabledButtons);
    expect(v.buttons.filter((b) => !b.enabled)).toHaveLength(v.counters.disabledButtons);
    expect(v.links).toHaveLength(v.counters.links);
  });

  it("вид зависит от входных: другой условный номер — другая строка «Отправили на …», остальное не меняется", () => {
    const v = buildVhodKodOshibka({ ...VHOD_KOD_OSHIBKA_INPUT, phone: "+7 900 123-00-11" });
    expect(v.lead).toEqual({ text: "Отправили на", phone: "+7 900 123-00-11" });
    expect({ ...v, lead: VHOD_KOD_OSHIBKA_EXPECTED.lead }).toEqual(VHOD_KOD_OSHIBKA_EXPECTED);
  });

  it("вход не из этого состояния — ошибка, а не молчаливая подмена: сохранённый код, таймер, время блокировки; другой экран/состояние; номер не условный или кривой", () => {
    expect(bad({ enteredCode: "123456" })).toThrow(/enteredCode/);
    expect(bad({ secondsToResend: 42 })).toThrow(/secondsToResend/);
    expect(bad({ blockedUntil: "14:35" })).toThrow(/blockedUntil/);
    expect(bad({ secondsToResend: 42, blockedUntil: "14:35" })).toThrow(/secondsToResend, blockedUntil/);
    expect(bad({ state: "kod-blok" })).toThrow(/kod-blok/);
    expect(bad({ screen: "m7" })).toThrow(/m7/);
    for (const phone of ["", "+7 900 123-4", "+7 912 345-67-89", "89001234567", "+7 900 123-45-67 ", "+7 900 123-45-678", null, 79001234567]) {
      expect(bad({ phone }), JSON.stringify(phone)).toThrow(/телефон/);
    }
  });

  it("на экране нет мусора и секретов: пустых строк, undefined/null/NaN, внутренних номеров, ключей, почты, ссылок; единственный телефон — условный из макета; данные помечены условными", () => {
    const v = buildVhodKodOshibka(VHOD_KOD_OSHIBKA_INPUT);
    for (const s of visible(v)) {
      expect(s.trim().length, JSON.stringify(s)).toBeGreaterThan(0);
      expect(s, s).not.toMatch(/undefined|null|NaN|\[object|\bZ\d{3,}\b|\bT-\d{6,}|\bADR-\d+/);
      expect(s, s).not.toMatch(/[\w.-]+@[\w-]+\.\w+|https?:|\b[A-Za-z0-9_-]{24,}\b|\b(?:sk|pk|rl|key)_[A-Za-z0-9]{8,}/i);
    }
    const phones = visible(v).flatMap((s) => s.match(/\+?\d[\d\s()-]{8,}\d/g) ?? []);
    expect(phones).toEqual(["+7 900 123-45-67"]);
    expect(v.note).toBe("Макет · данные условные");
  });
});
