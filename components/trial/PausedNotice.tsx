"use client";

// Что видит покупатель, когда сайту-партнёру сейчас не принимают новые планировки (кадр 4в, T-20261223-lk-dizajn, шаг 7, указания d1): спокойное «сейчас недоступно»,
// без слов про лимит, пакет и оплату, без красного и без «Повторить». Слова — из `buyerLaterView` (contracts/partner-api.ts; те же слова обещаны партнёру на экране «Лимит»).
// Кнопка «Вернуться на сайт» — назад по истории браузера, и только если покупатель пришёл по ссылке с другой страницы: есть и запись «назад», и адрес, откуда пришли
// (referrer). Одной длины истории мало: в настоящем Chrome 158 адрес, набранный во вкладке «Новая вкладка», даёт history.length = 2 — кнопка вела бы на пустую
// «Новую вкладку» (проверено руками в Chrome, 24.12). Если сайт-источник скрыл referrer — кнопки нет, только текст.

import { useEffect, useState } from "react";
import l from "@/components/trial/landing.module.css";
import type { BuyerLaterView } from "@/contracts/partner-api";

export function PausedNotice({ view }: { view: BuyerLaterView }) {
  const [canGoBack, setCanGoBack] = useState(false);
  useEffect(() => setCanGoBack(window.history.length > 1 && document.referrer !== ""), []);
  return (
    <section className={l.paused} aria-labelledby="paused-title">
      <span className={l.pausedIcon} aria-hidden>
        <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3 2" />
        </svg>
      </span>
      <div className={l.pausedBody}>
        <h1 id="paused-title">{view.title}</h1>
        <p>{view.text}</p>
      </div>
      {canGoBack && (
        <button type="button" className={`${l.btn} ${l.btnPrimary}`} onClick={() => window.history.back()}>{view.back}</button>
      )}
    </section>
  );
}
