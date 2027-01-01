// Настройки таблицы кабинета в браузере (фильтры, сортировка, размер страницы): по таблице — один ключ `lk-table:<id>` в localStorage, в значении — номер версии схемы.
// Из обзора sup2 (строка 10): подход взят, код написан заново; библиотек таблиц (TanStack) не подключаем — чистые функции без React и без сервера.
//
// Правила:
//  • версия схемы другая, JSON повреждён или в нём не то — старое молча сбрасывается (ключ удаляется), берутся умолчания; ошибок наружу нет;
//  • localStorage может быть недоступен (приватный режим, запрет куки, переполнение) — чтение даёт умолчания, запись возвращает false, исключений нет;
//  • пишем и удаляем только СВОИ ключи `lk-table:…` — чужие ключи страницы не трогаем;
//  • хранятся только id: фильтры (id фильтра → id значений), сортировка (id колонки и направление), размер страницы; телефонов, имён и почты нет —
//    всё, что не похоже на id или содержит ≥ 7 цифр подряд, отбрасывается; экран может задать список допустимых значений (`schema`);
//  • запись не чаще раза в 300 мс (`createSettingsSaver`: первая сразу, остальные — последним значением по истечении паузы).

export const SETTINGS_VERSION = 1;
export const KEY_PREFIX = "lk-table:";
export const WRITE_GAP_MS = 300;
export const PAGE_SIZES: readonly number[] = [10, 20, 50, 100];
export const DEFAULT_PAGE_SIZE = 20;

export type SortDir = "asc" | "desc";
export type TableSettings = {
  /** id фильтра → id выбранных значений. */
  filters: Record<string, string[]>;
  /** Сортировка: id колонки и направление; `null` — по умолчанию. */
  sort: { id: string; dir: SortDir } | null;
  pageSize: number;
};

/** Экран может ограничить, что сохранять: допустимые фильтры и их значения (`null` — любые «id»), допустимые колонки сортировки. */
export type SettingsSchema = { filters?: Record<string, readonly string[] | null>; sorts?: readonly string[] };

export type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;

const TABLE_ID_RX = /^[a-z0-9][a-z0-9_-]{0,47}$/;
const NAME_RX = /^[A-Za-z][A-Za-z0-9_-]{0,31}$/;          // id фильтра и колонки
const VALUE_RX = /^[A-Za-z0-9_-]{1,40}$/;                  // id значения фильтра
const FILTERS_MAX = 10;
const VALUES_MAX = 20;
const STORED_MAX = 2048;

export function defaultSettings(): TableSettings {
  return { filters: {}, sort: null, pageSize: DEFAULT_PAGE_SIZE };
}

/** Ключ хранилища для таблицы или `null`, если id таблицы не годится (чужой ключ по нему не получить). */
export function tableKey(id: string): string | null {
  return typeof id === "string" && TABLE_ID_RX.test(id) ? `${KEY_PREFIX}${id}` : null;
}

/** Хранилище браузера или `null`: обращение к `localStorage` само может бросить (приватный режим, запрет). */
export function browserStorage(): StorageLike | null {
  try {
    const s = (globalThis as { localStorage?: StorageLike }).localStorage;
    return s ?? null;
  } catch {
    return null;
  }
}

const looksPersonal = (v: string): boolean => /\d{7,}/.test(v);      // телефон без знаков; имён и почты VALUE_RX не пропускает (пробелы, «@», кириллица)

/** Оставляет только известные поля и только id: всё остальное отбрасывается, неверное заменяется умолчанием. Никогда не бросает. */
export function sanitize(raw: unknown, schema: SettingsSchema = {}): TableSettings {
  const out = defaultSettings();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  const r = raw as Record<string, unknown>;

  if (typeof r.pageSize === "number" && PAGE_SIZES.includes(r.pageSize)) out.pageSize = r.pageSize;

  const s = r.sort;
  if (s && typeof s === "object" && !Array.isArray(s)) {
    const { id, dir } = s as Record<string, unknown>;
    if (typeof id === "string" && NAME_RX.test(id) && (dir === "asc" || dir === "desc") && (!schema.sorts || schema.sorts.includes(id))) out.sort = { id, dir };
  }

  const f = r.filters;
  if (f && typeof f === "object" && !Array.isArray(f)) {
    for (const [name, vals] of Object.entries(f as Record<string, unknown>)) {
      if (Object.keys(out.filters).length >= FILTERS_MAX) break;
      if (!NAME_RX.test(name) || !Array.isArray(vals)) continue;
      if (schema.filters && !Object.prototype.hasOwnProperty.call(schema.filters, name)) continue;   // экран такого фильтра не знает (и «constructor» из прототипа — не фильтр)
      const allowed = schema.filters ? schema.filters[name] : undefined;
      const keep: string[] = [];
      for (const v of vals) {
        if (typeof v !== "string" || !VALUE_RX.test(v) || looksPersonal(v) || keep.includes(v)) continue;
        if (allowed && !allowed.includes(v)) continue;
        if (keep.length < VALUES_MAX) keep.push(v);
      }
      if (keep.length) out.filters[name] = keep;
    }
  }
  return out;
}

/** Сохранённые настройки таблицы. Нет записи, нет доступа, JSON повреждён или версия другая — умолчания (а негодную запись удаляем). Не бросает. */
export function readSettings(id: string, opts: { storage?: StorageLike | null; schema?: SettingsSchema } = {}): TableSettings {
  const key = tableKey(id);
  const st = opts.storage === undefined ? browserStorage() : opts.storage;
  if (!key || !st) return defaultSettings();
  let raw: string | null;
  try { raw = st.getItem(key); } catch { return defaultSettings(); }
  if (raw === null) return defaultSettings();
  try {
    const parsed: unknown = JSON.parse(raw);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed) && (parsed as { v?: unknown }).v === SETTINGS_VERSION) {
      const body = (parsed as { s?: unknown }).s;
      if (body && typeof body === "object" && !Array.isArray(body)) return sanitize(body, opts.schema);
    }
  } catch { /* повреждённый JSON — сбрасываем ниже */ }
  try { st.removeItem(key); } catch { /* не вышло удалить — не беда */ }
  return defaultSettings();
}

/** Записать настройки сразу (без паузы). `false` — не записано (плохой id таблицы, нет хранилища, переполнение, слишком длинно). Не бросает. */
export function writeSettings(id: string, s: TableSettings, opts: { storage?: StorageLike | null; schema?: SettingsSchema } = {}): boolean {
  const key = tableKey(id);
  const st = opts.storage === undefined ? browserStorage() : opts.storage;
  if (!key || !st) return false;
  const value = JSON.stringify({ v: SETTINGS_VERSION, s: sanitize(s, opts.schema) });
  if (value.length > STORED_MAX) return false;
  try { st.setItem(key, value); return true; } catch { return false; }
}

/** Забыть настройки одной таблицы (только её ключ). */
export function clearSettings(id: string, opts: { storage?: StorageLike | null } = {}): boolean {
  const key = tableKey(id);
  const st = opts.storage === undefined ? browserStorage() : opts.storage;
  if (!key || !st) return false;
  try { st.removeItem(key); return true; } catch { return false; }
}

/** Забыть настройки всех таблиц кабинета (только ключи `lk-table:…`, чужие остаются). Возвращает, сколько ключей удалено. */
export function clearAllSettings(opts: { storage?: StorageLike | null } = {}): number {
  const st = opts.storage === undefined ? browserStorage() : opts.storage;
  if (!st) return 0;
  try {
    const mine: string[] = [];
    for (let i = 0; i < st.length; i++) { const k = st.key(i); if (k !== null && k.startsWith(KEY_PREFIX)) mine.push(k); }
    for (const k of mine) st.removeItem(k);
    return mine.length;
  } catch { return 0; }
}

/** Запись не чаще раза в 300 мс: первая — сразу, следующие внутри паузы складываются, по её окончании пишется последнее значение. */
export function createSettingsSaver(id: string, opts: { storage?: StorageLike | null; schema?: SettingsSchema } = {}) {
  let last = Number.NEGATIVE_INFINITY;
  let pending: TableSettings | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const commit = (): void => {
    timer = null;
    if (!pending) return;
    const s = pending;
    pending = null;
    last = Date.now();
    writeSettings(id, s, opts);
  };
  return {
    save(s: TableSettings): void {
      pending = s;
      if (timer !== null) return;
      const wait = last + WRITE_GAP_MS - Date.now();
      if (wait <= 0) commit();
      else timer = setTimeout(commit, wait);
    },
    /** Записать отложенное сейчас (уход со страницы). */
    flush(): void {
      if (timer !== null) clearTimeout(timer);
      commit();
    },
    /** Отменить отложенную запись. */
    cancel(): void {
      if (timer !== null) clearTimeout(timer);
      timer = null;
      pending = null;
    },
  };
}
