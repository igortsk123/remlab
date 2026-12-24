"use client";

// Что видит покупатель, когда у сайта-партнёра кончился запас генераций (кадр 4в, T-20261223-lk-dizajn, шаг 7): спокойное «сейчас не получится»,
// без слов про пакет, лимит и партнёра. Кнопка «Вернуться на сайт» — назад по истории браузера, и только если покупатель пришёл по ссылке с другой страницы:
// есть и запись «назад», и адрес, откуда пришли (referrer). Одной длины истории мало: в настоящем Chrome 158 адрес, набранный во вкладке «Новая вкладка»,
// даёт history.length = 2 — кнопка вела бы на пустую «Новую вкладку» (проверено руками в Chrome, 24.12). Если сайт-источник скрыл referrer — кнопки нет, только текст.

import { useEffect, useState } from "react";
import l from "@/components/trial/landing.module.css";
import { textOf, type TrialLang } from "@/lib/trial/i18n";

export function PausedNotice({ lang }: { lang: TrialLang }) {
  const t = textOf(lang).paused;
  const [canGoBack, setCanGoBack] = useState(false);
  useEffect(() => setCanGoBack(window.history.length > 1 && document.referrer !== ""), []);
  return (
    <section className={l.paused} aria-labelledby="paused-title">
      <span className={l.pausedIcon} aria-hidden>
        <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3 2" />
        </svg>
      </span>
      <h1 id="paused-title">{t.title}</h1>
      <p>{t.text}</p>
      {canGoBack && (
        <button type="button" className={`${l.btn} ${l.btnSecondary}`} onClick={() => window.history.back()}>{t.back}</button>
      )}
    </section>
  );
}
