import { describe, expect, it } from "vitest";

import { AKT_EN, AKT_RU, AKT_SPORNOE, type AktKlyuch } from "@/lib/lk/en/akt";

// Z3169 (план Астры § 5.6): EN-словарь экрана akt — у каждой русской надписи есть английская пара, без кириллицы, без пустых, с теми же {подстановками}.
const ru = AKT_RU as Record<string, string>;
const en = AKT_EN as Record<string, string>;
const podstanovki = (s: string) => [...new Set(s.match(/\{\w+\}/g) ?? [])].sort();

describe("EN-словарь экрана akt", () => {
  it("словарь не пуст: оба экрана (отчёт и акт), статусы, ошибки, подсказки", () => {
    expect(Object.keys(ru).length).toBeGreaterThanOrEqual(60);
    for (const k of ["otchet.zagolovok", "akt.zagolovok", "status.idyot", "oshibka.daty", "podskazka.aria", "dostup.net"]) expect(ru[k], k).toBeTruthy();
  });

  it("каждый ключ русского словаря есть в английском, и лишних ключей в английском нет", () => {
    const netVEn = Object.keys(ru).filter((k) => !(k in en));
    const lishnie = Object.keys(en).filter((k) => !(k in ru));
    expect(netVEn, "ключи без английской строки").toEqual([]);
    expect(lishnie, "английские ключи без русской строки").toEqual([]);
  });

  it("нет пустых строк и строк из одних пробелов ни в русском, ни в английском", () => {
    for (const [k, v] of Object.entries(ru)) expect(v.trim(), `RU ${k}`).not.toBe("");
    for (const [k, v] of Object.entries(en)) expect(v.trim(), `EN ${k}`).not.toBe("");
  });

  it("в английских строках нет кириллицы", () => {
    const s_kirillicej = Object.entries(en).filter(([, v]) => /[\u0400-\u04FF]/.test(v)).map(([k, v]) => `${k}: ${v}`);
    expect(s_kirillicej).toEqual([]);
  });

  it("подстановки {…} в паре RU↔EN одинаковые", () => {
    for (const [k, v] of Object.entries(ru)) expect(podstanovki(en[k] ?? ""), k).toEqual(podstanovki(v));
  });

  it("спорные слова отмечены только у существующих ключей и с пояснением", () => {
    const spornoe = Object.entries(AKT_SPORNOE) as [AktKlyuch, string][];
    expect(spornoe.length).toBeGreaterThan(0);
    for (const [k, v] of spornoe) {
      expect(k in ru, `спорный ключ ${k} есть в словаре`).toBe(true);
      expect(v.trim(), `пояснение у ${k}`).not.toBe("");
    }
  });
});
