// Выключатель «Поправить рамкой» на /try (Z44): `TRIAL_DORABOTKA=1` в окружении сайта (и воркера) — по умолчанию ВЫКЛ. Отдельный лёгкий модуль без базы и очереди,
// чтобы его читали и страница тура (`tour-page.ts`: кнопка и табы), и ручка (К4), и воркер (К5). `env` подменяется в тестах.
export const dorabotkaTryOn = (env: Record<string, string | undefined> = process.env): boolean => env.TRIAL_DORABOTKA === "1";
