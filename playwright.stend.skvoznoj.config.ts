import { defineConfig, devices } from "@playwright/test";

// Z177, зона И: сквозная приёмка стенда по плану Astra (`~/remlab-logs/T-20261228-astra-skvoznoj/otvet.md` §§ 3–4).
// Отдельный конфиг, чтобы не менять `playwright.stend.config.ts` (его гоняет Г1 `infra/test-env/g1_proverki.py`).
// Запуск (из корня выпуска): `STEND_BASE_URL=https://… STEND_KUKA=… pnpm exec playwright test -c playwright.stend.skvoznoj.config.ts`.
// Файлы входа (кука, пара админа) — каталог `STEND_VHOD` (600; значения нигде не печатаются), кадры и состояния — `STEND_OUT`.
// Платные шаги (настоящее распознавание) — только при `STEND_PLATNOE=1` и не больше `STEND_BUDZHET` (по умолчанию 3) за весь прогон.
const base = process.env.STEND_BASE_URL;
if (!base) throw new Error("нет STEND_BASE_URL — адрес стенда");
const host = new URL(base).hostname;

export default defineConfig({
  testDir: "./e2e/stend/skvoznoj",
  testMatch: ["**/*.stend.ts"],
  timeout: 120_000,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  fullyParallel: false,
  reporter: [["line"]],
  use: {
    baseURL: base,
    ignoreHTTPSErrors: true,
    trace: "off",
    storageState: {
      cookies: [{ name: "rt_k", value: process.env.STEND_KUKA ?? "", domain: host, path: "/", expires: -1, httpOnly: false, secure: true, sameSite: "Lax" as const }],
      origins: [],
    },
  },
  projects: [
    // ПК 1440×900 — главный прогон; телефон 375×667 — только кадры экранов партнёра (создание данных идёт на ПК).
    { name: "pk", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "375", use: { ...devices["Desktop Chrome"], viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true } },
  ],
});
