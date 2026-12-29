import { describe, expect, it } from "vitest";

import { uploadErrorText } from "@/lib/trial/steps";

// Z177-n41 (находка a6): битый PDF в /try за входом в кабинет. Приём отвечает 415 `file_damaged` (`lib/partner-api/prinyat.ts`, срез свойств
// не прошёл), а форма не знала кода и писала общую фразу про связь («The upload didn't go through. Please check your connection…»).
// Теперь — понятная фраза про файл, как у битого фото с iPhone (`heic_unreadable`), на обоих языках.

describe("Z177-n41: file_damaged в форме /try — фраза про файл, не про связь", () => {
  it("русский", () => {
    const t = uploadErrorText("file_damaged", "ru");
    expect(t).toBe("Файл повреждён или устроен непривычно. Пересохраните его в PDF или JPG и загрузите снова.");
    expect(t).not.toBe(uploadErrorText(undefined, "ru"));
    expect(t).not.toMatch(/связь/);
  });

  it("английский", () => {
    const t = uploadErrorText("file_damaged", "en");
    expect(t).toBe("This file is damaged or built in an unusual way. Please re-save it as PDF or JPG and upload it again.");
    expect(t).not.toBe(uploadErrorText(undefined, "en"));
    expect(t).not.toMatch(/connection/);
  });

  it("Retry-After на неё не влияет; соседние фразы (HEIC, общая про связь) — как были", () => {
    expect(uploadErrorText("file_damaged", "ru", 120)).toBe(uploadErrorText("file_damaged", "ru"));
    expect(uploadErrorText("heic_unreadable", "en")).toMatch(/^We couldn't open this iPhone photo\./);
    expect(uploadErrorText("upload_aborted", "en")).toBe("The upload didn't go through. Please check your connection and try again.");
  });
});
