"use client";

// Карточка единой страницы «Проверка мешей» (Z177-q32, владелец TG 1226 «одну да»; вид — образец владельца TG 1216, план lab-ramka-q24/etap2-spisok-funkcij.md):
// сверху «#N · имя»; слева ФОТО товара (~1/3), справа ШИРОКОЕ окно меша (~2/3), оба одной высоты. Модель есть — сама вращается, GLB грузится лениво;
// «Покрутить 3D» — управление рукой и пауза вращения, повторное нажатие возвращает вращение. Нет модели в залитой партии — постер крупно и метка «3D — в другой партии».
// Внизу справа ПОВЕРХ окна меша (на телефоне — под ним): «✓ Ок» / «✕ Брак» (повтор снимает; «Брак» = прежнее «Переделать», та же очередь переделки, на последней попытке
// сам становится «нужна замена»; отмена случайного — повтор «Брак» с теми же предупреждениями), «Покрутить». Под окном: комментарий (сохраняется сам), метка состояния, служебная строка.
// Фото и снимок модели увеличиваются окном MeshCheckZoom (колесо/щипок, ←/→ — соседняя карточка, «Ок/Брак» внутри). Сеть — lib/mesh-audit/check-client.ts; правила — marks.ts.

import { useRef, useState } from "react";
import { checkStateLine } from "@/lib/mesh-audit/marks";
import type { NoteSaver } from "@/lib/mesh-audit/note-saver";
import type { AuditItemView } from "@/lib/mesh-audit/types";
import { MeshCheckNote } from "./MeshCheckNote";
import { MeshCheckPresses } from "./MeshCheckPresses";
import { useReviewer } from "./MeshCheckReviewer";
import { useMeshPress } from "./useMeshPress";

export type ZoomWhich = "photo" | "model";

interface Props {
  item: AuditItemView;
  rank: number;
  modelUrl: string | null; // null — модели этой партии нет на сервере
  onZoom: (which: ZoomWhich) => void;
  onChange: (item: AuditItemView) => void;
}

const LOUPE = (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-4-4M11 8v6M8 11h6" />
  </svg>
);

// обе колонки одной высоты: квадрат на телефоне, ~70 vh на ПК
const BOX = "aspect-square sm:aspect-auto sm:h-[70vh] sm:min-h-[420px]";

export function MeshCheckCard({ item, rank, modelUrl, onZoom, onChange }: Props) {
  const reviewer = useReviewer();
  const note = useRef<NoteSaver | null>(null);
  const [manual, setManual] = useState(false); // false — модель сама вращается; true — крутит рукой, вращение на паузе
  const { busy, error, press } = useMeshPress(item, reviewer, onChange, async () => {
    if (note.current?.pending()) await note.current.flush();
  });
  const line = checkStateLine(item);
  const title = item.name || item.sku;
  const date = item.generatedAt ? new Date(item.generatedAt).toLocaleDateString("ru-RU") : "—";
  const poster = item.posterHdUrl ?? item.posterUrl;

  const border = item.mark === "ok" ? "ring-fg-success-secondary" : item.mark === "bad" ? "ring-error_subtle" : "ring-transparent";
  return (
    <section className={`flex w-full flex-col gap-3 rounded-xl p-1 ring-2 ring-inset ${border}`} data-sku={item.sku} id={`c${item.id}`}>
      <h2 className="text-base font-semibold text-primary sm:text-lg">
        #{rank} · {title}
      </h2>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]" data-testid="mesh-check-halves">
        <div className="min-w-0" data-half="photo">
          <div className={`relative flex items-center justify-center overflow-hidden rounded-lg bg-secondary ${BOX}`}>
            {item.imageUrl ? (
              <button type="button" onClick={() => onZoom("photo")} className="h-full w-full cursor-zoom-in" aria-label="Увеличить фото товара" title="Нажмите — фото на весь экран">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={item.imageUrl} alt="фото товара" className="h-full w-full object-contain" loading="lazy" />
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
            {poster && (
              <button
                type="button"
                onClick={() => onZoom("model")}
                aria-label="Увеличить: снимок модели"
                title="Снимок модели — рядом с фото, «Ок/Брак» внутри"
                className="absolute top-2 right-2 grid size-9 place-items-center rounded-lg bg-primary text-secondary shadow-xs ring-1 ring-secondary"
              >
                {LOUPE}
              </button>
            )}
          </div>
          {/* ПК: кнопки внизу справа поверх окна меша (сам ряд не ловит касания — модель крутится под ним); телефон — отдельной строкой под окном */}
          <div className="flex flex-wrap items-end gap-2 sm:pointer-events-none sm:absolute sm:inset-x-3 sm:bottom-3 sm:z-10 sm:flex-row-reverse" data-controls="">
            <div className="pointer-events-auto w-full sm:w-64">
              <MeshCheckPresses mark={item.mark} busy={busy} onPress={press} />
            </div>
            {modelUrl && (
              <div className="pointer-events-auto">
                <button
                  type="button"
                  aria-pressed={manual}
                  onClick={() => setManual((m) => !m)}
                  className="flex min-h-11 items-center rounded-lg bg-primary px-4 text-sm font-semibold text-secondary shadow-xs ring-1 ring-primary ring-inset"
                >
                  {manual ? "Вернуть вращение" : "Покрутить 3D"}
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
      <MeshCheckNote item={item} reviewer={reviewer} saverRef={note} />
      {line && <span className={`text-xs ${line.tone === "bad" ? "text-error-primary" : "text-tertiary"}`}>{line.text}</span>}
      <div className="flex flex-col gap-0.5 text-xs text-tertiary">
        <span>
          {item.role ?? "?"} · {item.sku} · {date} · попытка {item.attempt ?? "?"} (seed {item.seed ?? "?"})
        </span>
        {item.variantsNote && <span className="text-secondary">{item.variantsNote}</span>}
        {item.photoStale && <span className="text-warning-primary">меш от старого фото — перегенерируется сам</span>}
      </div>
      {error && <p className="text-xs text-error-primary">{error}</p>}
    </section>
  );
}
