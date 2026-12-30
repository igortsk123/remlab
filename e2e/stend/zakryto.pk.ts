import { test, expect, request as zapros } from "@playwright/test";

// Z101 Г1: стенд отдаёт Caddyfile нового прода «только /try» (из выпуска) — что на главном имени открыто, а что закрыто.
// Только проект ПК (запросы без браузера — на 375 вышло бы то же второй раз). Заменяет e2e/smoke.spec.ts на стенде: тот — для
// старого сайта (лендинг, /calc, /rooms, /lab, вебхуки на главном имени) и идёт в CI на локальном сервере. /lab на стенде открыт намеренно — см. тест ниже.

test("/api/health отдаёт ok:true", async ({ request }) => {
  const res = await request.get("/api/health");
  expect(res.ok()).toBeTruthy();
  const body = await res.json();
  expect(body.ok).toBe(true);
  expect(body.service).toBe("remlab");
});

test("главная ведёт на /try", async ({ request }) => {
  const res = await request.get("/", { maxRedirects: 0 });
  expect(res.status()).toBe(302);
  expect(new URL(res.headers()["location"] ?? "", "https://stend.invalid").pathname).toBe("/try");
});

for (const put of ["/calc", "/rooms"]) {
  test(`${put}: страницы старого сайта на новом проде нет — 404`, async ({ request }) => {
    expect((await request.get(put, { maxRedirects: 0 })).status()).toBe(404);
  });
}

// /lab на СТЕНДЕ — не как на проде: дорога `/lab`, `/lab/*` и `/api/lab/*` до приложения открыта намеренно (LAB_STEND в render_caddyfile.py, директор 12:55 30.12;
// Приёмка мешей и проверки конвейера, LAB_OPEN_FOR_ADMIN). Кого пускать, решает приложение, а не Caddy. На проде `/lab` — 404: это держит test_caddy_rem_lab.py
// (таблица caddy/rem-lab-matrix.json), не этот набор. Здесь проверяем, что стенд свою дорогу не потерял: не 404.
test("/lab: на стенде дорога до приложения открыта (на проде 404 — test_caddy_rem_lab) — не 404", async ({ request }) => {
  expect((await request.get("/lab", { maxRedirects: 0 })).status()).not.toBe(404);
});

test("вебхуки и внутренняя ручка на главном имени не подключены — 404", async ({ request }) => {
  const json = { "content-type": "application/json" };
  for (const put of ["/api/pay/yookassa/webhook", "/api/leads/tg-admin", "/api/internal/share-request"]) {
    expect((await request.post(put, { headers: json, data: {} })).status(), put).toBe(404);
  }
});

// Z177-n88: стенд может работать без ключа (TEST_GATE=off в stend.env; Caddy тогда отвечает заголовком `X-Test-Gate: off`). Режим читаем из ответа, не из окружения:
// заголовка нет — ворота закрыты, и 403 без ссылки обязателен (как было); есть `off` — без ссылки обязан быть НЕ 403 (иначе стенд не в том режиме, что объявлен).
test("без личной ссылки — «Нет доступа» (ворота on) или открыто (TEST_GATE=off), /api/health открыт", async ({ baseURL }) => {
  const chuzhoj = await zapros.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const zdorove = await chuzhoj.get("/api/health");
    const bezKlyucha = zdorove.headers()["x-test-gate"] === "off";
    const try_ = await chuzhoj.get("/try", { maxRedirects: 0 });
    if (bezKlyucha) expect(try_.status()).not.toBe(403);
    else expect(try_.status()).toBe(403);
    expect((await chuzhoj.get("/api/health")).status()).toBe(200);
  } finally {
    await chuzhoj.dispose();
  }
});
