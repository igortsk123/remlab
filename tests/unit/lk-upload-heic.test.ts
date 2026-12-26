import { readFileSync } from "node:fs";
import React from "react";
import { describe, expect, it } from "vitest";

// Z134: кабинет партнёра принимает фото с iPhone (HEIC/HEIF) — API и приём переводят их в JPEG; надпись и окно выбора файла
// не должны говорить обратное. Кабинет только по-русски (языка в нём нет), EN — N/A.
(globalThis as { React?: unknown }).React = React;
const { ACCEPT, FORMATS_TEXT, MAX_MB, uploadError } = await import("@/components/lk/PlanUploadDialogs");

describe("кабинет: загрузка планировки — HEIC/HEIF", () => {
  it("ответ «тип не подходит» называет фото с iPhone (HEIC), а старый список без него не остался", () => {
    expect(uploadError("unsupported_type")).toBe("Подойдёт JPEG, PNG, WebP, PDF или фото с iPhone (HEIC).");
    expect(uploadError("unsupported_type")).toContain("HEIC");
  });

  it("окно выбора файла не серит .heic/.heif и image/heic/image/heif — иначе снимок с iPhone не выбрать", () => {
    const parts = ACCEPT.split(",");
    for (const p of [".heic", ".heif", "image/heic", "image/heif", ".jpg", ".jpeg", ".png", ".webp", ".pdf", "application/pdf"]) expect(parts).toContain(p);
  });

  it("подсказка в самом окне — та же фраза: «JPEG, PNG, WebP, PDF или фото с iPhone (HEIC) до 15 МБ»", () => {
    // окно рисуется поверх страницы (портал) и на сервере пустое (проверено: renderToStaticMarkup → ""), поэтому сверяем исходник
    const src = readFileSync("components/lk/PlanUploadDialogs.tsx", "utf8");
    expect(src).toContain("{FORMATS_TEXT} до {MAX_MB} МБ");
    expect(src).not.toMatch(/JPEG, PNG, WebP или PDF/);
    expect(`${FORMATS_TEXT} до ${MAX_MB} МБ`).toBe("JPEG, PNG, WebP, PDF или фото с iPhone (HEIC) до 15 МБ");
  });

  it("другие ответы про файл не тронуты: HEIC не читается — своя фраза", () => {
    expect(uploadError("heic_unreadable")).toBe("Файл HEIC не читается: сохраните его как JPEG или PNG.");
  });
});
