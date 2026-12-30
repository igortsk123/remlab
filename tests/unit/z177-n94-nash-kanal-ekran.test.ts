// Z177-n94: «Наш канал» на ЭКРАНЕ «Админ → Загрузки» (отрисовка готовой разметки, не исходника): не владелец (сотрудник, партнёр) не видит ни колонки, ни фильтра,
// ни подписи канала — даже если в данные по ошибке попали поля чтения; владелец видит всё. Данные подставляются вместо ответа сервера: вторая переменная состояния
// компонента (query, text, data…) отдаёт заданный результат, эффекты при отрисовке на сервере не запускаются.
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { UploadItem, UploadsResult } from "@/lib/admin/uploads";

(globalThis as { React?: unknown }).React = React;

let DATA: UploadsResult | null = null;
let calls = 0;
vi.mock("react", async (orig) => {
  const R = await orig<typeof import("react")>();
  const useState = ((init: unknown) => {
    const i = calls++;
    if (i === 2) return [DATA, () => {}];   // порядок в UploadsView: query, text, data
    return R.useState(init as never);
  }) as unknown as typeof R.useState;
  return { ...R, default: { ...R, useState }, useState };
});

const SEKRET_KANALA = "платное API · учётка zz-секрет-7";

const item = (n: number, owner: boolean, leak = false): UploadItem => ({
  id: `KDR${String(n).padStart(19, "0")}`, short: `KDR00${n}`, createdAt: "2026-12-29T10:00:00Z", partnerId: "kdr-partner", partnerName: "Партнёр К", isTest: false,
  status: "done", activation: "yes", activatedAt: "2026-12-29T10:05:00Z", uploadIp: "203.0.113.7", browser: "Chrome", confirmIp: null, confirmBrowser: null,
  author: "Иван", channel: "try", keyId: null, linkKey: true, tourUrl: `https://example.test/try/KDR${n}/tour`,
  ...(owner || leak ? { readSource: "api", readLabel: SEKRET_KANALA, readHint: "подсказка-канала", readKind: "api" as const, readUsd: 0.12 } : {}),
});
const result = (owner: boolean, leak = false): UploadsResult => ({
  owner, items: [item(1, owner, leak), item(2, owner, leak)], total: 2, page: 1, pages: 1,
  stats: { n30: 2, today: 2, activated30: 2, busy: 0, queued: 0, failed30: 0 }, partners: [{ id: "kdr-partner", name: "Партнёр К" }], access: true,
});

const render = async (d: UploadsResult): Promise<string> => {
  DATA = d;
  calls = 0;
  const { UploadsView } = await import("@/components/lk/UploadsView");
  return renderToStaticMarkup(React.createElement(UploadsView, { cardBase: "/admin/uploads/" }));
};
beforeEach(() => { calls = 0; });

describe("Z177-n94: «Наш канал» на экране Загрузок — только владельцу", () => {
  it("владелец: колонка, фильтр, подпись канала в таблице и в карточке телефона", async () => {
    const h = await render(result(true));
    expect(h).toContain("Наш канал");
    expect(h).toContain("KDR001");
    expect(h).toContain("учётка zz-секрет-7");
    expect(h).toContain('aria-label="Наш канал"');
  });
  it("не владелец: ни колонки, ни фильтра, ни подписи канала", async () => {
    const h = await render(result(false));
    expect(h).toContain("KDR001");
    expect(h).not.toContain("Наш канал");
    expect(h).not.toContain("zz-секрет-7");
    expect(h).not.toContain("подсказка-канала");
  });
  it("не владелец, даже если в данные по ошибке попали поля чтения: на экране их нет", async () => {
    const h = await render(result(false, true));
    expect(h).toContain("KDR002");
    expect(h).not.toContain("Наш канал");
    expect(h).not.toContain("zz-секрет-7");
    expect(h).not.toContain("подсказка-канала");
  });
  it("«Откуда» остаётся у всех, а кнопки адреса тура и ссылки — у обеих ролей", async () => {
    for (const owner of [true, false]) {
      const h = await render(result(owner));
      expect(h).toContain("Откуда");
      expect(h).toContain('data-testid="kopiya-tura"');
      expect(h).toContain('data-testid="otkryt-tur"');
    }
  });
});
