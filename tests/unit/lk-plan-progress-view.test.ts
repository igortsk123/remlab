// Z4170 (план Астры №1019, «Связь с конвейером»): «где моя планировка» в кабинете — этап, задержка, готовые комнаты, переход к результату; «Тур обновлён» и переход к изменениям (поправка владельца TG 2000, §2.7).
// Все слова и числа записаны руками (1016: lib/lk/plan-progress.ts — этапы и слова; здесь — что и когда кабинет показывает), а не вычислены тем же кодом.
import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PlanProgress, progressView, roomsText, delayText, type PlanPipeline } from "@/components/lk/PlanProgress";

(globalThis as { React?: unknown }).React = React;

const T0 = "2027-01-01T10:00:00Z";
const at = (min: number): Date => new Date(Date.parse(T0) + min * 60_000);
const iso = (min: number): string => at(min).toISOString();

/** Чтение идёт (растр с 1-й минуты), мебель/тур/фото ещё впереди. */
const reading = (over: Partial<PlanPipeline> = {}): PlanPipeline => ({
  status: "running", stage: "raster", stages: [{ stage: "queued", at: iso(0) }, { stage: "raster", at: iso(1) }], createdAt: T0,
  furniture: "pending", tourPublished: false, photos: "pending", ...over,
});
/** Чтение закончено, идёт мебель/тур/фото. */
const afterRead = (over: Partial<PlanPipeline> = {}): PlanPipeline => reading({ status: "done", stage: "done", stages: [{ stage: "queued", at: iso(0) }, { stage: "done", at: iso(10) }], ...over });
/** Всё готово: тур опубликован, мебель и фото есть. */
const ready = (over: Partial<PlanPipeline> = {}): PlanPipeline => afterRead({ furniture: "done", tourPublished: true, photos: "done", ...over });

describe("этап и слова — из плана 1016, кабинет их не придумывает", () => {
  it("идёт чтение: «Читаем планировку», этап reading, планировка ещё не готова", () => {
    const v = progressView(reading(), at(3));
    expect([v.headline, v.stage, v.planningDone, v.outcome]).toEqual(["Читаем планировку", "reading", false, "running"]);
  });
  it("планировка закончена, 3D собирается: «Планировка готова — собираем 3D-тур» (поправка владельца TG 2000), результата ещё нет", () => {
    const v = progressView(afterRead({ furniture: "done", resultHref: "/try/abc/open" }), at(12));
    expect([v.headline, v.planningDone, v.result]).toEqual(["Планировка готова — собираем 3D-тур", true, null]);
  });
  it("всё готово: «Готово»", () => {
    expect(progressView(ready(), at(30)).headline).toBe("Готово");
  });
  it("ошибка ДО конца планировки — этап, на котором остановилось; ПОСЛЕ — планировка всё равно готова", () => {
    expect(progressView(reading({ status: "failed" }), at(5)).headline).toBe("Не получилось на этапе: Читаем планировку");
    expect(progressView(afterRead({ status: "failed", furniture: "done" }), at(40)).headline).toBe("Планировка готова, но дальше не получилось — чиним");
  });
});

describe("задержка — только у незаконченного задания и только дольше обычного для этапа", () => {
  it("чтение: на 10-й минуте в этапе ещё нет, на 11-й — «Задерживается: уже 11 мин — читаем планировку»", () => {
    expect(progressView(reading(), at(11)).delay).toBeNull();               // в этапе с 1-й минуты: 10 мин — граница, не «дольше»
    expect(progressView(reading(), at(12)).delay).toBe("Задерживается: уже 11 мин — читаем планировку");
  });
  it("для каждого этапа — свой порог (мебель 20, тур 15): 16 мин в туре — задержка, 16 мин в мебели — нет", () => {
    const tour = afterRead({ furniture: "done" });                           // этап «tour», вошли в чтение-done на 10-й минуте
    expect(progressView(tour, at(10 + 16)).delay).toBe("Задерживается: уже 16 мин — собираем 3D-тур");
    const furn = afterRead();
    expect(progressView(furn, at(10 + 16)).delay).toBeNull();
    expect(progressView(furn, at(10 + 21)).delay).toBe("Задерживается: уже 21 мин — подбираем и расставляем мебель");
  });
  it("закончено (готово, ошибка, отмена, срок) — задержки нет, сколько бы ни прошло", () => {
    expect(progressView(ready(), at(100_000)).delay).toBeNull();
    for (const status of ["failed", "cancelled", "expired"] as const) expect(progressView(reading({ status }), at(100_000)).delay, status).toBeNull();
  });
  it("слова задержки: с маленькой буквы этапа, число минут — как в этапе", () => {
    expect(delayText(7, "Ждёт очереди")).toBe("Задерживается: уже 7 мин — ждёт очереди");
  });
});

describe("готовые комнаты", () => {
  it("«Готово комнат: 2 из 5», в том числе «0 из 3» и «5 из 5»", () => {
    expect(roomsText({ ready: 2, total: 5 })).toBe("Готово комнат: 2 из 5");
    expect(roomsText({ ready: 0, total: 3 })).toBe("Готово комнат: 0 из 3");
    expect(roomsText({ ready: 5, total: 5 })).toBe("Готово комнат: 5 из 5");
  });
  it("нет данных или неверные числа — строки нет (не подгоняем): готово больше, чем всего; отрицательные; дробные; комнат нет", () => {
    for (const r of [null, undefined, { ready: 6, total: 5 }, { ready: -1, total: 3 }, { ready: 1.5, total: 3 }, { ready: 1, total: 2.5 }, { ready: 0, total: 0 }, { ready: Number.NaN, total: 3 }]) expect(roomsText(r), JSON.stringify(r)).toBeNull();
  });
  it("в показе задания строка комнат — из данных задания", () => {
    expect(progressView(afterRead({ rooms: { ready: 1, total: 4 } }), at(12)).rooms).toBe("Готово комнат: 1 из 4");
    expect(progressView(afterRead(), at(12)).rooms).toBeNull();
  });
});

describe("переход к результату — только при опубликованном туре и со своей ссылкой", () => {
  it("тур опубликован, ссылка дана — «Открыть результат»; фото ещё готовятся — ссылка уже есть", () => {
    expect(progressView(ready({ resultHref: "/try/abc/open" }), at(30)).result).toEqual({ href: "/try/abc/open", label: "Открыть результат" });
    expect(progressView(ready({ photos: "pending", resultHref: "/try/abc/open" }), at(30)).result).toEqual({ href: "/try/abc/open", label: "Открыть результат" });
  });
  it("нет тура — нет ссылки, даже если ссылка дана; нет ссылки — нет кнопки, даже при готовом туре", () => {
    expect(progressView(afterRead({ furniture: "done", resultHref: "/try/abc/open" }), at(12)).result).toBeNull();
    expect(progressView(ready(), at(30)).result).toBeNull();
  });
  it("чужой или опасный адрес не берём: только путь внутри кабинета (с «/»)", () => {
    for (const href of ["https://evil.example/x", "javascript:alert(1)", "//evil.example", "/\\evil.example", "", "   ", "try/abc"]) {
      expect(progressView(ready({ resultHref: href }), at(30)).result, href).toBeNull();
    }
  });
});

describe("«Тур обновлён» и переход к изменениям (TG 2000, §2.7)", () => {
  it("тур опубликован и обновлён — «Тур обновлён …» и «Посмотреть изменения» по ссылке", () => {
    const v = progressView(ready({ tourUpdatedAt: iso(120), changesHref: "/lk/plans/abc/history" }), at(200));
    expect(v.updated).toMatch(/^Тур обновлён 1 янв, \d\d:\d\d$/);
    expect(v.changes).toEqual({ href: "/lk/plans/abc/history", label: "Посмотреть изменения" });
  });
  it("без даты обновления — нет ни состояния, ни ссылки (даже если ссылка дана)", () => {
    const v = progressView(ready({ changesHref: "/lk/plans/abc/history" }), at(200));
    expect([v.updated, v.changes]).toEqual([null, null]);
  });
  it("тур ещё не опубликован — обновлять нечего: состояния нет", () => {
    const v = progressView(afterRead({ furniture: "done", tourUpdatedAt: iso(120), changesHref: "/lk/plans/abc/history" }), at(200));
    expect([v.updated, v.changes]).toEqual([null, null]);
  });
  it("дата обновления не дата — состояния нет; ссылка изменений на чужой адрес — не берём, а состояние остаётся", () => {
    expect(progressView(ready({ tourUpdatedAt: "вчера" }), at(200)).updated).toBeNull();
    const v = progressView(ready({ tourUpdatedAt: iso(120), changesHref: "https://evil.example" }), at(200));
    expect(v.updated).not.toBeNull();
    expect(v.changes).toBeNull();
  });
  it("обновлённый тур всё равно «Готово» и ссылка на результат остаётся рядом с изменениями", () => {
    const v = progressView(ready({ tourUpdatedAt: iso(120), resultHref: "/try/abc/open", changesHref: "/lk/plans/abc/history" }), at(200));
    expect([v.headline, v.result?.href, v.changes?.href]).toEqual(["Готово", "/try/abc/open", "/lk/plans/abc/history"]);
  });
});

describe("как выглядит на экране (статическая разметка)", () => {
  const html = (p: PlanPipeline, min: number): string => renderToStaticMarkup(createElement(PlanProgress, { pipeline: p, now: at(min) }));
  it("задержка — отдельной строкой role=status, этапы списком, текущий помечен aria-current", () => {
    const h = html(reading(), 12);
    expect(h).toContain('data-testid="plan-progress-delay"');
    expect(h).toContain('role="status"');
    expect(h).toContain("Задерживается: уже 11 мин");
    expect(h).toContain('aria-current="step"');
    expect((h.match(/<li /g) ?? []).length).toBe(7);                  // семь этапов общего порядка
    expect(h).toContain('data-stage="reading"');
  });
  it("без задержки строки нет; у готового — ссылки результата и изменений, комнаты и «Тур обновлён»", () => {
    expect(html(reading(), 3)).not.toContain("plan-progress-delay");
    const h = html(ready({ rooms: { ready: 3, total: 3 }, tourUpdatedAt: iso(120), resultHref: "/try/abc/open", changesHref: "/lk/plans/abc/history" }), 200);
    expect(h).toContain('href="/try/abc/open"');
    expect(h).toContain('href="/lk/plans/abc/history"');
    expect(h).toContain("Готово комнат: 3 из 3");
    expect(h).toContain("Тур обновлён");
    expect(h).toContain('data-outcome="done"');
  });
  it("пропущенные этапы (без мебели и фото) отмечены «—» и data-state=skipped, а не «ждёт»", () => {
    const h = html(ready({ furniture: "none", photos: "none" }), 30);
    expect((h.match(/data-state="skipped"/g) ?? []).length).toBe(2);
  });
  it("список этапов без номеров наружу: у ol есть важный !list-none и нет list-inside/list-decimal (на странице номера 1. 2. 3. торчали за край и слипались с текстом, Z4170 круг 2)", () => {
    const ol = /<ol\b[^>]*>/.exec(html(reading(), 3))?.[0] ?? "";
    expect(ol, "список этапов должен быть в разметке").not.toBe("");
    const classes = (/class="([^"]*)"/.exec(ol)?.[1] ?? "").split(/\s+/);
    // в app/globals.css правило «ol { list-style: decimal }» стоит ВНЕ слоёв и перебивает обычный list-none из слоя utilities: нужен «важный» list-none (!list-none)
    expect(readFileSync("app/globals.css", "utf8")).toMatch(/^ol \{ list-style: decimal; \}/m);
    expect(classes.some((c) => c === "!list-none" || c === "list-none!"), "list-none должен быть важным, иначе его перебивает ol в globals.css").toBe(true);
    expect(classes.filter((c) => /^list-(inside|outside|decimal|disc)$/.test(c))).toEqual([]);
    // галочки ✓ ● ○ — состояние этапа, они есть в каждой строке: номер им не нужен
    expect((html(reading(), 3).match(/aria-hidden="true">[✓●○—] </g) ?? []).length).toBe(7);
  });
  it("у списка этапов есть название для чтения с экрана: «Этапы задания» — именно на ol, а не где-то в блоке", () => {
    expect(html(reading(), 3)).toMatch(/<ol\b[^>]*aria-label="Этапы задания"/);
  });
});

describe("кабинет только показывает: в PlansView — оба места, команд нет", () => {
  const view = readFileSync("components/lk/PlansView.tsx", "utf8");
  const comp = readFileSync("components/lk/PlanProgress.tsx", "utf8");
  it("ход задания показан и в таблице (ПК), и в карточке (телефон), с одним и тем же «сейчас»", () => {
    expect((view.match(/<PlanProgress pipeline=\{p\.pipeline\} now=\{now\} \/>/g) ?? []).length).toBe(2);
    expect(view).toMatch(/pipeline\?: PlanPipeline \| null/);
    expect(view).toMatch(/dependencies=\{\[[^\]]*\bnow\b[^\]]*\]\}/);      // таблица перерисуется, когда время идёт
  });
  it("«сейчас» обновляется раз в минуту (60 000 мс) и таймер снимается при уходе со страницы", () => {
    const m = /setInterval\(\(\) => setNow\(new Date\(\)\), ([0-9_]+)\)/.exec(view);
    expect(m, "в PlansView должен быть setInterval, который обновляет «сейчас»").not.toBeNull();
    expect(Number(m![1]!.replace(/_/g, ""))).toBe(60000);
    expect(view).toMatch(/return \(\) => clearInterval\(t\)/);
  });
  it("прежнее на месте: статус-плашка, ссылка покупателя, «Чертёж», «Редактор», «Изменить», «Продлить», «Снять», «Загрузить планировку»", () => {
    for (const s of ["<Pill color={COLOR[p.status]}>{STATUS_LABEL[p.status]}</Pill>", "Ссылка покупателя", ">Чертёж<", ">Редактор<", ">Изменить<", ">Продлить<", ">Снять<", "Загрузить планировку", "Снять публикацию", "Продлить тур на 365 дней"]) expect(view, s).toContain(s);
  });
  it("в PlanProgress нет запросов и кнопок-команд: только показ и ссылки", () => {
    expect(comp).not.toMatch(/fetch\(|method:|onPress|onClick|<button/);
  });
});
