import { describe, expect, it } from "vitest";
import {
  mnenieMashiny,
  mnenieNaShage,
  ocenkaStilya,
  razmetkaShag,
  rashozhdenie,
  tovarRazmetki,
  OTMETKI,
  SHAGI,
  type MnenieMashiny,
} from "@/contracts/style-review";
import { STIL_POROG } from "@/contracts/magaziny";

// Задача 133 (план Астры, О9): мнение машины выдаётся на предусмотренном шаге — после ответа человека, не раньше.

const TOVAR = { shop_mid: 1, external_id: "p-1", nazvanie: "Диван", foto: null };
const PROGRESS = { otmecheno: 3, vsego: 50 };
const MASHINA: MnenieMashiny = mnenieMashiny.parse({
  ocenki: [
    { stil: "skandi", ocenka: 7.2 },
    { stil: "loft", ocenka: 3 },
    { stil: "dzhapandi", ocenka: null },
  ],
  luchshij: "skandi",
  universalnyj: false,
  istochnik: "llm+rules",
  model: "m1",
});

describe("контракт разметки стиля: мнение машины по шагам", () => {
  it("на вопросе мнения машины нет: ни выдать, ни протащить в данные шага", () => {
    expect(mnenieNaShage("vopros", null, MASHINA)).toBeNull();
    expect(mnenieNaShage("vopros", "yes", MASHINA)).toBeNull();
    const ok = { shag: "vopros", tovar: TOVAR, stil: "skandi", progress: PROGRESS };
    expect(razmetkaShag.safeParse(ok).success).toBe(true);
    // машина в данных вопроса — отказ (strict), а не тихо принятое поле
    expect(razmetkaShag.safeParse({ ...ok, mnenie_mashiny: MASHINA }).success).toBe(false);
    expect(tovarRazmetki.safeParse({ ...TOVAR, scores: { skandi: 7.2 } }).success).toBe(false);
  });

  it("на ответе мнение выдаётся, но только после отметки yes/no", () => {
    expect(mnenieNaShage("otvet", "yes", MASHINA)).toBe(MASHINA);
    expect(mnenieNaShage("otvet", "no", MASHINA)).toBe(MASHINA);
    expect(mnenieNaShage("otvet", null, MASHINA)).toBeNull(); // человек ещё не ответил
    expect(mnenieNaShage("otvet", "clear", MASHINA)).toBeNull(); // «снять отметку» — не ответ
    expect(mnenieNaShage("otvet", "yes", null)).toBeNull(); // машина не оценивала — нечего выдавать
  });

  it("на итогах мнения по товару нет", () => {
    expect(mnenieNaShage("itogi", "yes", MASHINA)).toBeNull();
  });

  it("шаг ответа без мнения машины и без отметки человека не принимается", () => {
    const otvet = { shag: "otvet", tovar: TOVAR, stil: "skandi", otmetka: "yes", mnenie_mashiny: MASHINA, rashozhdenie: "sovpalo", progress: PROGRESS };
    expect(razmetkaShag.safeParse(otvet).success).toBe(true);
    const bezMashiny: Record<string, unknown> = { ...otvet };
    delete bezMashiny.mnenie_mashiny;
    expect(razmetkaShag.safeParse(bezMashiny).success).toBe(false);
    expect(razmetkaShag.safeParse({ ...otvet, otmetka: "clear" }).success).toBe(false);
  });

  it("шаги и отметки — ровно те, что знает ручка /api/lab/review (style: yes/no/clear)", () => {
    expect([...OTMETKI]).toEqual(["yes", "no", "clear"]);
    expect([...SHAGI]).toEqual(["vopros", "otvet", "itogi"]);
  });
});

describe("контракт разметки стиля: расхождение с машиной", () => {
  it("порог по умолчанию — общий с экраном магазинов", () => {
    expect(MASHINA.porog).toBe(STIL_POROG);
  });
  it("совпало / машина за / машина против", () => {
    expect(rashozhdenie("yes", MASHINA, "skandi")).toBe("sovpalo"); // 7,2 ≥ 6,6, человек «да»
    expect(rashozhdenie("no", MASHINA, "loft")).toBe("sovpalo"); // 3 < 6,6, человек «нет»
    expect(rashozhdenie("no", MASHINA, "skandi")).toBe("mashina_za"); // машина считает, что подходит, человек — нет
    expect(rashozhdenie("yes", MASHINA, "loft")).toBe("mashina_protiv");
  });
  it("нет балла — это «нет оценки», а не «не подходит»", () => {
    expect(ocenkaStilya(MASHINA, "dzhapandi")).toBeNull();
    expect(rashozhdenie("no", MASHINA, "dzhapandi")).toBe("net_ocenki");
    expect(rashozhdenie("yes", MASHINA, "neoklassika")).toBe("net_ocenki"); // стиля вообще нет в оценках
  });
  it("балл ровно на пороге — «за» (порог включительно)", () => {
    const m = { ...MASHINA, ocenki: [{ stil: "loft" as const, ocenka: MASHINA.porog }] };
    expect(rashozhdenie("yes", m, "loft")).toBe("sovpalo");
  });
});
