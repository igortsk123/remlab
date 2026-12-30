// Z177-n56 цикл 2 (приёмка a1, 29.12): вкладки «Доступ», «API», «Договор» страницы партнёра — тест ОТРИСОВКИ (не текста исходника):
// сотрудники с телефоном маской и «Выдать код», пределы числами, сканы со ссылкой, и честные «скоро / появится позже» вместо пропуска (владелец TG 735).
import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

import { ApiPanel, DogovorPanel, DostupPanel } from "@/components/lk/PartnerPanels";
import type { AccessStaff } from "@/lib/admin/login-access";
import type { PredelyInfo } from "@/lib/admin/predely";
import type { FajlItem } from "@/lib/partner/dogovor-repo";

const noop = () => undefined;
const text = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

const staff: AccessStaff[] = [
  { id: 1, name: "Ирина К.", phone: "+7 999 123-45-67", role: "admin", roleLabel: "Администратор", active: true, tgBound: true, hasCode: true, codeAt: "2026-12-20T10:00:00Z" },
  { id: 2, name: "Павел М.", phone: "+7 999 765-11-02", role: "accountant", roleLabel: "Бухгалтер", active: true, tgBound: false, hasCode: false, codeAt: null },
];

describe("вкладка «Доступ»", () => {
  const html = renderToStaticMarkup(createElement(DostupPanel, { phone: "+7 999 123-45-67", hasCode: true, tgBound: true, staff, onIssue: noop }));
  const t = text(html);
  it("администратор и таблица сотрудников: имя, роль, телефон маской, код с датой", () => {
    for (const s of ["Администратор", "Сотрудники", "Ирина К.", "Павел М.", "Бухгалтер", "+7 9•• •••-45-67", "+7 9•• •••-11-02", "выдан 20 дек", "есть · 20 дек"]) expect(t).toContain(s);
  });
  it("полного номера на странице нет", () => {
    expect(html).not.toContain("123-45-67");
    expect(html).not.toContain("765-11-02");
  });
  it("«Выдать код» / «Новый код» у каждого сотрудника, «Вход» — честное «нет данных»", () => {
    expect(t).toContain("Новый код");
    expect(t.match(/Выдать код/g)?.length).toBeGreaterThanOrEqual(2);   // администратор + сотрудник без кода (ПК и телефон)
    expect(t).toContain("нет данных");
  });
  it("не загрузилось — сообщение, а не пустота", () => {
    expect(text(renderToStaticMarkup(createElement(DostupPanel, { phone: null, hasCode: false, tgBound: false, staff: null, onIssue: noop })))).toContain("Список сотрудников не загрузился");
  });
});

describe("вкладка «Подключение сайта» (адрес ?tab=api)", () => {
  const predely: PredelyInfo = { ok: true, own: { concurrent: 40, keys: null, rate10: 300 }, now: { concurrent: 40, keys: 5, rate10: 300 }, defaults: { concurrent: 10, keys: 5, rate10: null }, activeKeys: 2, testKeysInLive: 0 };
  const t = text(renderToStaticMarkup(createElement(ApiPanel, { predely, onEdit: noop })));
  it("заголовок «Подключение сайта» и строка «зачем» под ним (владелец TG 870)", () => {
    expect(t).toContain("Подключение сайта");
    expect(t).toContain("почему у партнёра не уходят планировки");
  });
  it("пределы — числами, «по умолчанию» где своего нет", () => {
    for (const s of ["Загрузок сразу", "40", "Ключей", "5 · по умолчанию", "Запросов за 10 мин", "300", "Действующих ключей", "2 из 5"]) expect(t).toContain(s);
  });
  it("ключи и сообщения о готовности — блоки «скоро · будет», не пропуск", () => {
    expect(t.match(/скоро/g)?.length).toBe(2);
    expect(t).toContain("Сообщения о готовности");
    expect(t).not.toMatch(/направление|заданием|Будет:/);   // слова разработчика владельцу не показываем (c5 (г))
  });
  it("пределы не загрузились — сообщение", () => {
    expect(text(renderToStaticMarkup(createElement(ApiPanel, { predely: null, onEdit: noop })))).toContain("Пределы не загрузились");
  });
});

describe("вкладка «Договор»", () => {
  const faily: FajlItem[] = [{
    id: 7, name: "dogovor-12-2026.pdf", mime: "application/pdf", size: 1000, uploadedAt: "2026-12-02T09:00:00Z", status: "predlozheno", fileRemoved: false, error: null, costUsd: null, podpisan: "da",
    stroki: [{ pole: "nomer", label: "Номер договора", bylo: "12/2026", stanet: "12/2026", status: "sovpalo", problema: null, evidence: null, stranica: 1, uverennost: "vysokaya", galochka: false }],
    predupr: null, appliedAt: null, appliedFields: null,
  } as FajlItem];
  const tekushchee = { nomer: "12/2026", data: "2026-12-01", nazvanie: "ООО «Лофт»", inn: "7701234512", kpp: "770101001", ogrn: null, adres: null, podpisant: null };
  const html = renderToStaticMarkup(createElement(DogovorPanel, { partnerId: "p-1", tekushchee, faily, fallback: { no: "", date: "" }, onEdit: noop }));
  const t = text(html);
  it("поля карточки: номер, дата «1 дек 2026», организация, ИНН, КПП; пустое — «—»", () => {
    for (const s of ["12/2026", "1 дек 2026", "ООО «Лофт»", "7701234512", "770101001", "ОГРН"]) expect(t).toContain(s);
  });
  it("ЭДО и цена — «появится позже», а не пропуск", () => {
    expect(t).toContain("ЭДО");
    expect(t).toContain("Цена (ступень)");
    expect(t.match(/появится позже/g)?.length).toBe(2);
    expect(t).not.toMatch(/нет в базе · будет|направление/);
  });
  it("скан — ссылкой на файл, кнопка «Загрузить скан», строка сверки", () => {
    expect(html).toContain('href="/api/admin/partners/p-1/dogovor/7"');
    expect(t).toContain("dogovor-12-2026.pdf");
    expect(t).toContain("Загрузить скан");
    expect(t).toContain("совпало: номер договора · подпись: есть");
  });
  it("скана нет — подсказка, зачем загружать", () => {
    expect(text(renderToStaticMarkup(createElement(DogovorPanel, { partnerId: "p-1", tekushchee, faily: [], fallback: { no: "", date: "" }, onEdit: noop })))).toContain("Скана нет");
  });
});
