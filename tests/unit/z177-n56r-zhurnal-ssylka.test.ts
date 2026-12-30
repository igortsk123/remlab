// Z177-n56р: журнал партнёра — строка «Просмотр» ведёт на карточку загрузки /admin/uploads/<номер задания целиком>.
import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { dbAction } from "@/lib/admin/card-view";
import { zadanieOf } from "@/lib/admin/zhurnal-partnera";

(globalThis as { React?: unknown }).React = React;
const { ZhurnalSpisok, kartochkaHref } = await import("@/components/lk/PartnerZhurnal");
type Otvet = Parameters<typeof ZhurnalSpisok>[0]["data"];
const noop = () => {};
const JOB = "5yTOqfAbCdEf-123";

describe("журнал партнёра: «Просмотр» → карточка загрузки", () => {
  it("номер задания целиком — только у просмотра одной загрузки; у выгрузки и настроек нет", () => {
    expect(zadanieOf(dbAction("open"), { job: JOB, ip: "1.2.3.4" })).toBe(JOB);
    expect(zadanieOf(dbAction("copy_buyer"), { job: JOB })).toBe(JOB);
    expect(zadanieOf(dbAction("export"), { rows: 12 })).toBeNull();
    expect(zadanieOf(dbAction("open"), { ip: "1.2.3.4" })).toBeNull();
    expect(zadanieOf("partner.invoice", { job: JOB })).toBeNull();
  });

  it("адрес карточки — /admin/uploads/<номер>, номер кодируется", () => {
    expect(kartochkaHref(JOB)).toBe(`/admin/uploads/${JOB}`);
    expect(kartochkaHref("a b/c")).toBe("/admin/uploads/a%20b%2Fc");
  });

  it("в таблице и в карточке телефона «Подробно» у просмотра — ссылка на карточку (≥44 на телефоне), у прочих — текст", () => {
    const data: Otvet = {
      items: [
        { id: 2, kogda: "2026-12-29T16:00:00Z", kto: "админ", chto: "Просмотр", vid: "prosmotry", podrobno: "5yTOqf", zadanie: JOB },
        { id: 1, kogda: "2026-12-29T15:00:00Z", kto: "админ", chto: "Счёт", vid: "nastrojki", podrobno: "1834 · 6", zadanie: null },
      ],
      total: 2, page: 1, pages: 1,
    };
    const html = renderToStaticMarkup(createElement(ZhurnalSpisok, { data, vid: "vse", onVid: noop, onPage: noop })).replaceAll("&amp;", "&");
    const a = [...html.matchAll(/<a [^>]*href="\/admin\/uploads\/([^"]+)"[^>]*>([^<]*)<\/a>/g)];
    expect(a.length).toBe(2);   // таблица (ПК) + карточка (телефон)
    for (const m of a) {
      expect(m[1]).toBe(JOB);
      expect(m[2]).toBe("5yTOqf");
      expect(m[0]).toContain("max-sm:[:root:has([data-celi44])_&]:min-h-11");
    }
    expect(html).toContain("1834 · 6");
    expect(html).not.toMatch(/<a [^>]*>1834/);
  });

  it("ручка журнала отдаёт zadanie в каждой строке тем же разбором detail", () => {
    const src = readFileSync("lib/admin/zhurnal-partnera.ts", "utf8");
    expect(src).toMatch(/zadanie: zadanieOf\(x\.action, d\),/);
    expect(src).toMatch(/podrobno: podrobnoOf\(x\.action, d\),/);
  });
});
