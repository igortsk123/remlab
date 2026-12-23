import { test, expect, request as zapros } from "@playwright/test";

// Z101 Г1: стенд отдаёт Caddyfile нового прода «только /try» (из выпуска) — что на главном имени открыто, а что закрыто.
// Только проект ПК (запросы без браузера — на 375 вышло бы то же второй раз). Заменяет e2e/smoke.spec.ts на стенде: тот — для
// старого сайта (лендинг, /calc, /rooms, /lab, вебхуки на главном имени) и идёт в CI на локальном сервере.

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

for (const put of ["/calc", "/rooms", "/lab"]) {
  test(`${put}: страницы старого сайта на новом проде нет — 404`, async ({ request }) => {
    expect((await request.get(put, { maxRedirects: 0 })).status()).toBe(404);
  });
}

test("вебхуки и внутренняя ручка на главном имени не подключены — 404", async ({ request }) => {
  const json = { "content-type": "application/json" };
  for (const put of ["/api/pay/yookassa/webhook", "/api/leads/tg-admin", "/api/internal/share-request"]) {
    expect((await request.post(put, { headers: json, data: {} })).status(), put).toBe(404);
  }
});

test("без личной ссылки — «Нет доступа», открыт только /api/health", async ({ baseURL }) => {
  const chuzhoj = await zapros.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    expect((await chuzhoj.get("/try", { maxRedirects: 0 })).status()).toBe(403);
    expect((await chuzhoj.get("/api/health")).status()).toBe(200);
  } finally {
    await chuzhoj.dispose();
  }
});
