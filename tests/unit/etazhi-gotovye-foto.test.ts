import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ГОТОВЫЕ КАДРЫ СТРАНИЦЫ СОТНИ (T-20261214): кадр из `foto/<лист>.json` (`prebuilt`) — фото комнаты, только пока расстановка как в данных.
// Функции читаются из самой страницы, как REALSHOT в `real-shot.test.ts`.
const src = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const fn = (name: string) => {
  const at = src.indexOf(`function ${name}(`);
  return src.slice(at, src.indexOf("\n}", at) + 2);
};
const srvShotsOf = new Function(`${fn("srvShotsOf")};return srvShotsOf;`)() as (d: unknown[]) => Record<string, unknown>[];
const fits = (now: string, pub: string, shot: Record<string, unknown>) =>
  (new Function("shotCamOk", "camsOfVariant", "variantStateOf", "pubStateOf", "productsSig", "variantProducts", `${fn("shotFits")};return shotFits;`)(
    () => true, () => null, () => now, () => pub, JSON.stringify, () => [],
  ) as (s: unknown, v: unknown) => boolean)(shot, {});

describe("готовые кадры страницы сотни", () => {
  const rec = { ts: 1, quality: "render", prebuilt: true, shots: [{ url: "foto/e/v-C1.jpg", camera: "C1" }] };

  it("пометка `prebuilt` доходит до кадра страницы; у обычной записи реестра её нет", () => {
    expect(srvShotsOf([rec])[0]!.prebuilt).toBe(true);
    expect(srvShotsOf([{ ...rec, prebuilt: undefined }])[0]!.prebuilt).toBe(false);
  });

  it("комнату не меняли — кадр годится; поменяли — нет", () => {
    const s = srvShotsOf([rec])[0]!;
    expect(fits("s-pub", "s-pub", s)).toBe(true);
    expect(fits("s-new", "s-pub", s)).toBe(false);
  });

  it("обычный кадр без номера состояния и списка товаров по-прежнему не годится", () => {
    expect(fits("s-pub", "s-pub", { products: [] })).toBe(false);
  });
});
