// Откуда «Все загрузки» берут IP и браузер загрузки/подтверждения — ЗАГЛУШКА по контракту.
// Настоящий источник — таблица `trial_access_log` (IP, браузер, время загрузки и подтверждения, 365 дней) из плана
// `T-20261223-admin-klyuchi` (рабочий 1). Пока её нет, экран честно показывает прочерки и подсказку «начнут записываться».
// Когда рабочий 1 положит контракт: заменить тело двух функций ниже и поставить ACCESS_READY = true — остальное (список, поиск, выгрузка,
// тесты формы) не меняется. Контракт держим узким: по списку номеров — Map, по IP — список номеров.

export type Access = {
  uploadIp: string | null;
  uploadUa: string | null;
  confirmIp: string | null;
  confirmUa: string | null;
  confirmAt: string | null;
};

/** Журнал адресов уже пишется и его можно читать. */
export const ACCESS_READY = false;

/** Адрес и браузер по номерам заданий; нет записи — нет ключа в Map. */
export async function accessFor(ids: string[]): Promise<Map<string, Access>> {
  void ids;
  return new Map();
}

/** Номера заданий, у которых IP загрузки или подтверждения начинается с `ip` (поиск по IP). */
export async function jobsByIp(ip: string): Promise<string[]> {
  void ip;
  return [];
}
