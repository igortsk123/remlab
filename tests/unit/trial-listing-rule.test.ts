// Текст к плану на /try НЕ обязателен (владелец TG 5804; до того — обязателен, TG 2725): порог в одном месте (`lib/trial/listing-rule.ts`),
// форма и ручка зовут одну функцию; текст отказа — один на RU/EN на случай, если порог снова поднимут.

import { describe, expect, it } from "vitest";
import { LISTING_REQUIRED, TRIAL_LISTING_MIN, listingFilled } from "@/lib/trial/listing-rule";
import { uploadErrorText } from "@/lib/trial/steps";

describe("listingFilled", () => {
  it("порог — 0: пусто, пробелы, null тоже можно (площадь не обязательна)", () => {
    expect(TRIAL_LISTING_MIN).toBe(0);
    for (const v of ["", " ", "   ", "\n", "\t \n ", null, undefined]) expect(listingFilled(v), JSON.stringify(v)).toBe(true);
  });

  it("любой текст — тоже можно", () => {
    for (const v of ["45", " 45 м² ", "x", "квартира на 3 этаже", "https://voronezh.etagi.com/realty/9786631/"]) {
      expect(listingFilled(v), v).toBe(true);
    }
  });
});

describe("текст отказа (на случай, если порог поднимут)", () => {
  it("RU/EN — просьба написать хотя бы общую площадь, с примером «45 м²»", () => {
    expect(uploadErrorText(LISTING_REQUIRED, "ru")).toBe("Напишите хотя бы общую площадь квартиры, например «45 м²»");
    expect(uploadErrorText(LISTING_REQUIRED, "en")).toBe('Write at least the total flat area, e.g. "45 m²"');
  });
});
