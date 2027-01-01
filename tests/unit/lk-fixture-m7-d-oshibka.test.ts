import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { LANGS, PRIMERY_KEY_MARK } from "@/lib/partner-api/primery-koda";
import { buildView, copiedTexts, createdKey, KNOWN_INPUT, MAKET, SCREEN_ID, STATE_ID, type CreateAnswer, type FixtureInput } from "./fixtures/lk/m7/d-oshibka";

// Z3133, план Астры №637 (тип А): данные состояния M7 «d-oshibka» — ключ не создался. Состояние получается из известных входных, результат предсказуем.
// Ожидания ниже записаны РУКАМИ по макету (vozdukh/m7, izvlecheno.json m7/d-oshibka), а не берутся из самой фикстуры.
(globalThis as { React?: unknown }).React = React;
const { PrimeryKoda } = await import("@/components/partner-docs/PrimeryKoda");

const http = (status: number, body: { key?: unknown; error?: string } = {}): CreateAnswer => ({ kind: "http", status, body });
const withAnswer = (answer: CreateAnswer, o: Partial<FixtureInput> = {}): FixtureInput => ({ ...KNOWN_INPUT, ...o, answer });

describe("M7 d-oshibka: вид по известным входным", () => {
  it("идентификаторы: экран m7, состояние d-oshibka", () => {
    expect(SCREEN_ID).toBe("m7");
    expect(STATE_ID).toBe("d-oshibka");
  });

  it("администратор без ключей, сервер ответил 500: плашка «Ключа нет», кнопка «Создать ключ», красная строка, без «Ключи →», в коде метка", () => {
    expect(buildView(KNOWN_INPUT)).toEqual({
      state: "d-oshibka",
      bar: "none",
      barTitle: "Ключа нет",
      createButton: { label: "Создать ключ", kind: "primary" },
      keysLink: null,
      error: { text: "Не получилось создать ключ. Попробуйте ещё раз.", role: "alert" },
      codeKey: null,
      menuCurrent: "Инструкция для программиста",
    });
  });

  it("тексты макета записаны дословно", () => {
    expect(MAKET).toEqual({
      barTitle: "Ключа нет",
      createLabel: "Создать ключ",
      keysLinkLabel: "Ключи →",
      errorText: "Не получилось создать ключ. Попробуйте ещё раз.",
      menuCurrent: "Инструкция для программиста",
    });
  });

  it("любой неудачный ответ — то же состояние: коды 400, 403, 429, 500, 503, ответ без ключа, ключ с пробелом или кавычкой, слишком короткий ключ, обрыв связи", () => {
    const bad: CreateAnswer[] = [
      http(400), http(403), http(429), http(500), http(503),
      http(200, {}), http(200, { key: "" }), http(200, { key: "rl test key 1234" }), http(200, { key: 'rl"test"key1234' }), http(200, { key: "short" }), http(200, { key: 12345678 }),
      http(500, { key: "rl_test_7f3aQ2xZk9LmN4pR8sTu" }), // ключ есть, но ответ с ошибкой — не подставлять
      http(409, { error: "too_many" }),
      { kind: "network" },
    ];
    for (const a of bad) {
      const v = buildView(withAnswer(a));
      expect(v.state, JSON.stringify(a)).toBe("d-oshibka");
      expect(v.error, JSON.stringify(a)).toEqual({ text: MAKET.errorText, role: "alert" });
      expect(v.bar).toBe("none");
      expect(v.codeKey).toBeNull();
    }
  });
});

describe("M7 d-oshibka: отличает правильное от неправильного", () => {
  it("ключ создан (ответ 200 с годным ключом) — это уже не ошибка: плашка «подставлен», кнопки нет, красной строки нет", () => {
    const v = buildView(withAnswer(http(200, { key: "rl_test_7f3aQ2xZk9LmN4pR8sTu" })));
    expect(v.state).toBe("other");
    expect(v.bar).toBe("filled");
    expect(v.error).toBeNull();
    expect(v.createButton).toBeNull();
    expect(v.codeKey).toBe("rl_test_7f3aQ2xZk9LmN4pR8sTu");
  });

  it("не администратор: кнопки «Создать ключ» и ошибки нет, вместо них «Ключи →»", () => {
    const v = buildView(withAnswer(http(500), { canCreate: false }));
    expect(v.createButton).toBeNull();
    expect(v.error).toBeNull();
    expect(v.keysLink).toEqual({ label: "Ключи →", href: "/lk/klyuchi" });
    expect(v.state).toBe("d-oshibka"); // плашка та же «Ключа нет», но ошибки создания не бывает — кнопки нет
  });

  it("у компании уже есть ключ (serverNone false): плашка «ВАШ_КЛЮЧ → ваш ключ», это не d-oshibka и красной строки нет", () => {
    const v = buildView(withAnswer(http(500), { serverNone: false }));
    expect(v.state).toBe("other");
    expect(v.bar).toBe("have");
    expect(v.barTitle).toBeNull();
    expect(v.error).toBeNull();
    expect(v.keysLink).toEqual({ label: "Ключи →", href: "/lk/klyuchi" });
  });

  it("createdKey: 2xx и годный ключ — отдаёт ключ, остальное — null", () => {
    expect(createdKey(http(201, { key: "abcdefgh12" }))).toBe("abcdefgh12");
    expect(createdKey(http(199, { key: "abcdefgh12" }))).toBeNull();
    expect(createdKey(http(300, { key: "abcdefgh12" }))).toBeNull();
    expect(createdKey({ kind: "network" })).toBeNull();
  });

  it("результат предсказуем: одни входные дают один и тот же вид, вход не меняется", () => {
    const before = JSON.stringify(KNOWN_INPUT);
    expect(buildView(KNOWN_INPUT)).toEqual(buildView({ ...KNOWN_INPUT }));
    expect(JSON.stringify(KNOWN_INPUT)).toBe(before);
  });
});

describe("M7 d-oshibka: код и страница", () => {
  it("«Копировать» в этом состоянии отдаёт пять файлов с меткой «ВАШ_КЛЮЧ», настоящего ключа нет нигде", () => {
    const texts = copiedTexts(buildView(KNOWN_INPUT));
    expect(Object.keys(texts)).toEqual(["curl", "python", "js", "php", "csharp"]);
    expect(LANGS).toHaveLength(5);
    for (const [lang, t] of Object.entries(texts)) {
      expect(t, lang).toContain(PRIMERY_KEY_MARK);
      expect(t, lang).not.toMatch(/rl_[a-z]+_[A-Za-z0-9]{8,}/);
    }
  });

  it("со вставленным ключом метка из текста исчезает — то есть проверка «метка осталась» различает состояния", () => {
    const filled = copiedTexts(buildView(withAnswer(http(200, { key: "rl_test_7f3aQ2xZk9LmN4pR8sTu" }))));
    for (const [lang, t] of Object.entries(filled)) {
      expect(t, lang).not.toContain(PRIMERY_KEY_MARK);
      expect(t, lang).toContain("rl_test_7f3aQ2xZk9LmN4pR8sTu");
    }
  });

  it("страница до нажатия (то, что у d-oshibka общее с d-bez-klyucha): «Ключа нет» и «Создать ключ» есть, «Ключи →» и красной строки нет, в коде метка", () => {
    const view = buildView(KNOWN_INPUT);
    const html = renderToStaticMarkup(createElement(PrimeryKoda, { serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" } as never));
    expect(html).toContain(view.barTitle!);
    expect(html).toContain(view.createButton!.label);
    expect(html).not.toContain(MAKET.keysLinkLabel);
    expect(html).not.toContain('role="alert"');
    expect(html).toContain(PRIMERY_KEY_MARK);
    // у не-администратора страница показывает «Ключи →» — как и считает фикстура
    const noAdmin = renderToStaticMarkup(createElement(PrimeryKoda, { serverNone: true, canCreate: false, keysHref: "/lk/klyuchi" } as never));
    expect(noAdmin).toContain(MAKET.keysLinkLabel);
    expect(noAdmin).not.toContain(MAKET.createLabel);
  });
});
