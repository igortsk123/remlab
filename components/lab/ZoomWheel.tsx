"use client";

// Картинка с увеличением колёсиком (1–4×, точка под курсором), двойной щелчок — сброс; щипок на сенсоре — родное увеличение браузера.
// Общая часть для MeshCheckZoom (/lab/mesh-check) и PhotoLightbox (/lab/mesh-audit): вынесена из MeshCheckZoom без изменений (Z177-n92к-4).

import { useEffect, useState } from "react";

export function ZoomWheel({ src, alt, empty = "снимка ещё нет" }: { src: string | null; alt: string; empty?: string }) {
  const [z, setZ] = useState({ s: 1, x: 50, y: 50 });
  useEffect(() => setZ({ s: 1, x: 50, y: 50 }), [src]);
  if (!src) return <span className="flex h-full items-center justify-center text-sm text-tertiary">{empty}</span>;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      className="h-full w-full object-contain transition-transform duration-100"
      style={{ transform: `scale(${z.s})`, transformOrigin: `${z.x}% ${z.y}%` }}
      onWheel={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        const s = Math.min(4, Math.max(1, z.s * (e.deltaY < 0 ? 1.25 : 0.8)));
        setZ({ s, x: ((e.clientX - r.left) / r.width) * 100, y: ((e.clientY - r.top) / r.height) * 100 });
      }}
      onDoubleClick={() => setZ({ s: 1, x: 50, y: 50 })}
    />
  );
}
