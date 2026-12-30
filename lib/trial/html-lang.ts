// Атрибут `lang` самой страницы `/try*` (Z444, находка a4 по Z441): `app/layout.tsx` ставит `<html lang="ru">` всем страницам сайта, и английская проба
// объявлялась русской (читалки экрана, перевод браузером, поиск). Оболочка пробы выставляет `lang` корня по языку страницы и при уходе со страницы
// возвращает прежний (остальные страницы остаются `ru`). Серверный вывод и разметка не меняются — правка в браузере (`components/trial/HtmlLang.tsx`).

import type { TrialLang } from "@/lib/trial/i18n";

/** Всё, что нужно от корня документа: `document.documentElement` (в тесте — простой объект). */
export type LangRoot = { lang: string };

/** Выставить язык корня по языку пробы (`ru` / `en`); вернуть функцию, которая возвращает то, что было до этого. */
export function setHtmlLang(root: LangRoot, lang: TrialLang): () => void {
  const before = root.lang;
  root.lang = lang;
  return () => {
    root.lang = before;
  };
}
