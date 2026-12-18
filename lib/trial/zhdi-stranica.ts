// Z49 (владелец TG 6755–6757, директор 18.12): страница `/try/<id>?k=…` у агента — «Пожалуйста, подождите…» (кремовая заглушка тура, `ZHDI_CSS`)
// с первой отрисовки и до решённого экрана; белой «Загрузка…» перед ней нет. Заглушку ставит скрипт в начале страницы (только при ключе правки из 22 знаков),
// снимает клиент: когда страница остаётся (карточка хода, ошибка, вопрос о размерах) — `zhdiOff()`; при переходе в тур она держится до смены страницы.

import type { TrialLang } from "@/lib/trial/i18n";

/** Страховка: если страница так и не заговорила (JS не загрузился) — заглушка уходит сама. */
export const ZHDI_PAGE_MAX_MS = 15000;

export const zhdiPageJs = (lang: TrialLang): string =>
  `(function(){var h=document.documentElement;if(/[?&]k=[A-Za-z0-9_-]{22}(&|$)/.test(location.search)){h.classList.add("zhdi");${lang === "en" ? 'h.setAttribute("data-zl","en");' : ""}` +
  `setTimeout(function(){h.classList.remove("zhdi")},${ZHDI_PAGE_MAX_MS});}})();`;

export function zhdiOff(): void {
  if (typeof document !== "undefined") document.documentElement.classList.remove("zhdi");
}
