"use client";

// Карточка меша (Z177-n92к-3/-4, образец владельца TG 1216: «в таком виде примерно»): сверху название «#N · имя»; слева колонка с ФОТО товара (~1/3), справа ШИРОКОЕ окно меша (~2/3)
// на всю высоту; кнопки — «Переделать» и «Покрутить» — внизу справа ПОВЕРХ окна меша (на 375: фото сверху, меш ниже, кнопки под ними). Без лишних рамок.
// Фото по клику/тапу — на весь экран (PhotoLightbox: колесо 1–4×, щипок, ×/Esc/тап вне). Модель есть — сама вращается сразу; GLB грузится лениво (`loading="lazy"`:
// когда карточка подходит к экрану, а не 20 моделей по 7,6 МБ разом). «Покрутить»: управление мышью/пальцем и пауза вращения, повторное нажатие — вернуть вращение.
// Моделей нет — постер крупно. Кнопки решения с комментарием — MeshAuditVerdict (floating); бейдж состояния.
// Сеть — lib/mesh-audit/client.ts; правила — lib/mesh-audit/rules.ts.

import { useState } from "react";
import { Badge } from "@/components/base/badges/badges";
import { Button } from "@/components/base/buttons/button";
import { cancelDecision, sendDecision } from "@/lib/mesh-audit/client";
import { MAX_MANUAL_REDO, PENDING_STATUSES, type Verdict } from "@/lib/mesh-audit/rules";
import type { AuditItemView } from "@/lib/mesh-audit/types";
import { MeshAuditVerdict } from "./MeshAuditVerdict";
import { PhotoLightbox } from "./PhotoLightbox";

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

// обе колонки одной высоты: квадрат на телефоне, ~70 vh на ПК
const BOX = "aspect-square sm:aspect-auto sm:h-[70vh] sm:min-h-[420px]";

export function MeshAuditCard({ item: initial, rank, modelUrl }: Props) {
  const [item, setItem] = useState(initial);
  const [manual, setManual] = useState(false); // false — модель сама вращается; true — крутит рукой (мышь/палец), вращение на паузе
  const [zoom, setZoom] = useState(false);
  const [fotoBroken, setFotoBroken] = useState(false); // фото не скачалось на стенд (404/504): вместо битой картинки с чужим адресом — «не загружено»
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

  const title = item.name || item.sku;
  const decision = (
    <MeshAuditVerdict floating canRedo={canRedo} canReplace={canReplace} canCancel={canCancel} busy={busy} sentComment={sentComment} onDecide={decide} onUndo={() => void undo()} />
  );
  return (
    <section className="flex w-full flex-col gap-3" data-sku={item.sku}>
      <h2 className="text-base font-semibold text-primary sm:text-lg">
        #{rank} · {title}
      </h2>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]" data-testid="mesh-audit-halves">
        <div className="min-w-0" data-half="photo">
          <div className={`relative flex items-center justify-center overflow-hidden rounded-lg bg-secondary ${BOX}`}>
            {item.imageUrl && !fotoBroken ? (
              <button type="button" onClick={() => setZoom(true)} className="h-full w-full cursor-zoom-in" aria-label="Увеличить фото товара" title="Нажмите — фото на весь экран">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={item.imageUrl}
                  alt="фото товара"
                  className="h-full w-full object-contain"
                  loading="lazy"
                  data-testid="foto-img"
                  onError={() => setFotoBroken(true)}
                  ref={(el) => {
                    if (el && el.complete && el.naturalWidth === 0) setFotoBroken(true); // ошибка могла случиться до гидрации
                  }}
                />
              </button>
            ) : (
              <span className="px-4 text-center text-sm text-tertiary">фото товара не загружено</span>
            )}
          </div>
        </div>
        <div className="relative flex min-w-0 flex-col gap-2 sm:block sm:gap-0" data-half="model">
          <div className={`relative overflow-hidden rounded-lg bg-secondary ${BOX}`} data-3d={modelUrl ? "window" : "poster"}>
            {modelUrl ? (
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
            ) : (
              <div className="flex h-full w-full items-center justify-center">
                {item.posterUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={item.posterUrl} alt={title} className="h-full w-full object-contain" loading="lazy" />
                ) : (
                  <span className="text-sm text-tertiary">постера ещё нет</span>
                )}
                <span className="absolute top-2 left-2 rounded-md bg-primary px-2 py-1 text-xs text-secondary shadow-xs ring-1 ring-primary ring-inset">3D — в другой партии</span>
              </div>
            )}
          </div>
          {/* ПК: кнопки внизу справа поверх окна меша (сам ряд не ловит касания — модель крутится под ним); телефон — отдельной строкой под окном */}
          <div className="flex flex-wrap items-end gap-2 sm:pointer-events-none sm:absolute sm:inset-x-3 sm:bottom-3 sm:z-10 sm:flex-row-reverse" data-controls="">
            <div className="pointer-events-auto flex flex-wrap items-end gap-2">{decision}</div>
            {modelUrl && (
              <div className="pointer-events-auto">
                <Button className="min-h-11" size="md" color="secondary" aria-pressed={manual} onPress={() => setManual((m) => !m)}>
                  {manual ? "Вернуть вращение" : "Покрутить 3D"}
                </Button>
              </div>
            )}
          </div>
        </div>
      </div>
      <div className="flex flex-col gap-0.5 text-xs text-tertiary">
        <span>
          {item.role ?? "?"} · {item.sku} · {date} · попытка {item.attempt ?? "?"} (seed {item.seed ?? "?"})
        </span>
        {item.variantsNote && <span className="text-secondary">{item.variantsNote}</span>}
        {item.photoStale && <span className="text-warning-primary">меш от старого фото — перегенерируется сам</span>}
      </div>
      {badge && (
        <span>
          {/* длинный текст состояния переносится, а не уходит на соседнюю карточку */}
          <Badge type="pill-color" color={badge.color} size="sm" className="size-auto max-w-full whitespace-normal">
            {badge.text}
          </Badge>
        </span>
      )}
      {error && <p className="text-xs text-error-primary">{error}</p>}
      {zoom && item.imageUrl && <PhotoLightbox src={item.imageUrl} alt={title} onClose={() => setZoom(false)} />}
    </section>
  );
}
