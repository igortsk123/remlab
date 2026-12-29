"use client";

// Общая «Копировать» (Z177-n55з, владелец TG 692): запись в буфер с запасными путями (`lib/clipboard.ts`) и, если буфер недоступен,
// встроенное окно «Скопируйте вручную» с выделенным текстом и подсказкой про Ctrl+C. Хук `useCopy` + панель `ManualCopyPanel` — для
// кнопок со своим видом; `CopyButton` — готовая кнопка из общих кнопок.

import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Copy01 } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { copyText } from "@/lib/clipboard";

export const MANUAL_HINT = "Браузер не дал записать в буфер обмена. Текст ниже выделен: нажмите Ctrl+C (на Mac ⌘+C), на телефоне долгое нажатие на текст и «Скопировать».";

/** Окно «Скопируйте вручную»: поле только для чтения, текст выделяется при показе и при касании. */
export function ManualCopyPanel({ text, onClose, label = "Скопируйте вручную" }: { text: string; onClose?: () => void; label?: string }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const t = setTimeout(() => { ref.current?.focus(); ref.current?.select(); }, 30);
    return () => clearTimeout(t);
  }, [text]);
  return (
    <div role="group" aria-label={label} data-testid="kopiya-vruchnuyu" className="flex flex-col gap-2 rounded-lg border border-secondary bg-secondary p-3">
      <div className="text-sm font-semibold text-primary">{label}</div>
      <p className="text-sm text-tertiary">{MANUAL_HINT}</p>
      <textarea
        ref={ref}
        readOnly
        value={text}
        aria-label={label}
        rows={Math.min(8, Math.max(2, text.split("\n").length))}
        onFocus={(e) => e.currentTarget.select()}
        className="w-full resize-y rounded-md border border-secondary bg-primary p-2 font-mono text-xs text-primary"
      />
      {onClose && (
        <div className="flex justify-end">
          <Button type="button" color="secondary" size="sm" onPress={onClose}>Закрыть</Button>
        </div>
      )}
    </div>
  );
}

/** `copy()` пишет текст; `done` — «Скопировано» две секунды; `manual` — текст для окна, если ни один способ не вышел. */
export function useCopy(getText: () => string) {
  const [done, setDone] = useState(false);
  const [manual, setManual] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const copy = useCallback(async () => {
    const r = await copyText(getText());
    if (r.ok) {
      setManual(null);
      setDone(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setDone(false), 2000);
    } else {
      setDone(false);
      setManual(r.manual);
    }
    return r;
  }, [getText]);
  const reset = useCallback(() => { setDone(false); setManual(null); }, []);
  return { copy, done, manual, closeManual: () => setManual(null), reset };
}

export function CopyButton({
  text, label = "Копировать", doneLabel = "Скопировано", color = "secondary", size = "sm", className,
}: {
  text: string | (() => string);
  label?: string;
  doneLabel?: string;
  color?: "primary" | "secondary";
  size?: "sm" | "md";
  className?: string;
}) {
  const get = useCallback(() => (typeof text === "function" ? text() : text), [text]);
  const { copy, done, manual, closeManual } = useCopy(get);
  return (
    <div className="flex flex-col gap-2">
      <Button type="button" color={color} size={size} className={className} iconLeading={done ? Check : Copy01} onPress={() => void copy()}>
        <span aria-live="polite">{done ? doneLabel : label}</span>
      </Button>
      {manual !== null && <ManualCopyPanel text={manual} onClose={closeManual} />}
    </div>
  );
}
