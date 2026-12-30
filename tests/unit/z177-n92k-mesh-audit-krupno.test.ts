import { readFileSync } from "node:fs";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AuditItemView } from "@/lib/mesh-audit/types";

// Z177-n92к (владелец TG 1212): /lab/mesh-audit — один меш в ряд на любой ширине, крупное окно 3D, модель вращается сама, кнопка «Покрутить».
(globalThis as { React?: unknown }).React = React;
const { MeshAuditCard } = await import("@/components/lab/MeshAuditCard");

const item = (o: Partial<AuditItemView> = {}): AuditItemView =>
  ({
    id: 1, sku: "99:1", name: "Диван Олли", role: "sofa", status: "pending", manualAttempts: 0, attempt: 1, seed: 7, generatedAt: null, redoneAt: null,
    posterUrl: "/p.webp", imageUrl: "/f.jpg", modelPath: "99_1/model.glb", variantsNote: null, photoStale: false, reworkError: null, ...o,
  }) as unknown as AuditItemView;
const html = (modelUrl: string | null, o: Partial<AuditItemView> = {}): string =>
  renderToStaticMarkup(React.createElement(MeshAuditCard, { item: item(o), rank: 3, modelUrl }));

describe("Z177-n92к: /lab/mesh-audit — один меш в ряд, крупно, крутится", () => {
  it("страница: одна колонка на всех ширинах (нет sm:grid-cols-2 / lg:grid-cols-4)", () => {
    const src = readFileSync("app/lab/mesh-audit/page.tsx", "utf8");
    expect(src).toContain('grid grid-cols-1 gap-6');
    expect(src).not.toMatch(/sm:grid-cols-2|lg:grid-cols-4|md:grid-cols-/);
  });
  it("модель есть: окно 3D сразу с вращением, крупное (70 vh на ПК, квадрат на телефоне), ленивая загрузка", () => {
    const h = html("/m/model.glb");
    expect(h).toContain("<model-viewer");
    expect(h).toContain('src="/m/model.glb"');
    expect(h).toContain('auto-rotate=""');
    expect(h).toContain('loading="lazy"');
    expect(h).not.toContain("camera-controls");
    expect(h).toContain("sm:h-[70vh]");
    expect(h).toContain("aspect-square");
  });
  it("кнопка «Покрутить» есть и крупная; без модели кнопки нет", () => {
    const h = html("/m/model.glb");
    expect(h).toContain("Покрутить");
    expect(h).toContain('aria-pressed="false"');
    expect(h).toContain("min-h-12");
    expect(html(null)).not.toContain("Покрутить");
  });
  it("без модели: постер крупно картинкой, подпись «3D — в другой партии», без model-viewer", () => {
    const h = html(null);
    expect(h).not.toContain("<model-viewer");
    expect(h).toContain('src="/p.webp"');
    expect(h).toContain("object-contain");
    expect(h).toContain("3D — в другой партии");
  });
  it("функции на месте: номер, имя, фото товара, кнопки решения", () => {
    const h = html("/m/model.glb");
    expect(h).toContain("#3 · Диван Олли");
    expect(h).toContain('title="Открыть фото товара в полный размер"');
    expect(h).toMatch(/переделать/i);
  });
  it("нажатие «Покрутить»: управление рукой и пауза вращения, повторное — вернуть (правило в разметке компонента)", () => {
    const src = readFileSync("components/lab/MeshAuditCard.tsx", "utf8");
    expect(src).toContain('manual ? { "camera-controls": "" } : { "auto-rotate": ""');
    expect(src).toContain('manual ? "Вернуть вращение" : "Покрутить"');
  });
  it("n92к-2: слева фото товара (image_url), справа меш; подписи «Фото» и «Модель»; на телефоне фото сверху (одна колонка), на ПК две равные", () => {
    const h = html("/m/model.glb");
    expect(h).toContain("sm:grid-cols-2");
    expect(h).toContain("grid-cols-1");
    const photo = h.indexOf('data-half="photo"'), model = h.indexOf('data-half="model"');
    expect(photo).toBeGreaterThan(-1);
    expect(model).toBeGreaterThan(photo);
    expect(h.slice(photo, model)).toContain('src="/f.jpg"');
    expect(h.slice(photo, model)).toContain(">Фото<");
    expect(h.slice(model)).toContain(">Модель<");
    expect(h.slice(model)).toContain("<model-viewer");
    expect(h.slice(photo, model)).not.toContain("<model-viewer");
    // обе половины — один и тот же размер окна
    expect(h.match(/sm:h-\[70vh\]/g)?.length).toBe(2);
  });
  it("n92к-2: нет фото — подпись вместо пустой дыры; нет модели — справа постер крупно", () => {
    expect(html("/m/model.glb", { imageUrl: null })).toContain("фото товара не загружено");
    const h = html(null, { imageUrl: null });
    expect(h.slice(h.indexOf('data-half="model"'))).toContain('src="/p.webp"');
  });
});
