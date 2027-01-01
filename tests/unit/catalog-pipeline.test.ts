// План Астры №1001 (Z4070): единые названия этапов, причин, номеров товара, фида и запуска — contracts/catalog-pipeline.ts.
// Ожидания — литералы из макета, справочника причин и схем `contracts/magaziny.ts`; не выводятся из проверяемого кода.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { STADII, stadiyaStatus } from "@/contracts/magaziny";
import {
  BINDING_REASON_CODES,
  BINDING_REASON_FORMS,
  LEDGER_REASON_CODES,
  LEDGER_STAGE_MAX,
  LEDGER_STAGE_MIN,
  PIPELINE_STAGES,
  STAGE_STATUS_TITLES,
  STAGE_TITLES,
  feedId,
  isStageBefore,
  ledgerStage,
  makeProductId,
  nextStage,
  parseFeedId,
  parseProductId,
  parseReasonCode,
  previousStage,
  productId,
  runSeq,
  siteBlockedCodes,
  stageNumber,
  stageStatus,
} from "@/contracts/catalog-pipeline";
import { frazaPrichiny, frazaVedomosti } from "@/lib/admin/magaziny/prichiny";

describe("этапы пути в 3D", () => {
  it("пять этапов по порядку конвейера, те же, что в карточке товара", () => {
    expect([...PIPELINE_STAGES]).toEqual(["vybor", "zagruzka", "gabarity", "stili", "model"]);
    expect([...PIPELINE_STAGES]).toEqual([...STADII]);
  });

  it("подписи этапов и состояний — как в макете", () => {
    expect(PIPELINE_STAGES.map((s) => STAGE_TITLES[s])).toEqual(["Выбор", "Загрузка", "Габариты", "Стили", "Модель"]);
    expect(STAGE_STATUS_TITLES).toEqual({ ok: "прошёл", net: "не прошёл", zhdet: "в работе", ne_doshel: "не дошёл", ne_nuzhno: "не нужна" });
    expect(stageStatus.options.slice().sort()).toEqual(Object.keys(STAGE_STATUS_TITLES).sort());
    expect(stageStatus).toBe(stadiyaStatus);
  });

  it("номер этапа с единицы", () => {
    expect(PIPELINE_STAGES.map(stageNumber)).toEqual([1, 2, 3, 4, 5]);
  });

  it("следующий и предыдущий: у краёв пути — null", () => {
    expect(nextStage("vybor")).toBe("zagruzka");
    expect(nextStage("gabarity")).toBe("stili");
    expect(nextStage("stili")).toBe("model");
    expect(nextStage("model")).toBeNull();
    expect(previousStage("vybor")).toBeNull();
    expect(previousStage("zagruzka")).toBe("vybor");
    expect(previousStage("model")).toBe("stili");
  });

  it("«раньше»: строго, сам с собой — нет", () => {
    expect(isStageBefore("vybor", "model")).toBe(true);
    expect(isStageBefore("gabarity", "stili")).toBe(true);
    expect(isStageBefore("stili", "gabarity")).toBe(false);
    expect(isStageBefore("stili", "stili")).toBe(false);
  });

  it("этап ведомости — целое от 1 до 10", () => {
    expect([LEDGER_STAGE_MIN, LEDGER_STAGE_MAX]).toEqual([1, 10]);
    for (const ok of [1, 5, 10]) expect(ledgerStage.safeParse(ok).success).toBe(true);
    for (const bad of [0, 11, -1, 2.5, "3", null, Number.NaN]) expect(ledgerStage.safeParse(bad).success).toBe(false);
  });
});

describe("причины", () => {
  it("каждый код ведомости из контракта знает справочник: фраза не «причина: <код>»", () => {
    expect(LEDGER_REASON_CODES.length).toBe(31);
    for (const k of LEDGER_REASON_CODES) expect(frazaVedomosti(k), k).not.toBe(`причина: ${k}`);
  });

  it("и обратно: справочник не знает кодов ведомости и привязки, которых нет в контракте", () => {
    const src = readFileSync(resolve(__dirname, "../../lib/admin/magaziny/prichiny.ts"), "utf8");
    const ledgerBlock = src.slice(src.indexOf("const VEDOMOST"), src.indexOf("export const frazaVedomosti"));
    const ledgerKeys = [...ledgerBlock.matchAll(/^\s{2}([a-z_]+): "/gm)].map((m) => m[1]);
    expect([...ledgerKeys].sort()).toEqual([...LEDGER_REASON_CODES].sort());
    const rulesBlock = src.slice(src.indexOf("export const PRICHINY"), src.indexOf("/** Коды этапов ведомости"));
    const bindingKeys = new Set([...rulesBlock.matchAll(/"(?:rep:)?([a-z_]+)"/g)].map((m) => m[1]));
    expect([...bindingKeys].sort()).toEqual([...BINDING_REASON_CODES].sort());
  });

  it("коды ведомости без повторов", () => {
    expect(new Set(LEDGER_REASON_CODES).size).toBe(LEDGER_REASON_CODES.length);
  });

  it("каждый код привязки из контракта знает справочник именно в своём виде (как есть / rep: / оба)", () => {
    expect(BINDING_REASON_CODES.length).toBe(11);
    for (const k of BINDING_REASON_CODES) {
      const form = BINDING_REASON_FORMS[k];
      const plain = frazaPrichiny(k) !== `причина: ${k}`;
      const rep = frazaPrichiny(`rep:${k}`) !== `причина: rep:${k}`;
      expect({ k, plain, rep }, k).toEqual({ k, plain: form !== "rep", rep: form !== "plain" });
    }
  });

  it("разбор: код ведомости, привязки, с приставкой и хвостом", () => {
    expect(parseReasonCode("stock_out")).toEqual({ raw: "stock_out", base: "stock_out", report: false, detail: null, kind: "ledger" });
    expect(parseReasonCode("catalog_dims_missing")).toEqual({ raw: "catalog_dims_missing", base: "catalog_dims_missing", report: false, detail: null, kind: "binding" });
    expect(parseReasonCode("rep:mesh_quarantine")).toEqual({ raw: "rep:mesh_quarantine", base: "mesh_quarantine", report: true, detail: null, kind: "binding" });
    expect(parseReasonCode("family_colour_mismatch:beige")).toEqual({ raw: "family_colour_mismatch:beige", base: "family_colour_mismatch", report: false, detail: "beige", kind: "binding" });
  });

  it("хвост — всё после ПЕРВОГО «:» (в хвосте могут быть свои двоеточия)", () => {
    expect(parseReasonCode("family_colour_mismatch:a:b")).toMatchObject({ base: "family_colour_mismatch", detail: "a:b", kind: "binding" });
    expect(parseReasonCode("rep:mesh_quarantine:x:y:z")).toMatchObject({ base: "mesh_quarantine", detail: "x:y:z", report: true, kind: "binding" });
    expect(siteBlockedCodes('site_blocked:["a:b", "c"]')).toEqual(["a:b", "c"]);
    expect(parseReasonCode("stock_out:")).toMatchObject({ base: "stock_out", detail: "", kind: "ledger" });
  });

  it("приставка rep: — только там, где справочник её знает", () => {
    expect(parseReasonCode("rep:owner_verdict").kind).toBe("binding");
    expect(parseReasonCode("owner_verdict").kind).toBe("unknown");
    expect(parseReasonCode("revision_owner_reject").kind).toBe("unknown");
    expect(parseReasonCode("rep:revision_owner_reject").kind).toBe("binding");
    expect(parseReasonCode("rep:catalog_dims_missing").kind).toBe("unknown");
    expect(parseReasonCode("rep:stock_out").kind).toBe("unknown");
  });

  it("неизвестный код не прячется", () => {
    expect(parseReasonCode("  что_то_новое:x ")).toEqual({ raw: "что_то_новое:x", base: "что_то_новое", report: false, detail: "x", kind: "unknown" });
    expect(parseReasonCode("").kind).toBe("unknown");
    expect(parseReasonCode("constructor").kind).toBe("unknown");
    expect(parseReasonCode("toString").kind).toBe("unknown");
  });

  it("site_blocked: составной код со списком; другой код — не он", () => {
    expect(parseReasonCode('site_blocked:["a", "b"]')).toEqual({ raw: 'site_blocked:["a", "b"]', base: "site_blocked", report: false, detail: '["a", "b"]', kind: "site_blocked" });
    expect(siteBlockedCodes('site_blocked:["a", "b"]')).toEqual(["a", "b"]);
    expect(siteBlockedCodes("site_blocked:[]")).toEqual([]);
    expect(siteBlockedCodes("site_blocked")).toBeNull();
    expect(siteBlockedCodes("site_blocked:[1]")).toBeNull();
    expect(siteBlockedCodes("site_blocked:{}")).toBeNull();
    expect(siteBlockedCodes("site_blocked:[")).toBeNull();
    expect(siteBlockedCodes("rep:site_blocked:[]")).toBeNull();
    expect(siteBlockedCodes('stock_out:["a"]')).toBeNull();
  });
});

describe("номера товара, фида и запуска", () => {
  it("номер товара: <mid>_<внешний номер>", () => {
    for (const ok of ["1_abc", "12_3456", "7_a_b", "3_1-2.3"]) expect(productId.safeParse(ok).success, ok).toBe(true);
    for (const bad of ["", "abc", "0_a", "01_a", "-1_a", "1_", "_a", "1a", "1_a b", "1_a/b", " 1_a", "1.5_a", "a_1"]) expect(productId.safeParse(bad).success, bad).toBe(false);
  });

  it("разбор по первому «_»: внешний номер может содержать «_»", () => {
    expect(parseProductId("12_3456")).toEqual({ mid: 12, externalId: "3456" });
    expect(parseProductId("7_a_b_c")).toEqual({ mid: 7, externalId: "a_b_c" });
    expect(parseProductId("0_a")).toBeNull();
    expect(parseProductId("x")).toBeNull();
  });

  it("сборка и разбор обратимы; негодное — ошибка", () => {
    expect(makeProductId(12, "3456")).toBe("12_3456");
    expect(parseProductId(makeProductId(5, "x_y"))).toEqual({ mid: 5, externalId: "x_y" });
    expect(() => makeProductId(0, "a")).toThrow("mid:");
    expect(() => makeProductId(-3, "a")).toThrow("mid:");
    expect(() => makeProductId(1.5, "a")).toThrow("mid:");
    expect(() => makeProductId(Number.NaN, "a")).toThrow("mid:");
    expect(() => makeProductId(1, "")).toThrow("externalId:");
    expect(() => makeProductId(1, "a b")).toThrow("externalId:");
    expect(() => makeProductId(1, "a/b")).toThrow("externalId:");
  });

  it("номер фида: <mid>-<номер>", () => {
    for (const ok of ["1-1", "12-3", "100-20"]) expect(feedId.safeParse(ok).success, ok).toBe(true);
    for (const bad of ["", "1", "1-", "-1", "0-1", "1-0", "01-1", "1-01", "1_1", "1-1-1", "a-1", "1-a", " 1-1"]) expect(feedId.safeParse(bad).success, bad).toBe(false);
    expect(parseFeedId("12-3")).toEqual({ mid: 12, n: 3 });
    expect(parseFeedId("5-1")).toEqual({ mid: 5, n: 1 });
    expect(parseFeedId("5_1")).toBeNull();
  });

  it("номер запуска: целое больше нуля", () => {
    for (const ok of [1, 741, 2_000_000]) expect(runSeq.safeParse(ok).success, String(ok)).toBe(true);
    for (const bad of [0, -1, 1.5, "7", null, Number.NaN, Number.POSITIVE_INFINITY]) expect(runSeq.safeParse(bad).success, String(bad)).toBe(false);
  });
});
