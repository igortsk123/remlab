// Подписи /try по шагу, который идёт на самом деле (владелец 23.12, TG 4837/4838): упало чтение листа — «не получилось построить планировку», не «при сборке 3D»;
// пока читается лист — «строится планировка» (2D); 3D — только на странице тура и при сбое именно сборки 3D.
import { describe, expect, it } from "vitest";
import { trialErrorCode, trialStage } from "@/contracts/trial";
import { confirmStepText, errorText, ETAZHI_TITLES, failPart } from "@/lib/trial/steps";
import { textOf } from "@/lib/trial/i18n";

const LANGS = ["ru", "en"] as const;

describe("сбой по шагу: общие коды говорят про то, что было на самом деле", () => {
  it("упало на чтении листа/планировке — про 3D ни слова, RU и EN", () => {
    for (const stage of ["queued", "raster", "labels"] as const) {
      for (const code of ["pipeline_error", "lease_lost"] as const) {
        expect(failPart(code, stage)).toBe("plan");
        for (const lang of LANGS) {
          const x = errorText(code, lang, stage);
          expect(x).not.toMatch(/3D/);
          expect(x).toMatch(lang === "ru" ? /лист/ : /sheet/);
          expect(x).not.toContain(textOf(lang).msg.planFailedTitle);             // не повторяет заголовок карточки
        }
      }
    }
    expect(errorText("pipeline_error", "ru", "labels")).toMatch(/^Не удалось дочитать этот лист/);
    expect(errorText("pipeline_error", "en", "raster")).toMatch(/^We couldn't finish reading this sheet/);
  });

  it("планировка построена, сверка не дошла — честно про сверку, без «3D»", () => {
    for (const stage of ["walls", "repair", "verify", "redraw"] as const) {
      expect(failPart("pipeline_error", stage)).toBe("check");
      for (const lang of LANGS) expect(errorText("pipeline_error", lang, stage)).not.toMatch(/3D/);
    }
    expect(errorText("lease_lost", "ru", "walls")).toMatch(/Планировку построили/);
  });

  it("упало на сборке 3D (шаг export) — прежний текст «при сборке 3D» (−контроль: он настоящий там, где 3D идёт)", () => {
    expect(failPart("pipeline_error", "export")).toBe("tour");
    expect(errorText("pipeline_error", "ru", "export")).toMatch(/при сборке 3D/);
    expect(errorText("pipeline_error", "en", "export")).toMatch(/building the 3D/);
  });

  it("без шага и для кодов со своим текстом — как раньше (не план, срок, лимит, PDF)", () => {
    expect(failPart("pipeline_error", null)).toBeNull();
    expect(failPart(null, "labels")).toBeNull();
    for (const code of trialErrorCode.options) {
      if (code === "pipeline_error" || code === "lease_lost") continue;
      for (const stage of trialStage.options) for (const lang of LANGS) expect(errorText(code, lang, stage)).toBe(errorText(code, lang));
    }
    expect(errorText("pipeline_error", "ru")).toMatch(/при сборке 3D/);                 // вызов без шага — прежнее поведение
  });

  it("каждый код на каждом шаге: RU по-русски, текст не пустой и без тире (как у остальных)", () => {
    for (const code of trialErrorCode.options) for (const stage of trialStage.options) {
      expect(errorText(code, "ru", stage)).toMatch(/[а-я]/);
      for (const lang of LANGS) expect(errorText(code, lang, stage)).not.toMatch(/—/);
    }
  });

  it("заголовок «Не получилось построить планировку» есть в обоих языках и отличается от «собрать тур»", () => {
    for (const lang of LANGS) {
      const m = textOf(lang).msg;
      expect(m.planFailedTitle).not.toBe(m.failedTitle);
      expect(m.planFailedTitle).not.toMatch(/3D|tour|тур/);
    }
    expect(textOf("ru").msg.planFailedTitle).toBe("Не получилось построить планировку");
  });
});

describe("подписи шагов: пока строится планировка — не 3D", () => {
  it("список шагов задания: «строится» и «сверяется» — про планировку", () => {
    expect(ETAZHI_TITLES.build.ru).toBe("Строится планировка");
    expect(ETAZHI_TITLES.check.ru).toBe("Планировка сверяется с фото");
    expect(ETAZHI_TITLES.build.en).toBe("Building the floor plan");
    expect(ETAZHI_TITLES.check.en).toBe("Checking the plan against the photo");
    for (const k of ["received", "read", "build", "check"] as const) for (const lang of LANGS) expect(ETAZHI_TITLES[k][lang]).not.toMatch(/3D/);
  });

  it("страница тура после «Подтвердить»: там 3D собирается на самом деле — прежние слова «3D-план строится»", () => {
    expect(confirmStepText("ru").build).toBe("3D-план строится");
    expect(confirmStepText("en").build).toBe("Building the 3D plan");
  });
});
