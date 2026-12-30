import { readFileSync } from "node:fs";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { auditToCheckHref } from "@/lib/mesh-audit/check-href";
import { ALL_SECTION, allCount, countSections, rolesOf, SECTIONS, validSection } from "@/lib/mesh-audit/sections";
import type { AuditItemView } from "@/lib/mesh-audit/types";

// Z177-q32 (владелец TG 1226 «одну да»): «Приёмка мешей» и «Проверка мешей» — одна страница /lab/mesh-check. Список функций — lab-ramka-q24/etap2-spisok-funkcij.md (19 строк).
(globalThis as { React?: unknown }).React = React;
const { MeshCheckCard } = await import("@/components/lab/MeshCheckCard");
const { MeshCheckTabs, MeshCheckTop } = await import("@/components/lab/MeshCheckNav");
const read = (p: string) => readFileSync(p, "utf8");

const item = (o: Partial<AuditItemView> = {}): AuditItemView =>
  ({
    id: 1, sku: "99:1", name: "Диван Олли", role: "диван", status: "pending", manualAttempts: 0, attempt: 1, seed: 7, generatedAt: null, redoneAt: null, mark: null,
    note: null, noteSeq: 0, posterUrl: "/p.webp", posterHdUrl: null, imageUrl: "/f.jpg", modelPath: "99_1/model.glb", variantsNote: "цвет: серый", photoStale: false, reworkError: null, generationKey: "g1", ...o,
  }) as unknown as AuditItemView;
const card = (modelUrl: string | null, o: Partial<AuditItemView> = {}): string =>
  renderToStaticMarkup(React.createElement(MeshCheckCard, { item: item(o), rank: 3, modelUrl, onZoom: () => undefined, onChange: () => undefined }));

describe("q32: старые адреса ведут на единую страницу", () => {
  it("/lab/mesh-audit?page=N → /lab/mesh-check?s=all&p=N; без страницы, 1 и мусор — первая", () => {
    expect(auditToCheckHref("7")).toBe("/lab/mesh-check?s=all&p=7");
    expect(auditToCheckHref("1")).toBe("/lab/mesh-check?s=all");
    expect(auditToCheckHref(undefined)).toBe("/lab/mesh-check?s=all");
    for (const bad of ["0", "-3", "abc", "7;x", "1e3", "99999999", "//evil.example", ""]) expect(auditToCheckHref(bad), bad).toBe("/lab/mesh-check?s=all");
  });
  it("страница приёмки только переводит: redirect через auditToCheckHref, своих данных и входа не держит", () => {
    const s = read("app/lab/mesh-audit/page.tsx");
    expect(s).toContain("redirect(auditToCheckHref(page))");
    expect(s).not.toMatch(/listPage|reviewerOk|MeshAuditCard/);
  });
  it("в меню один пункт «Проверка мешей», «Приёмки мешей» нет", () => {
    const m = read("components/lk/menu.ts");
    expect(m).toContain('label: "Проверка мешей"');
    expect(m).not.toContain("Приёмка мешей");
    expect(m).not.toContain('"/lab/mesh-audit"');
  });
});

describe("q32: раздел «Все товары»", () => {
  it("раздел без фильтра по роли; известный тип — только если в нём есть карточки", () => {
    expect(rolesOf(ALL_SECTION)).toBeNull();
    expect(SECTIONS.some((s) => s.key === ALL_SECTION)).toBe(false); // «Все» — не тип товара: в счётчики по ролям не попадает
    const counts = countSections([{ role: "диван", checked: true }, { role: "кресло", checked: false }]);
    expect(validSection("all", counts)).toBe("all");
    expect(validSection("divan", counts)).toBe("divan");
    expect(validSection("stul", counts)).toBeUndefined(); // раздела без карточек нет
    expect(validSection("zzz", counts)).toBeUndefined();
    expect(validSection(undefined, counts)).toBeUndefined();
  });
  it("итог «Все товары» — сумма по разделам", () => {
    const c = countSections([{ role: "диван", checked: true }, { role: "диван", checked: false }, { role: "кресло", checked: true }, { role: null, checked: false }]);
    expect(allCount(c)).toEqual({ key: "all", title: "Все товары", total: 4, checked: 2 });
  });
  it("запрос: «Все товары» без фильтра роли, порядок по id как у старой «Приёмки» (номер #N сохраняется)", () => {
    const s = read("lib/mesh-audit/repo-check.ts");
    expect(s).toContain("section === ALL_SECTION ? undefined");
    expect(s).toContain("orderBy(asc(meshAuditItems.id))");
  });
  it("вкладка «Все товары» первая, с итогом; «просмотрено X из N» рядом с «проверено»", () => {
    const counts = countSections([{ role: "диван", checked: true }, { role: "кресло", checked: false }]);
    const tabs = renderToStaticMarkup(React.createElement(MeshCheckTabs, { counts, section: "all" }));
    expect(tabs.indexOf("Все товары")).toBeLessThan(tabs.indexOf("Диваны"));
    expect(tabs).toContain("1/2");
    expect(tabs).toContain('aria-current="page"');
    const top = renderToStaticMarkup(React.createElement(MeshCheckTop, { counts, seen: 5, total: 2 }));
    expect(top).toContain("проверено 1 из 2");
    expect(top).toContain("просмотрено 5 из 2");
    expect(renderToStaticMarkup(React.createElement(MeshCheckTop, { counts }))).not.toContain("просмотрено");
  });
});

describe("q32: карточка — образец 1216 + решение проверки", () => {
  it("«#N · имя» сверху; слева фото (1/3), справа окно меша (2/3), одной высоты; без рамки-карточки", () => {
    const h = card("/m/model.glb");
    expect(h.indexOf("#3 · Диван Олли")).toBeLessThan(h.indexOf('data-half="photo"'));
    expect(h).toContain("sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]");
    expect(h.indexOf('data-half="model"')).toBeGreaterThan(h.indexOf('data-half="photo"'));
    expect(h.match(/sm:h-\[70vh\]/g)?.length).toBe(2);
    expect(h.slice(h.indexOf('data-half="photo"'), h.indexOf('data-half="model"'))).toContain('src="/f.jpg"');
  });
  it("модель есть: сама вращается, ленивая загрузка; «Покрутить 3D» — управление рукой, повтор возвращает вращение", () => {
    const h = card("/m/model.glb");
    expect(h).toContain("<model-viewer");
    expect(h).toContain('auto-rotate=""');
    expect(h).toContain('loading="lazy"');
    expect(h).not.toContain("camera-controls");
    expect(h).toContain("Покрутить 3D");
    expect(h).toContain('aria-pressed="false"');
    const src = read("components/lab/MeshCheckCard.tsx");
    expect(src).toContain('manual ? { "camera-controls": "" } : { "auto-rotate": ""');
    expect(src).toContain('manual ? "Вернуть вращение" : "Покрутить 3D"');
  });
  it("модели нет в залитой партии: постер крупно, метка «3D — в другой партии», кнопки «Покрутить» нет, «Ок/Брак» есть", () => {
    const h = card(null);
    expect(h).not.toContain("<model-viewer");
    expect(h).toContain('src="/p.webp"');
    expect(h).toContain("3D — в другой партии");
    expect(h).not.toContain("Покрутить");
    expect(h).toContain("✓ Ок");
    expect(h).toContain("✕ Брак");
  });
  it("«Ок» и «Брак» внизу справа поверх окна меша (на телефоне под ним); «Переделать»/«Отменить» заменены повтором «Брак»", () => {
    const h = card("/m/model.glb");
    const model = h.slice(h.indexOf('data-half="model"'));
    expect(model).toContain("sm:absolute");
    expect(model).toContain("sm:bottom-3");
    expect(model.indexOf("✕ Брак")).toBeGreaterThan(model.indexOf("</model-viewer>"));
    expect(h).not.toContain("Переделать");
    expect(h.match(/✕ Брак/g)?.length).toBe(1);
  });
  it("отметка видна: рамка по «Ок» / «Брак»; нажатая кнопка помечена", () => {
    expect(card("/m", { mark: "ok" } as Partial<AuditItemView>)).toContain("ring-fg-success-secondary");
    const bad = card("/m", { mark: "bad" } as Partial<AuditItemView>);
    expect(bad).toContain("ring-error_subtle");
    expect(bad).toMatch(/aria-pressed="true"[^>]*>✕ Брак/);
  });
  it("метка состояния: на переделке n из 3, не удалась + причина, нужна замена, сделана заново — одна строка", () => {
    expect(card("/m", { status: "redo_queued", manualAttempts: 1 } as Partial<AuditItemView>)).toContain("на переделке 1 из 2");
    expect(card("/m", { status: "redo_blocked", reworkError: "нет машины" } as Partial<AuditItemView>)).toContain("переделка не удалась: нет машины");
    expect(card("/m", { status: "replace_needed" } as Partial<AuditItemView>)).toContain("нужна замена товара или фото");
    expect(card("/m", { redoneAt: "2026-12-30T10:00:00Z", manualAttempts: 1 } as Partial<AuditItemView>)).toContain("сделана заново");
  });
  it("служебная строка: роль · sku · дата · попытка (seed), варианты цвета, «меш от старого фото»", () => {
    const h = card("/m", { photoStale: true });
    expect(h).toContain("диван · 99:1 · — · попытка 1 (seed 7)");
    expect(h).toContain("цвет: серый");
    expect(h).toContain("меш от старого фото — перегенерируется сам");
  });
  it("фото и снимок модели увеличиваются (окно с колесом/щипком, ←/→, «Ок/Брак» внутри); нет фото — подпись", () => {
    const h = card("/m/model.glb");
    expect(h).toContain('aria-label="Увеличить фото товара"');
    expect(h).toContain('aria-label="Увеличить: снимок модели"');
    expect(card("/m", { imageUrl: null })).toContain("фото товара не загружено");
    expect(read("components/lab/MeshCheckZoom.tsx")).toContain('from "./ZoomWheel"');
  });
  it("комментарий — в карточке (сохраняется сам), перед «Браком» досылается", () => {
    const s = read("components/lab/MeshCheckCard.tsx");
    expect(s).toContain("<MeshCheckNote");
    expect(s).toContain("note.current.flush()");
  });
});

describe("q32: страница и доска", () => {
  it("доска: один меш в ряд на любой ширине, номер карточки от начала страницы, счётчик раздела — по роли карточки", () => {
    const s = read("components/lab/MeshCheckBoard.tsx");
    expect(s).toContain("grid grid-cols-1 gap-6");
    expect(s).not.toMatch(/sm:grid-cols-2|lg:grid-cols-|md:grid-cols-/);
    expect(s).toContain("rank={firstRank + i}");
    expect(s).toContain("sectionOf(it.role)");
    expect(s).toContain("checkHref(section, filter, page + 1)"); // «следующие 20 →» и «← назад»
  });
  it("страница: плашка партии 3D и «просмотрено» — на единой странице; партия по номеру страницы — только в «Все товары» без фильтра", () => {
    const s = read("app/lab/mesh-check/page.tsx");
    expect(s).toContain("<MeshAuditBatchBar");
    expect(s).toContain("<MeshAuditSeen");
    expect(s).toContain("seenCount()");
    expect(s).toContain('all && filter === "all" ? served.legacy.get(thisBatch)');
    expect(s).toContain("firstRank={(page - 1) * PAGE_SIZE + 1}");
  });
  it("вход: форма входа прежняя (ключ проверяющего или админ), имя «Кто проверяет?» обязательно для всех нажатий", () => {
    const s = read("app/lab/mesh-check/page.tsx");
    expect(s).toContain("reviewerOk()");
    expect(s).toContain("<MeshCheckReviewer>");
    expect(read("components/lab/MeshCheckCard.tsx")).toContain("useReviewer()");
  });
});
