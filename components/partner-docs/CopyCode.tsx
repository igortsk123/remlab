"use client";

// Блок кода в «Документации API» (Z119): текст как есть, прокрутка вбок на телефоне, кнопка «Копировать» — копирует весь блок.
// Запись в буфер и окно «Скопируйте вручную» (Ctrl+C), когда буфера нет (стенд на самоподписанном HTTPS) — общие, `components/base/copy-button`.

import { useCallback } from "react";
import { Check, Copy01 } from "@untitledui/icons";
import { ManualCopyPanel, useCopy } from "@/components/base/copy-button/copy-button";

export function CopyCode({ text, label }: { text: string; label?: string }) {
  const getText = useCallback(() => text, [text]);
  const { copy, done, manual, closeManual } = useCopy(getText);
  return (
    <div className="overflow-hidden rounded-lg border border-secondary bg-secondary">
      <div className="flex min-h-11 items-center justify-between md:min-h-9 border-b border-secondary pl-3">
        <span className="text-xs font-medium text-tertiary">{label || "Пример"}</span>
        <button
          type="button"
          onClick={() => void copy()}
          className="flex min-h-11 cursor-pointer items-center gap-1.5 px-3 md:min-h-9 text-xs font-semibold text-tertiary hover:text-primary"
        >
          {done ? <Check aria-hidden className="size-4 text-fg-success-primary" /> : <Copy01 aria-hidden className="size-4" />}
          <span aria-live="polite">{done ? "Скопировано" : "Копировать"}</span>
        </button>
      </div>
      {manual !== null && <div className="border-b border-secondary p-3"><ManualCopyPanel text={manual} onClose={closeManual} /></div>}
      <pre className="whitespace-pre-wrap px-3 py-3 font-mono text-[13px] leading-6 break-words text-primary [overflow-wrap:anywhere]">
        <code>{text}</code>
      </pre>
    </div>
  );
}
