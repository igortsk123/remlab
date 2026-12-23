import { readFileSync } from "node:fs";
import { defineConfig, devices } from "@playwright/test";

// Z101 Г1: проверки стенда браузером — по адресу стенда, не локальный сервер. Запускает `infra/test-env/g1_proverki.py` (g1_brauzer)
// после трёх проверок А7 и до подписи «тест зелёный». Кука личной ссылки — STEND_KUKA (из stend.env), в журнал не попадает.
// Запуск — из корня выпуска (cwd). Самоподписанный УЦ стенда браузеру не известен — ignoreHTTPSErrors только здесь (адрес стенда в LAN, не прод).
const base = process.env.STEND_BASE_URL;
if (!base) throw new Error("нет STEND_BASE_URL — адрес стенда");
const host = new URL(base).hostname;
const seen = JSON.parse(readFileSync("e2e/cookies-seen.json", "utf8")) as { origins: { localStorage: { name: string; value: string }[] }[] };
const storageState = {
  cookies: [{ name: "rt_k", value: process.env.STEND_KUKA ?? "", domain: host, path: "/", expires: -1, httpOnly: true, secure: true, sameSite: "Lax" as const }],
  // баннер cookie закрыт, как в e2e/cookies-seen.json — только для адреса стенда
  origins: [{ origin: new URL(base).origin, localStorage: seen.origins[0]?.localStorage ?? [] }],
};

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  reporter: [["line"]],
  use: { baseURL: base, ignoreHTTPSErrors: true, trace: "off", storageState },
  projects: [
    // ПК: страницы + закрытый контур нового прода (`*.pk.ts`: запросы без браузера — на 375 дали бы то же второй раз).
    // e2e/smoke.spec.ts — для старого сайта, идёт в CI на локальном сервере; стенд отдаёт Caddyfile нового прода «только /try».
    { name: "pk", testMatch: ["**/e2e/stend/*.stend.ts", "**/e2e/stend/*.pk.ts"], use: { ...devices["Desktop Chrome"] } },
    { name: "375", testMatch: ["**/e2e/stend/*.stend.ts"], use: { ...devices["Desktop Chrome"], viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true } },
  ],
});
