import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { buildView, KNOWN_INPUT, MAKET, SCREEN_ID, STATE_ID } from "./fixtures/lk/vhod/forma-podskazka";

// Z3142, план Астры №838 (тип А): данные состояния «Вход в Админ» · forma-podskazka — у поля «Телефон» открыта подсказка «?».
// Ожидания записаны РУКАМИ по макету (vozdukh/vhod, izvlecheno.json vhod/forma-podskazka), а не берутся из самой фикстуры.
(globalThis as { React?: unknown }).React = React;
const { LoginForm } = await import("@/components/lk/LoginForm");

const HINT = "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.";
const TEXTS_OPEN = [
  "R", "RemLab Админ", "Вход в «Админ»", "Пришлём код в Телеграм", "Телефон", "Получить код в Телеграме", "Войти постоянным кодом", "Вход для партнёров",
  "Нет доступа? Попросите подключить ваш телефон.", "Макет · данные условные", HINT, HINT, "Подсказка",
];

describe("vhod forma-podskazka: вид по известным входным", () => {
  it("идентификаторы: экран vhod, состояние forma-podskazka", () => {
    expect(SCREEN_ID).toBe("vhod");
    expect(STATE_ID).toBe("forma-podskazka");
  });

  it("подсказка открыта: полный вид записан руками", () => {
    expect(buildView(KNOWN_INPUT)).toEqual({
      state: "forma-podskazka",
      brand: "RemLab Админ",
      title: "Вход в «Админ»",
      lead: "Пришлём код в Телеграм",
      field: { label: "Телефон", value: "" },
      hintButton: { ariaLabel: "Подсказка", tooltip: HINT, expanded: true },
      hintPopup: { text: HINT },
      primary: { label: "Получить код в Телеграме", kind: "primary" },
      links: [{ label: "Войти постоянным кодом" }, { label: "Вход для партнёров" }],
      noAccess: "Нет доступа? Попросите подключить ваш телефон.",
      demoNote: "Макет · данные условные",
      texts: TEXTS_OPEN,
    });
  });

  it("13 надписей в порядке макета; подсказка одна и та же в блоке и во всплывающем тексте значка", () => {
    const v = buildView(KNOWN_INPUT);
    expect(v.texts).toHaveLength(13);
    expect(v.texts).toEqual(TEXTS_OPEN);
    expect(v.hintPopup!.text).toBe(v.hintButton.tooltip);
    expect(MAKET.hint).toBe(HINT);
  });

  it("результат предсказуем: одни входные — один вид, входные не меняются", () => {
    const before = JSON.stringify(KNOWN_INPUT);
    expect(buildView(KNOWN_INPUT)).toEqual(buildView({ ...KNOWN_INPUT }));
    expect(JSON.stringify(KNOWN_INPUT)).toBe(before);
  });

  it("без телефонов, кодов и ключей: ни в одной надписи нет цифр подряд и нет адресов", () => {
    for (const t of buildView(KNOWN_INPUT).texts) {
      expect(t).not.toMatch(/\d{3,}/);
      expect(t).not.toMatch(/@|https?:\/\//);
    }
    expect(buildView(KNOWN_INPUT).field.value).toBe("");
  });
});

describe("vhod forma-podskazka: отличает правильное от неправильного", () => {
  it("подсказка закрыта — это другое состояние forma: блока нет, надписей 12, значок «?» не раскрыт", () => {
    const v = buildView({ hintOpen: false });
    expect(v.state).toBe("forma");
    expect(v.hintPopup).toBeNull();
    expect(v.hintButton.expanded).toBe(false);
    expect(v.texts).toEqual(TEXTS_OPEN.filter((_, i) => i !== 10));
    expect(v.texts).toHaveLength(12);
  });

  it("открытая и закрытая подсказка отличаются ровно блоком подсказки, остальное одинаково", () => {
    const open = buildView({ hintOpen: true });
    const shut = buildView({ hintOpen: false });
    expect({ ...open, state: "", hintPopup: null, texts: [], hintButton: { ...open.hintButton, expanded: false } }).toEqual({ ...shut, state: "", texts: [] });
  });

  it("у основной кнопки подпись «Получить код в Телеграме», у ссылок — «Войти постоянным кодом» и «Вход для партнёров», не наоборот", () => {
    const v = buildView(KNOWN_INPUT);
    expect(v.primary.label).toBe("Получить код в Телеграме");
    expect(v.links.map((l) => l.label)).toEqual(["Войти постоянным кодом", "Вход для партнёров"]);
    expect(v.links.map((l) => l.label)).not.toContain(v.primary.label);
  });
});

describe("vhod forma-podskazka: форма входа в коде", () => {
  it("то, что в форме уже есть, совпадает с макетом: значок и название, заголовок, поле «Телефон», кнопка и две ссылки", () => {
    const v = buildView(KNOWN_INPUT);
    const html = renderToStaticMarkup(createElement(LoginForm, { contact: null, botLink: null, admin: true } as never));
    for (const t of [v.brand, v.title, v.field.label, v.primary.label, ...v.links.map((l) => l.label)]) expect(html, t).toContain(t);
    // вход для партнёров — другая форма: названия и заголовка «Админ» там нет
    const partner = renderToStaticMarkup(createElement(LoginForm, { contact: null, botLink: null } as never));
    expect(partner).not.toContain(v.brand);
    expect(partner).not.toContain(v.title);
  });
});
