// Отдельный сервер приложения для e2e пробы (agent-trial-01, T-C): ручки `/api/trial/*` работают только с Postgres,
// а общий e2e-сервер (порт 3000) — без базы (остальные проверки на это рассчитаны). Здесь — тестовая база CI
// (TEST_DATABASE_URL, та же, что у юнит-тестов) и тестовый токен воркера; без базы сервер не поднимается, тесты пропускаются.

export const TRIAL_PORT = Number(process.env.TRIAL_E2E_PORT) || 3001; // своя порт-пара — когда 3001 занят другой сессией
export const TRIAL_BASE = `http://127.0.0.1:${TRIAL_PORT}`;
export const TRIAL_DB = process.env.TEST_DATABASE_URL;
export const TRIAL_TOKEN = "e2e-trial-worker-token-0123456789abcdef";

export const trialServerEnv = (db: string): Record<string, string> => ({
  DATABASE_URL: db,
  TRIAL_WORKER_TOKEN: TRIAL_TOKEN,
  TRIAL_DIR: ".data/trial-e2e",
  DEMO_DIR: "tests/fixtures/trial-demo", // витрина-заглушка: страница тура закрепляется и открывается (T-20261110-07)
  TRIAL_DAILY_CAP: "1000",
  REMLAB_FAKE_AI: "1",
});

// Путь Этажей (T-try-etazhi-1): второй сервер на той же базе — читатель etazhi и ключ владельца; прежние проверки идут на первом (читатель legacy).
// Z44 К7 («Поправить рамкой»): третий сервер на той же базе — выключатель `TRIAL_DORABOTKA=1` и НАСТОЯЩАЯ страница тура вместо заглушки
// (DEMO_DIR собирает `e2e/trial-dorabotka.spec.ts`: фикстура витрины + `tools/scout/flat215-demo/index.html`); остальные проверки идут как прежде.
export const TRIAL_DORABOTKA_PORT = Number(process.env.TRIAL_DORABOTKA_E2E_PORT) || 3003;
export const TRIAL_DORABOTKA_BASE = `http://127.0.0.1:${TRIAL_DORABOTKA_PORT}`;
export const TRIAL_DORABOTKA_DEMO = ".data/trial-demo-z44";

export const TRIAL_ETAZHI_PORT = Number(process.env.TRIAL_ETAZHI_E2E_PORT) || 3002;
export const TRIAL_ETAZHI_BASE = `http://127.0.0.1:${TRIAL_ETAZHI_PORT}`;
export const TRIAL_ETAZHI_OWN_KEY = "E2eOwnerKey0123456789abcdefABCDEFghij";
export const trialEtazhiEnv = (db: string): Record<string, string> => ({
  ...trialServerEnv(db), TRIAL_DIR: ".data/trial-e2e-etazhi", TRIAL_READER: "etazhi", TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY,
  TRIAL_KOMNATY_SHOW: "1",   // проверки с таблицей комнат (trial-komnaty / imya-fajla) ждут её на экране; по умолчанию таблицы нет (`komnaty-auto.ts`)
});
export const trialDorabotkaEnv = (db: string): Record<string, string> => ({
  ...trialEtazhiEnv(db), TRIAL_DIR: ".data/trial-e2e-dorabotka", DEMO_DIR: TRIAL_DORABOTKA_DEMO, TRIAL_DORABOTKA: "1",
});
