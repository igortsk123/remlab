// План Астры №485 (тип Б, M3, c-kartochka): блок «Результат» карточки загрузки связывает автора, состояние и доступный результат.
// Данные — настоящие поля карточки (`CardData`); нет данных — «нет данных» серым, зелёным — никогда; адрес тура есть только у готового задания с живой ссылкой.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NOT_ACTIVE_RESULT, NO_DATA, cardResult } from "@/lib/admin/card-result";
import { BUYER_NOT_ACTIVE, type Activation, type UploadStatus } from "@/lib/admin/uploads-view";

// Компоненты кабинета собираются без автоподключения React: как в соседних тестах (copy-button.test.ts), отдаём его глобально до загрузки страницы.
(globalThis as { React?: unknown }).React = React;
const { UploadResult } = await import("@/components/lk/UploadResult");

const URL_BUYER = "https://remont-lab.online/t/7F3K-2Q";
const card = (status: UploadStatus, over: { author?: string | null; buyerUrl?: string | null; activation?: Activation } = {}) => ({
  author: over.author === undefined ? "Иванова А. · API партнёра" : over.author,
  status,
  buyerUrl: over.buyerUrl === undefined ? URL_BUYER : over.buyerUrl,
  activation: over.activation ?? ("yes" as Activation),
});
const STATUSES: UploadStatus[] = ["queued", "running", "done", "failed", "cancelled", "expired", "revoked"];

describe("cardResult: автор, состояние, результат", () => {
  it("готовое задание с живой ссылкой: зелёный тур, адрес тура, автор как есть", () => {
    const r = cardResult(card("done"));
    expect(r.result).toEqual({ text: "Тур 3D готов — можно открыть и скопировать адрес", tone: "ok", tourUrl: URL_BUYER });
    expect(r.state).toEqual({ text: "Тур готов", tone: "ok" });
    expect(r.author).toEqual({ text: "Иванова А. · API партнёра", tone: "ok" });
  });

  it("адрес тура есть только у готового задания: у остальных шести статусов его нет, даже если ссылка в данных осталась", () => {
    for (const s of STATUSES.filter((x) => x !== "done")) expect(cardResult(card(s)).result.tourUrl, s).toBeNull();
    expect(cardResult(card("done", { buyerUrl: null })).result.tourUrl).toBeNull();
  });

  it("результата нет — причина словами, серым; зелёный только у готового тура", () => {
    expect(cardResult(card("queued")).result).toEqual({ text: "В очереди — результата ещё нет", tone: "gray", tourUrl: null });
    expect(cardResult(card("running")).result.text).toBe("Собирается — результата ещё нет");
    expect(cardResult(card("revoked")).result).toEqual({ text: "Партнёр снял публикацию — результата нет", tone: "gray", tourUrl: null });
    expect(cardResult(card("done", { buyerUrl: null })).result).toEqual({ text: "Срок тура вышел — результата больше нет", tone: "gray", tourUrl: null });
    expect(cardResult(card("done", { buyerUrl: null })).state).toEqual({ text: "Истёк срок", tone: "gray" });
    for (const s of STATUSES) for (const buyerUrl of [URL_BUYER, null]) {
      const r = cardResult(card(s, { buyerUrl }));
      if (!(s === "done" && buyerUrl)) {
        expect(r.result.tone, `${s}/${buyerUrl}`).not.toBe("ok");
        expect(r.state.tone, `${s}/${buyerUrl}`).not.toBe("ok");
      }
    }
  });

  it("ошибка — красным и без тура", () => {
    const r = cardResult(card("failed"));
    expect(r.result).toEqual({ text: "Не получилось — результата нет", tone: "bad", tourUrl: null });
    expect(r.state).toEqual({ text: "Ошибка", tone: "bad" });
  });

  it("ссылка покупателя не активирована (агент не нажал «Подтвердить планировку»): не зелёным, без адреса тура — жёлтым «не видит»", () => {
    const r = cardResult(card("done", { activation: "no" }));
    expect(r.result).toEqual({ text: "Тур собран, но покупатель его ещё не видит — ссылка не активирована", tone: "warn", tourUrl: null });
    expect(r.state).toEqual({ text: "Ждёт подтверждения", tone: "warn" });
    expect(NOT_ACTIVE_RESULT).toBe(r.result.text);
    // задание без ключа агента (`open`) и подтверждённое (`yes`) — тур покупатель видит
    for (const activation of ["open", "yes"] as Activation[]) expect(cardResult(card("done", { activation })).result.tourUrl, activation).toBe(URL_BUYER);
    // не активирована, а срок вышел или ошибка — решает статус, не активация
    expect(cardResult(card("done", { activation: "no", buyerUrl: null })).result.text).toBe("Срок тура вышел — результата больше нет");
    expect(cardResult(card("failed", { activation: "no" })).result.tone).toBe("bad");
  });

  it("нет автора (задание до миграции 095): «нет данных» серым, не зелёным и не пустое место", () => {
    for (const author of [null, ""]) expect(cardResult(card("done", { author })).author).toEqual({ text: NO_DATA, tone: "gray" });
    expect(NO_DATA).toBe("нет данных");
  });
});

describe("блок на странице", () => {
  const html = (status: UploadStatus, over: Parameters<typeof card>[1] = {}, copied = false) =>
    renderToStaticMarkup(createElement(UploadResult, { r: cardResult(card(status, over)), copied, onCopy: () => undefined, onOpen: () => undefined }));

  it("не активирована: ни «Открыть тур», ни «Скопировать адрес тура», текст жёлтым", () => {
    const h = html("done", { activation: "no" });
    expect(h).not.toContain("Открыть тур");
    expect(h).not.toContain("Скопировать адрес тура");
    expect(h).not.toContain(URL_BUYER);
    expect(h).toContain('data-testid="card-result-text" data-tone="warn"');
    expect(h).toContain("text-warning-primary");
    expect(BUYER_NOT_ACTIVE).toContain("не активирована");   // та же причина, что у строки под ссылками карточки
  });

  it("готовый тур: обе кнопки, «Открыть тур» ведёт на адрес тура в новой вкладке", () => {
    const h = html("done");
    expect(h).toContain("Результат");
    expect(h).toContain("Скопировать адрес тура");
    expect(h).toContain("Открыть тур");
    expect(h).toContain(`href="${URL_BUYER}"`);
    expect(h).toContain('target="_blank"');
    expect(h).toContain('data-testid="card-result-text" data-tone="ok"');
    expect(html("done", {}, true)).toContain("Скопировано ✓");
  });

  it("результата нет: ни «Открыть тур», ни «Скопировать адрес тура», причина серым", () => {
    for (const s of ["queued", "running", "cancelled", "expired", "revoked"] as UploadStatus[]) {
      const h = html(s);
      expect(h, s).not.toContain("Открыть тур");
      expect(h, s).not.toContain("Скопировать адрес тура");
      expect(h, s).toContain('data-testid="card-result-text" data-tone="gray"');
    }
    expect(html("failed")).toContain('data-testid="card-result-text" data-tone="bad"');
  });

  it("нет автора — «нет данных» серым в строке «Автор»", () => {
    const h = html("done", { author: null });
    expect(h).toContain('data-testid="card-result-author" data-tone="gray"');
    expect(h).toContain("нет данных");
  });
});

describe("карточка загрузки подключает блок", () => {
  const src = readFileSync("components/lk/UploadCard.tsx", "utf8");
  // Копирование («Скопировано ✓», запись в журнал просмотров, поле «Адрес тура», когда копировать не дали) и открытие проверяет e2e на настоящей странице:
  // e2e/lk/m3/c-kartochka-rezultat.spec.ts (поиск строки в файле их не отличает — поломки M9/M11/M12 приёмки p5 такой проверкой не ловились).
  it("блок берёт слова у cardResult; второго экрана нет", () => {
    expect(src).toContain("<UploadResult r={cardResult(c)}");
  });
  it("прежние блоки на месте: ссылки, загрузка, подтверждение, путь задания, журнал", () => {
    for (const t of ['title="Ссылки"', 'title="Загрузка"', 'title="Подтверждение"', 'title="Путь задания"', 'title="Журнал просмотров"']) expect(src).toContain(t);
  });
});
