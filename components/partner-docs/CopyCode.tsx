"use client";

// Блок кода в «Документации API» (Z119): текст как есть, прокрутка вбок на телефоне, кнопка «Копировать» — копирует весь блок.

import { useState } from "react";
import { Check, Copy01 } from "@untitledui/icons";

export function CopyCode({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 2000);
    } catch {
      setDone(false);
    }
  };
  return (
    <div className="overflow-hidden rounded-lg border border-secondary bg-secondary">
      <div className="flex min-h-9 items-center justify-between border-b border-secondary pl-3">
        <span className="text-xs font-medium text-tertiary">{label || "Пример"}</span>
        <button
          type="button"
          onClick={() => void copy()}
          className="flex min-h-9 cursor-pointer items-center gap-1.5 px-3 text-xs font-semibold text-tertiary hover:text-primary"
        >
          {done ? <Check aria-hidden className="size-4 text-fg-success-primary" /> : <Copy01 aria-hidden className="size-4" />}
          <span aria-live="polite">{done ? "Скопировано" : "Копировать"}</span>
        </button>
      </div>
      <pre className="whitespace-pre-wrap px-3 py-3 font-mono text-[13px] leading-6 break-words text-primary [overflow-wrap:anywhere]">
        <code>{text}</code>
      </pre>
    </div>
  );
}
