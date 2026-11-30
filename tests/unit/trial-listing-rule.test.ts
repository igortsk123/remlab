// Текст к плану на /try обязателен (владелец TG 2725, T-20261130-kommentarij-obyazatelen): тупая проверка — после trim хоть один знак.
// Правило одно для формы и ручки (`lib/trial/listing-rule.ts`); текст отказа — один на RU/EN (`uploadErrorText`).

import { describe, expect, it } from "vitest";
import { LISTING_REQUIRED, TRIAL_LISTING_MIN, listingFilled } from "@/lib/trial/listing-rule";
import { uploadErrorText } from "@/lib/trial/steps";

describe("listingFilled", () => {
  it("пусто, одни пробелы/переводы строк, null — нельзя", () => {
    for (const v of ["", " ", "   ", "\n", "\t \n ", null, undefined]) expect(listingFilled(v), JSON.stringify(v)).toBe(false);
  });

  it("«45», «45 м²», любой текст — можно (площадь ли это, не разбираем)", () => {
    for (const v of ["45", " 45 м² ", "x", "квартира на 3 этаже", "https://voronezh.etagi.com/realty/9786631/"]) {
      expect(listingFilled(v), v).toBe(true);
    }
  });

  it("порог — один знак (тупая проверка, пока так)", () => {
    expect(TRIAL_LISTING_MIN).toBe(1);
  });
});

describe("текст отказа", () => {
  it("RU/EN — просьба написать хотя бы общую площадь, с примером «45 м²»", () => {
    expect(uploadErrorText(LISTING_REQUIRED, "ru")).toBe("Напишите хотя бы общую площадь квартиры, например «45 м²»");
    expect(uploadErrorText(LISTING_REQUIRED, "en")).toBe('Write at least the total flat area, e.g. "45 m²"');
  });
});
