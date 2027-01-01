"use client";

// Блок «Результат» карточки загрузки (план Астры №485, M3 c-kartochka): автор, состояние и доступный результат — в одном месте, с кнопками «Открыть тур» и «Скопировать адрес тура».
// Слова и цвета — из `lib/admin/card-result.ts` (настоящие данные карточки); нет данных — серым «нет данных», зелёным только готовый тур.

import { Button } from "@/components/base/buttons/button";
import { Pill, type Color } from "@/components/lk/upload-bits";
import type { CardResult, ResultTone } from "@/lib/admin/card-result";

const COLOR: Record<ResultTone, Color> = { ok: "success", gray: "gray", warn: "warning", bad: "error" };
const TEXT: Record<ResultTone, string> = { ok: "text-primary", gray: "text-tertiary", warn: "text-warning-primary", bad: "text-error-primary" };

/** `onCopy` получает адрес тура из самого блока: кнопка есть только при адресе, отдельной проверки «адреса нет» у вызывающего не нужно. */
export function UploadResult({ r, copied, onCopy, onOpen }: { r: CardResult; copied: boolean; onCopy: (tourUrl: string) => void; onOpen: () => void }) {
  const tourUrl = r.result.tourUrl;
  return (
    <section className="card flex min-w-0 flex-col gap-3" data-testid="card-result">
      <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Результат</div>
      <dl className="divide-y divide-secondary">
        <div className="flex items-baseline justify-between gap-4 py-1.5 text-sm">
          <dt className="text-tertiary">Автор</dt>
          <dd data-testid="card-result-author" data-tone={r.author.tone} className={`min-w-0 break-words text-right font-medium ${r.author.tone === "gray" ? "text-tertiary" : "text-primary"}`}>{r.author.text}</dd>
        </div>
        <div className="flex items-center justify-between gap-4 py-1.5 text-sm">
          <dt className="text-tertiary">Состояние</dt>
          <dd data-testid="card-result-state" data-tone={r.state.tone}><Pill color={COLOR[r.state.tone]}>{r.state.text}</Pill></dd>
        </div>
      </dl>
      <div className="flex flex-col gap-3 rounded-lg bg-secondary px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <p data-testid="card-result-text" data-tone={r.result.tone} className={`min-w-0 text-sm ${TEXT[r.result.tone]}`}>{r.result.text}</p>
        {tourUrl && (
          <div className="flex shrink-0 flex-wrap gap-2">
            <Button size="sm" color="secondary" onPress={() => onCopy(tourUrl)}>{copied ? "Скопировано ✓" : "Скопировать адрес тура"}</Button>
            <Button size="sm" color="primary" href={tourUrl} target="_blank" rel="noopener noreferrer" onPress={onOpen}>Открыть тур</Button>
          </div>
        )}
      </div>
    </section>
  );
}
