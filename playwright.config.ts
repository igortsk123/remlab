import { defineConfig, devices } from "@playwright/test";
import { TRIAL_BASE, TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_PORT, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_PORT, TRIAL_PORT, trialDorabotkaEnv, trialEtazhiEnv, trialServerEnv } from "./e2e/trial-env";

const PORT = Number(process.env.E2E_PORT) || 3000; // свой порт — когда 3000 занят другой сессией (локальный прогон `prepush --e2e`)
const baseURL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  // в CI — по одному: 3D-тесты рисуют программным рендером (без видеокарты), параллельные вкладки душили процессор, и
  // проверки падали по таймауту то на одном, то на другом коммите (16.10); локально — параллельно, как было
  fullyParallel: !process.env.CI,
  workers: process.env.CI ? 1 : undefined,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  // в CI ещё и отчёт GitHub: текст упавшей проверки попадает в аннотации запуска — их видно без токена (логи шагов закрыты)
  reporter: process.env.CI ? [["line"], ["github"]] : "list",
  use: {
    baseURL,
    trace: "on-first-retry",
    // баннер cookie уже закрыт (b2b-04): он внизу экрана и перекрывал бы кнопки; e2e/legal.spec.ts проверяет его с чистого листа
    storageState: "e2e/cookies-seen.json",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `REMLAB_FAKE_AI=1 pnpm start -p ${PORT}`,
      url: baseURL,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    // проба для агентов (e2e/trial.spec.ts): свой сервер на тестовой базе — только когда она есть (CI: TEST_DATABASE_URL)
    ...(TRIAL_DB
      ? [{ command: `pnpm start -p ${TRIAL_PORT}`, url: `${TRIAL_BASE}/try`, env: trialServerEnv(TRIAL_DB), reuseExistingServer: false, timeout: 120_000 },
        // путь Этажей (e2e/trial-etazhi.spec.ts): читатель etazhi + ключ владельца, та же база
        { command: `pnpm start -p ${TRIAL_ETAZHI_PORT}`, url: `${TRIAL_ETAZHI_BASE}/try`, env: trialEtazhiEnv(TRIAL_DB), reuseExistingServer: false, timeout: 120_000 },
        // «Поправить рамкой» (Z44 К7, e2e/trial-dorabotka.spec.ts): выключатель ВКЛ и настоящая страница тура
        { command: `pnpm start -p ${TRIAL_DORABOTKA_PORT}`, url: `${TRIAL_DORABOTKA_BASE}/try`, env: trialDorabotkaEnv(TRIAL_DB), reuseExistingServer: false, timeout: 120_000 }]
      : []),
  ],
});
