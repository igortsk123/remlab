"use client";

// Фото товара на весь экран (Z177-n92к-4, владелец TG 1217): открывается по клику/тапу на фото в карточке /lab/mesh-audit; закрыть — крестик, Esc или тап вне картинки.
// Увеличение — ZoomWheel (общий с MeshCheckZoom): колесо 1–4×, двойной щелчок — сброс, щипок на сенсоре — родное увеличение браузера.

import { useEffect } from "react";
import { ZoomWheel } from "./ZoomWheel";

export function PhotoLightbox({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-primary-solid" role="dialog" aria-modal="true" aria-label={alt} data-lightbox="photo" onClick={onClose}>
      <div className="flex items-center justify-between gap-2 px-3 py-2">
        <span className="truncate text-sm text-white">{alt}</span>
        <button type="button" onClick={onClose} aria-label="Закрыть" className="min-h-11 min-w-11 rounded-lg bg-primary/10 text-xl text-white">
          ×
        </button>
      </div>
      <div className="min-h-0 flex-1 p-3 sm:p-8">
        <div className="h-full w-full overflow-hidden rounded-xl bg-primary" onClick={(e) => e.stopPropagation()}>
          <ZoomWheel src={src} alt={alt} empty="фото нет" />
        </div>
      </div>
      <p className="px-3 pb-3 text-center text-xs text-quaternary">
        <span className="sm:hidden">щипком увеличить · тап вне фото или × — закрыть</span>
        <span className="hidden sm:inline">колёсиком увеличить · двойной щелчок — сбросить · Esc или щелчок вне фото — закрыть</span>
      </p>
    </div>
  );
}
