// Ключ в консоли «Проверка API» (Z177-q15, шаг У1): чистые правила — разбор вставки, проверка вида, маска, автоочистка.
// Ключ живёт только в состоянии страницы: ни cookie, ни localStorage/sessionStorage, ни адрес, ни аналитика, ни журнал (ТЗ § 4.1). Без зависимостей.

import { KEY_RE } from "@/lib/partner-api/key-format";

/** Через сколько без действий стираем ключ (ТЗ § 4.1). */
export const KEY_IDLE_MS = 15 * 60 * 1000;

/** Пока ручки `call` нет (шаг С1), «Свой ключ» выключен: поле нарисовано и проверено, но запросы идут служебным ключом. Включить вместе с С1. */
export const OWN_KEY_READY = false;


/** Что вставили → ключ: без пробелов, переносов, кавычек и слова «Bearer ». */
export function cleanPaste(raw: string): string {
  return raw.replace(/^\s*Bearer\s+/i, "").replace(/[\s"'`«»]/g, "");
}

/** `empty` — пусто, `ok` — похоже на ключ (rl_test_… / rl_live_…), `bad` — вставлено что-то другое. */
export function keyState(k: string): "empty" | "ok" | "bad" {
  if (k === "") return "empty";
  return KEY_RE.test(k) ? "ok" : "bad";
}

/** Маска для подписи «Проверяем вашим ключом …»: первые 12 знаков и многоточие; остальное нигде не показываем. Не похоже на ключ — пусто. */
export function keyHint(k: string): string {
  return keyState(k) === "ok" ? `${k.slice(0, 12)}…` : "";
}

export const idleExpired = (lastAt: number, now: number): boolean => now - lastAt >= KEY_IDLE_MS;
