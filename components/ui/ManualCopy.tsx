"use client";

// Общий запасной путь для ВСЕХ кнопок «Копировать» (Z177-n81, TG 692): буфер обмена и временное поле не сработали (страница без https с настоящим сертификатом,
// запрет браузера) — ссылка показывается в поле, УЖЕ выделенном целиком, с подписью «Нажмите Ctrl+C (на телефоне — удерживайте)». Молча не теряется ничего.
// `useCopyText` — состояние кнопки: «Скопировано ✓» две секунды и запасное поле; логика копирования — `lib/ui/copy-text.ts`.

import { useCallback, useEffect, useRef, useState } from "react";
import { copyText, MANUAL_HINT } from "@/lib/ui/copy-text";

export type ManualState = { key: string; text: string };

/** Подпись кнопки после успеха держится столько, мс. */
export const COPIED_MS = 2000;

export function useCopyText() {
  const [copied, setCopied] = useState<string | null>(null);   // ключ кнопки, на которой сейчас «Скопировано ✓»
  const [manual, setManual] = useState<ManualState | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const copy = useCallback(async (text: string, key: string = text): Promise<boolean> => {
    if (timer.current) clearTimeout(timer.current);
    setManual(null);
    const r = await copyText(text);
    if (r.ok) {
      setCopied(key);
      timer.current = setTimeout(() => setCopied((c) => (c === key ? null : c)), COPIED_MS);
      return true;
    }
    setCopied(null);
    setManual({ key, text });                                  // ошибку не глотаем: ссылка — в выделенное поле
    return false;
  }, []);
  const closeManual = useCallback(() => setManual(null), []);
  return { copy, copied, manual, closeManual };
}

/** Поле только для чтения: при показе и при фокусе всё выделено; подпись — как велел владелец. `onClose` — крестик (необязателен). */
export function ManualCopyField({ text, label = "Ссылка", onClose }: { text: string; label?: string; onClose?: () => void }) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.select();
  }, [text]);
  return (
    <div className="flex w-full flex-col gap-1.5 rounded-lg border border-secondary bg-secondary p-3" data-testid="kopiya-vruchnuyu-pole">
      <input
        ref={ref}
        readOnly
        value={text}
        aria-label={label}
        onFocus={(e) => e.currentTarget.select()}
        className="w-full rounded-md border border-primary bg-primary px-3 py-2 font-mono text-sm text-primary outline-none focus:ring-2 focus:ring-brand"
      />
      <p className="flex items-start justify-between gap-3 text-xs text-tertiary">
        <span>{MANUAL_HINT}</span>
        {onClose && (
          <button type="button" onClick={onClose} className="shrink-0 cursor-pointer font-semibold text-secondary hover:text-primary">Закрыть</button>
        )}
      </p>
    </div>
  );
}
