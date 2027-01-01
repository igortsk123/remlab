// Z4242 (план Астры №644, M7 «Проверка подключения», состояние v-otvety): у выбранного файла — имя И размер, как в макете («Файл выбран · 2,4 МБ»).
// Готовая разметка настоящего экрана (`ApiProverkaView`, отрисовка, не исходник): выбранный файл подставляется вместо состояния компонента —
// шестая переменная `useState` (pick, busy, limit, upload, status, file…); эффекты при отрисовке на сервере не запускаются. Весь путь на настоящем API — e2e
// `e2e/lk/m7/v-otvety.spec.ts`.
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as { React?: unknown }).React = React;

let FILE: { name: string; size: number } | null = null;
let calls = 0;
vi.mock("react", async (orig) => {
  const R = await orig<typeof import("react")>();
  const useState = ((init: unknown) => {
    const i = calls++;
    if (i === 5) return [FILE, () => {}];   // порядок в ApiProverkaView: pick, busy, limit, upload, status, file
    return R.useState(init as never);
  }) as unknown as typeof R.useState;
  return { ...R, default: { ...R, useState }, useState };
});
beforeEach(() => { calls = 0; });

const render = async (file: { name: string; size: number } | null, lang: "ru" | "en" = "ru"): Promise<string> => {
  FILE = file;
  calls = 0;
  const { ApiProverkaView } = await import("@/components/lk/ApiProverkaView");
  return renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://x.test", company: { id: "p1", name: "Ромашка", mode: "test" }, lang }));
};
const MB = 1024 * 1024;

describe("M7 v-otvety: выбранный файл — имя и размер", () => {
  it("2,4 МБ — как в макете; имя файла на месте", async () => {
    expect(await render({ name: "plan.png", size: 2.4 * MB })).toContain("Файл: plan.png · 2,4 МБ");
  });
  it("маленький файл — в КБ, не «0,0 МБ»", async () => {
    const h = await render({ name: "малый.jpg", size: 850 * 1024 });
    expect(h).toContain("Файл: малый.jpg · 850 КБ");
    expect(h).not.toContain("0,8 МБ");
  });
  it("по-английски — «File: … · 2.4 MB», без русских букв в строке файла", async () => {
    const h = await render({ name: "plan.png", size: 2.4 * MB }, "en");
    expect(h).toContain("File: plan.png · 2.4 MB");
  });
  it("файл не выбран — список допустимых форматов, строки «Файл:» нет", async () => {
    const h = await render(null);
    expect(h).toContain("JPEG, PNG, WebP, PDF или HEIC (фото с iPhone)");
    expect(h).not.toContain("Файл:");
  });
});
