"use client";

// Z3492: вкладка кабинета со старой сборкой после выкладки. НЕ подключён в layout — отдельный шаг после приёмки (`lib/lk/stale-reload.ts` — правила и тексты).
// Оборачиваем `fetch`: формы ловят ошибки сами и показывают общую фразу, а 404 «нет такого действия» к ним уже не относится. Один раз показываем
// «Вышла новая версия кабинета, страница обновится» (отдельно от «Нет связи») и обновляем вкладку; повтор не раньше чем через 60 секунд.

import { useEffect, useState } from "react";
import { STALE_TEXT, claimReload, isStaleAction } from "@/lib/lk/stale-reload";

const SHOW_MS = 1500;

export function StaleReload({ lang = "ru" }: { lang?: "ru" | "en" }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const original = window.fetch;
    let timer: ReturnType<typeof setTimeout> | undefined;
    window.fetch = async function patched(this: unknown, ...args: Parameters<typeof fetch>) {
      const res = await original.apply(window, args);
      if (isStaleAction(res) && claimReload(window.sessionStorage, Date.now())) {
        setShown(true);
        timer = setTimeout(() => window.location.reload(), SHOW_MS);
      }
      return res;
    };
    return () => {
      window.fetch = original;
      if (timer) clearTimeout(timer);
    };
  }, []);
  if (!shown) return null;
  return (
    <div role="status" aria-live="polite" className="fixed inset-x-0 top-0 z-50 bg-secondary px-4 py-3 text-center text-sm text-primary shadow-md">
      {STALE_TEXT[lang]}
    </div>
  );
}
