// Страница «Проверка подключения» кабинета (Z177-n43, владелец 29.12 07:55: «нормально сделай ссылку, чтобы вставил в браузер и проверял») — ТОЛЬКО тест-сайт.
// Один выключатель на всё: страница `/lk/api-proverka`, пункт меню и ручки `/api/lk/api-proverka/*` спрашивают ЭТУ функцию.
// Не задано (прод, по умолчанию) — страница и ручки 404, пункта меню нет. Модуль без зависимостей: его берёт и каркас меню.
export const LK_API_PROVERKA_ENV = "LK_API_PROVERKA";

export const lkApiProverkaOn = (env: Record<string, string | undefined> = process.env): boolean => env[LK_API_PROVERKA_ENV] === "1";
