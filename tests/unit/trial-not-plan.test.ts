// Экран отказа «не план» на /try (T-try-ne-plan; текст и кнопки — владелец TG 2253): код отказа в закрытом списке, документ экрана с `refusal`, слова RU/EN.
import { describe, expect, it } from "vitest";
import { trialErrorCode, trialFailCode, trialKomnatyDoc } from "@/contracts/trial";
import { TEXT } from "@/lib/trial/i18n";
import { errorText } from "@/lib/trial/steps";

const cell = { v: null, yellow: false, why: null, src: null };
const doc = (extra: object = {}) => ({
  v: 1, title: ["Что нашли на плане"], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null, rows: [],
  total: { name: "Общая площадь", cell, living: null }, asks: [], ...extra,
});

describe("экран отказа «не план»", () => {
  it("код not_plan — в закрытом списке сайта и в кодах воркера", () => {
    expect(trialErrorCode.options).toContain("not_plan");
    expect(trialFailCode.options).toContain("not_plan");
    expect(trialErrorCode.options).toContain("no_plan");   // прежний код старого пути остаётся
  });

  it("документ экрана принимает refusal и по-прежнему принимает таблицу без него", () => {
    expect(trialKomnatyDoc.safeParse(doc({ refusal: { put: "kod+chitatel" } })).success).toBe(true);
    expect(trialKomnatyDoc.safeParse(doc()).success).toBe(true);
    expect(trialKomnatyDoc.safeParse(doc({ refusal: null })).success).toBe(true);
    expect(trialKomnatyDoc.safeParse(doc({ refusal: { put: "x".repeat(41) } })).success).toBe(false);
    expect(trialKomnatyDoc.parse(doc({ refusal: { put: "kod+chitatel" } })).refusal).toEqual({ put: "kod+chitatel" });
  });

  it("слова — текст владельца, кнопки «Загрузить другой» / «Всё равно попробовать», EN — перевод с теми же ключами", () => {
    const ru = TEXT.ru.notPlan;
    expect(ru.title).toBe("Не похоже на план квартиры");
    expect(ru.text).toBe("Мы не нашли на картинке стен и подписей комнат. Загрузите план из объявления или фото бумажного плана сверху.");
    expect(ru.other).toBe("Загрузить другой");
    expect(ru.anyway).toBe("Всё равно попробовать");
    expect(Object.keys(TEXT.en.notPlan).sort()).toEqual(Object.keys(ru).sort());
    for (const v of Object.values(TEXT.en.notPlan)) expect(v).not.toMatch(/[а-яё]/i);   // EN — без русских букв
  });

  it("пустой итог агента (код not_plan на странице ошибки) — текст «не план», не «ошибка сервера»", () => {
    expect(errorText("not_plan", "ru")).toContain("Не похоже на план квартиры");
    expect(errorText("not_plan", "en")).toContain("doesn't look like a floor plan");
    for (const lang of ["ru", "en"] as const) {
      expect(errorText("not_plan", lang)).not.toBe(errorText("pipeline_error", lang));
      expect(errorText("not_plan", lang)).not.toBe(errorText("internal", lang));
    }
  });
});
