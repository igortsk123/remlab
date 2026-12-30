"use client";

// Карточка меша (Z177-n92к + n92к-2: СЛЕВА фото товара, СПРАВА меш; на 375 — фото сверху, меш ниже; владелец TG 1212: «1 меш в ряд, крупно, чтобы крутилось, и кнопка покрутить»): одна карточка в ряд на любой ширине,
// большое окно 3D (ПК ~70 vh, телефон — квадрат во всю ширину). Модель есть — она сама вращается сразу; GLB грузится лениво (`loading="lazy"`: когда карточка
// подходит к экрану, а не 20 моделей по 7,6 МБ разом). Кнопка «Покрутить» под окном: управление мышью/пальцем и пауза вращения, повторное нажатие — вернуть вращение.
// Моделей нет — постер крупной картинкой без пустых мест. Кнопки решения с комментарием — MeshAuditVerdict; бейдж состояния.
// Сеть — lib/mesh-audit/client.ts; правила — lib/mesh-audit/rules.ts.

import { useState } from "react";
import { Badge } from "@/components/base/badges/badges";
import { Button } from "@/components/base/buttons/button";
import { cancelDecision, sendDecision } from "@/lib/mesh-audit/client";
import { MAX_MANUAL_REDO, PENDING_STATUSES, type Verdict } from "@/lib/mesh-audit/rules";
import type { AuditItemView } from "@/lib/mesh-audit/types";
import { MeshAuditVerdict } from "./MeshAuditVerdict";

interface Props {
  item: AuditItemView;
  rank: number;
  modelUrl: string | null; // null — модели этой партии нет на сервере
}

function stateBadge(item: AuditItemView) {
  const n = `${item.manualAttempts}/${MAX_MANUAL_REDO}`;
  if (item.status === "replace_needed") return { color: "error" as const, text: "нужна замена товара/фото" };
  if (item.status === "redo_requested") return { color: "warning" as const, text: `на переделке ${n} · принято, ждёт сборки очереди` };
  if (item.status === "redo_queued") return { color: "warning" as const, text: `на переделке ${n} · в очереди` };
  if (item.status === "redo_blocked") return { color: "error" as const, text: `переделка не удалась: ${item.reworkError ?? "см. конвейер"}` };
  if (item.redoneAt) return { color: "success" as const, text: `сделан заново · переделок ${n}` };
  if (item.manualAttempts > 0) return { color: "gray" as const, text: `переделок ${n}` };
  return null;
}

// обе половины («Фото» слева, «Модель» справа) одной высоты: квадрат на телефоне, ~70 vh на ПК
const BOX = "aspect-square sm:aspect-auto sm:h-[70vh] sm:min-h-[420px]";

export function MeshAuditCard({ item: initial, rank, modelUrl }: Props) {
  const [item, setItem] = useState(initial);
  const [manual, setManual] = useState(false); // false — модель сама вращается; true — крутит рукой (мышь/палец), вращение на паузе
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sentComment, setSentComment] = useState<string | null>(null);

  const pending = PENDING_STATUSES.has(item.status);
  const canRedo = !pending && item.status !== "replace_needed" && item.manualAttempts < MAX_MANUAL_REDO;
  const canReplace = !pending && item.status !== "replace_needed" && item.manualAttempts >= MAX_MANUAL_REDO;
  // случайный клик отменяется, пока переделка не ушла в снимок очереди
  const canCancel = item.status === "redo_requested" || item.status === "replace_needed";
  const badge = stateBadge(item);
  const date = item.generatedAt ? new Date(item.generatedAt).toLocaleDateString("ru-RU") : "—";

  async function act(run: () => ReturnType<typeof sendDecision>): Promise<boolean> {
    setBusy(true);
    setError(null);
    const r = await run();
    if (r.kind === "ok") setItem(r.item);
    else if (r.kind === "login") setError("сессия истекла — обновите страницу");
    else setError(r.message);
    setBusy(false);
    return r.kind === "ok";
  }
  async function decide(verdict: Verdict, comment: string) {
    const ok = await act(() => sendDecision(item, verdict, comment));
    if (ok) setSentComment(comment.trim() || null);
    return ok;
  }
  async function undo() {
    if (await act(() => cancelDecision(item))) setSentComment(null);
  }

  return (
    <section className="flex w-full flex-col gap-3 rounded-xl border border-secondary p-3 sm:p-4" data-sku={item.sku}>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2" data-testid="mesh-audit-halves">
        <div className="flex min-w-0 flex-col gap-2" data-half="photo">
          <span className="text-sm font-semibold text-secondary">Фото</span>
          <div className={`relative flex flex-1 items-center justify-center overflow-hidden rounded-lg bg-secondary ${BOX}`}>
            {item.imageUrl ? (
              <a href={item.imageUrl} target="_blank" rel="noreferrer" className="flex h-full w-full items-center justify-center" title="Открыть фото товара в полный размер">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={item.imageUrl} alt="фото товара" className="h-full w-full object-contain" loading="lazy" />
              </a>
            ) : (
              <span className="px-4 text-center text-sm text-tertiary">фото товара не загружено</span>
            )}
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-2" data-half="model">
          <span className="text-sm font-semibold text-secondary">Модель</span>
          {modelUrl ? (
            <div className={`relative overflow-hidden rounded-lg bg-secondary ${BOX}`} data-3d="window">
              <model-viewer
                src={modelUrl}
                poster={item.posterUrl ?? undefined}
                alt={item.name ?? item.sku}
                loading="lazy"
                reveal="auto"
                shadow-intensity="1"
                interaction-prompt="none"
                {...(manual ? { "camera-controls": "" } : { "auto-rotate": "", "rotation-per-second": "30deg" })}
                style={{ width: "100%", height: "100%" }}
              />
            </div>
          ) : (
            <div className={`relative flex items-center justify-center overflow-hidden rounded-lg bg-secondary ${BOX}`} data-3d="poster">
              {item.posterUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={item.posterUrl} alt={item.name ?? item.sku} className="h-full w-full object-contain" loading="lazy" />
              ) : (
                <span className="text-sm text-tertiary">постера ещё нет</span>
              )}
              <span className="absolute bottom-2 left-2 rounded-md bg-primary px-2 py-1 text-xs text-secondary shadow-xs ring-1 ring-primary ring-inset">3D — в другой партии</span>
            </div>
          )}
          {modelUrl && (
            <div className="flex flex-wrap items-center gap-3">
              <Button className="min-h-12 w-full px-6 text-base font-semibold sm:w-auto" size="xl" color={manual ? "secondary" : "primary"} aria-pressed={manual} onPress={() => setManual((m) => !m)}>
                {manual ? "Вернуть вращение" : "Покрутить"}
              </Button>
              <span className="text-sm text-tertiary">{manual ? "Крутите мышью или пальцем; вращение на паузе" : "Нажмите, чтобы крутить самому"}</span>
            </div>
          )}
        </div>
      </div>
      <div className="flex flex-col gap-0.5 text-xs text-tertiary">
        <span className="text-sm font-medium text-primary">
          #{rank} · {item.name || item.sku}
        </span>
        <span>
          {item.role ?? "?"} · {item.sku} · {date} · попытка {item.attempt ?? "?"} (seed {item.seed ?? "?"})
        </span>
        {item.variantsNote && <span className="text-secondary">{item.variantsNote}</span>}
        {item.photoStale && <span className="text-warning-primary">меш от старого фото — перегенерируется сам</span>}
      </div>
      {badge && (
        <span>
          {/* длинный текст состояния переносится, а не уходит на соседнюю карточку (узкая колонка на компьютере) */}
          <Badge type="pill-color" color={badge.color} size="sm" className="size-auto max-w-full whitespace-normal">
            {badge.text}
          </Badge>
        </span>
      )}
      <MeshAuditVerdict
        canRedo={canRedo}
        canReplace={canReplace}
        canCancel={canCancel}
        busy={busy}
        sentComment={sentComment}
        onDecide={decide}
        onUndo={() => void undo()}
      />
      {error && <p className="text-xs text-error-primary">{error}</p>}
    </section>
  );
}
