import { test, expect } from "@playwright/test";
import { noMetrikaPath } from "../../lib/metrika";

// Z101 Г1: смок-страницы стенда (ПК и 375×667) и «нет запросов на чужие хосты». Конфиг — playwright.stend.config.ts.
// Чужой хост — любой, кроме адреса стенда (data: и blob: — не сеть). Закрытый контур стенда (А4) ломает внешние запросы
// и сам, но здесь важен ИХ ФАКТ: страница, которая тянет чужое, на проде будет тянуть его у покупателя.
// Страницы нового прода «только /try» (Caddyfile выпуска): /calc и прочее старого сайта там 404 — их проверяет zakryto.pk.ts.
export const STRANICY = ["/", "/try", "/demo/", "/privacy"];
// Яндекс Метрика — по продукту на страницах вне `noMetrikaPath` (lib/metrika.ts; app/layout.tsx грузит tag.js с mc.yandex.ru): из набора это
// /privacy (Г1 красный 24.12 на edb377b53 — оба проекта). Допуск — ТОЛЬКО хостам счётчика и только там; на /try (`/` → /try) Метрики нет
// по продукту, любой чужой хост там — красный, как прежде.
const METRIKA_HOST = /^mc\.yandex\.(ru|com)$/;
export const dopustimyj = (put: string, host: string) => !noMetrikaPath(put) && METRIKA_HOST.test(host);

for (const put of STRANICY) {
  test(`${put}: открывается, без ошибок, без чужих хостов, без прокрутки вбок`, async ({ page, baseURL }) => {
    const svoj = new URL(baseURL!).host;
    const chuzhie = new Set<string>();
    const oshibki: string[] = [];
    page.on("request", (r) => {
      const u = new URL(r.url());
      if ((u.protocol === "http:" || u.protocol === "https:" || u.protocol === "ws:" || u.protocol === "wss:") && u.host !== svoj) chuzhie.add(u.host);
    });
    page.on("pageerror", (e) => oshibki.push(e.message.slice(0, 120)));
    const res = await page.goto(put, { waitUntil: "load" });
    expect(res?.status(), `код ответа ${put}`).toBeLessThan(400);
    await page.waitForTimeout(1500);
    await expect(page.locator("body")).toBeVisible();
    expect(oshibki, "ошибки страницы").toEqual([]);
    const kuda = new URL(page.url()).pathname;           // после перехода (`/` → /try): допуск — по странице, где оказались
    expect([...chuzhie].filter((h) => !dopustimyj(kuda, h)), "запросы на чужие хосты").toEqual([]);
    const vbok = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(vbok, "страница шире экрана").toBeLessThanOrEqual(1);
  });
}
