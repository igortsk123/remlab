"use client";

// Ставит `<html lang>` по языку страниц пробы (Z444; логика — `lib/trial/html-lang.ts`): на старте и при смене языка (переключатель «Русский · English» — переход
// по `?lang=`, оболочка получает новый `lang`), а при уходе со страницы пробы возвращает прежнее значение — остальные страницы сайта остаются `ru`. Разметки не выводит.

import { useEffect } from "react";
import { setHtmlLang } from "@/lib/trial/html-lang";
import type { TrialLang } from "@/lib/trial/i18n";

export function HtmlLang({ lang }: { lang: TrialLang }) {
  useEffect(() => setHtmlLang(document.documentElement, lang), [lang]);
  return null;
}
