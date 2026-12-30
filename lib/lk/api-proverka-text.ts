// Фразы экрана «Проверка подключения» (Z177-n43), которые считаются из ответа API: остаток. Слова — из словаря консоли (`api-proverka-teksty.ts`, Z177-r17),
// здесь только выбор формы; русский по умолчанию — как было.

import { tekst, type Yazyk } from "@/lib/lk/api-proverka-teksty";

/** 1 планировка, 2 планировки, 5 планировок, 21 планировка, 12 планировок; по-английски — 1 plan, 2 plans. */
export function planirovok(n: number, lang: Yazyk = "ru"): string {
  if (lang === "en") return tekst(Math.abs(n) === 1 ? "word.plan.1" : "word.plan.5", lang);
  const a = Math.abs(n) % 100, b = a % 10;
  if (a >= 11 && a <= 14) return tekst("word.plan.5", lang);
  if (b === 1) return tekst("word.plan.1", lang);
  if (b >= 2 && b <= 4) return tekst("word.plan.2", lang);
  return tekst("word.plan.5", lang);
}

/** «Остаток» из ответа GET /limit: `remaining` из `total` (всего пополнено). Если остаток больше «всего» (бывают ручные поправки владельца — они
 *  в «всего» не входят), «N из M» читалось бы как ошибка — тогда «Осталось N; всего пополнено M». */
export function limitText(b: { remaining?: unknown; total?: unknown; mode?: unknown }, lang: Yazyk = "ru"): string {
  const mode = tekst(b.mode === "live" ? "limit.mode.live" : "limit.mode.test", lang);
  if (typeof b.remaining !== "number") return tekst("limit.none", lang, { mode });
  const n = b.remaining, m = typeof b.total === "number" ? b.total : null;
  const one = n % 10 === 1 && n % 100 !== 11;                                            // «Осталась 21 планировка»
  const vals = { n, m: m ?? "", word: planirovok(n, lang), mode };
  if (m !== null && n <= m) return tekst(one ? "limit.of.one" : "limit.of", lang, vals);
  if (m !== null) return tekst(one ? "limit.over.one" : "limit.over", lang, vals);
  return tekst(one ? "limit.bare.one" : "limit.bare", lang, vals);
}
