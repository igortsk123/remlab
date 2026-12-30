import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DEFAULT_QUERY, ORIGIN_LABEL, READ_FILTER_LABEL, isFiltered, parseQuery, readCell, toParams } from "@/lib/admin/uploads-view";
import { isOwnerActor, ownerPhones } from "@/lib/admin/owner";
import { OriginCell, ReadCell } from "@/components/lk/UploadsView";
import type { UploadItem } from "@/lib/admin/uploads";

(globalThis as { React?: unknown }).React = React;   // JSX компонента без явного импорта React (как в lk-d1-krug3.test.ts)

// Z177-n78/n82/n83: вид колонки «Наш канал» (чистые части, без базы) и право владельца.
const view = (o: Partial<UploadItem>): UploadItem => ({ id: "x", channel: "api", keyId: "APId123456", ...o }) as UploadItem;

describe("readCell — подписи «Наш канал»", () => {
  it("подписка (с учёткой или без), API с суммой и без, запись, кэш, не записано", () => {
    expect(readCell("subscription", null, 0, ["alg"]).label).toBe("Подписка · учётка alg");
    expect(readCell("subscription", null, 0, ["alg", "com"]).label).toBe("Подписка · учётка alg, com");
    expect(readCell("subscription", null, 0).label).toBe("Подписка");
    expect(readCell("api", 0.12, 1)).toMatchObject({ kind: "api", label: "API · 0,12 долл." });
    expect(readCell("api", null, 0).label).toBe("API");
    expect(readCell("api_home_down", 0.2, 0).hint).toContain("Дом не отвечал");
    expect(readCell("subscription", 0.1, 1, ["pak"])).toMatchObject({ kind: "mixed", label: "Подписка · учётка pak + API · 0,10 долл." });
    expect(readCell("record", null, 0).label).toBe("Запись");
    expect(readCell("cache", null, 0).label).toBe("Кэш");
    expect(readCell(null, null, 0)).toMatchObject({ kind: "unknown", label: "не записано" });
  });
  it("фильтр читается из адреса и пишется обратно; «любой» не считается фильтром", () => {
    expect(parseQuery(new URLSearchParams("read=api")).read).toBe("api");
    expect(parseQuery(new URLSearchParams("read=мусор")).read).toBe("all");
    expect(toParams({ ...DEFAULT_QUERY, read: "subscription" }, false).get("read")).toBe("subscription");
    expect(isFiltered({ ...DEFAULT_QUERY })).toBe(false);
    expect(isFiltered({ ...DEFAULT_QUERY, read: "record" })).toBe(true);
    expect(Object.values(READ_FILTER_LABEL)).toEqual(["Любой наш канал", "Подписка", "API", "Запись или кэш"]);
  });
});

describe("колонки «Откуда» и «Наш канал»", () => {
  it("«Откуда» — название; хвост ключа API не в тексте, а в подсказке", () => {
    const html = renderToStaticMarkup(createElement(OriginCell, { u: view({}) }));
    expect(html).toContain("API-ключ партнёра");
    expect(html).toContain('title="ID ключа API: APId123456"');
    expect(html.replace(/title="[^"]*"/, "")).not.toContain("APId");
    expect(ORIGIN_LABEL.try).toBe("Сайт");
    expect(renderToStaticMarkup(createElement(OriginCell, { u: view({ channel: "try", keyId: null }) }))).toContain("Сайт");
  });
  it("«Наш канал» — пилюля и сумма рядом, подсказка словами", () => {
    const c = readCell("api", 0.12, 1);
    const html = renderToStaticMarkup(createElement(ReadCell, { u: view({ readLabel: c.label, readHint: c.hint, readKind: c.kind }) }));
    expect(html).toContain("API");
    expect(html).toContain("0,12 долл.");
    expect(html).toContain("Подписки не хватило");
  });
  it("в таблице и карточке телефона колонка и фильтр рисуются только владельцу; ключа в таблице нет", () => {
    const src = readFileSync("components/lk/UploadsView.tsx", "utf8");
    expect(src).toMatch(/data\.owner \? <Table\.Head id="read" label="Наш канал"/);
    expect(src).toMatch(/data\.owner \? <Table\.Cell[^>]*><ReadCell u=\{u\} \/>/);
    expect(src).toMatch(/data\.owner && <Row k="Наш канал"/);
    expect(src).toMatch(/\{data\.owner && <div[^>]*><NativeSelect[^>]*aria-label="Наш канал"/);
    expect(src).not.toContain('title="ID ключа API">{u.keyId}</span>');
  });
});

describe("кнопки «Адрес тура» и «Открыть тур» (Z177-n79, n81)", () => {
  const src = readFileSync("components/lk/UploadsView.tsx", "utf8");
  it("есть только у строк с адресом тура («Готово»); без ключа агента серой кнопки нет; на ПК и на телефоне; значки одного размера", () => {
    expect(src.match(/u\.tourUrl && \(/g)?.length).toBe(2);                         // таблица и карточка телефона
    expect(src).toContain("Скопировать адрес тура");
    expect(src).toContain("Открыть тур");
    expect(src).toMatch(/onPress=\{\(\) => copyTour\(u\)\}/);
    expect(src).toMatch(/window\.open\(tourOpenHref\(u\.id\), "_blank", "noopener"\)/);
    expect(src).toMatch(/href=\{tourOpenHref\(u\.id\)\} target="_blank" rel="noopener noreferrer"/);
    expect(src).not.toMatch(/isDisabled[^\n]*(Ссылки агента|адрес тура|Открыть тур)/);   // серых кнопок копирования без причины нет
    expect((src.match(/className=\{ACT_ICON\}/g) ?? []).length).toBeGreaterThanOrEqual(3);   // значки одного ряда — одного размера
    expect(src).toContain("Покупателю тур откроется после подтверждения планировки партнёром; вам — по кнопке");
  });
  it("ширина (М-3, a6 Д-1): таблица — только от 1536 px (карточка 1080 + боковая панель), ниже — карточки; панель фильтров всегда переносится, а не вылезает за карточку", () => {
    expect(src).toContain('<div className="hidden min-w-0 max-w-full 2xl:block">');
    expect(src).toContain('<div className="flex flex-col gap-4 2xl:hidden">');
    expect(src).not.toMatch(/\bxl:(?:block|hidden|flex-nowrap)/);
    expect(src).not.toContain("flex-nowrap");
    expect(src).toMatch(/md:py-4 md:flex-wrap`/);
  });
  it("адрес для копирования не содержит ключей: только хост сайта и путь", async () => {
    const { tourAddress } = await import("@/lib/admin/uploads-view");
    expect(tourAddress("https://rem-lab.online/", "AbCdEfGhIjKlMnOpQrStUv")).toBe("https://rem-lab.online/try/AbCdEfGhIjKlMnOpQrStUv/tour");
    expect(tourAddress("https://192.168.0.44:8443", "AbCdEfGhIjKlMnOpQrStUv")).toBe("https://192.168.0.44:8443/try/AbCdEfGhIjKlMnOpQrStUv/tour");
  });
});

describe("владелец (ADMIN_OWNER_PHONES)", () => {
  const env = { ADMIN_PHONES: "+7 900 111-22-33, +7 900 111-22-44", ADMIN_OWNER_PHONES: "+7 900 111-22-33" } as unknown as NodeJS.ProcessEnv;
  it("владелец — по маске телефона из входа; другой админ, вход без телефона, пусто — нет", () => {
    expect(isOwnerActor("+7 900 ***-**-33", env)).toBe(true);
    expect(isOwnerActor("+7 900 ***-**-44", env)).toBe(false);
    expect(isOwnerActor("вход без телефона (старая cookie)", env)).toBe(false);
    expect(isOwnerActor(null, env)).toBe(false);
    expect(isOwnerActor("+7 900 ***-**-33", { ...env, ADMIN_OWNER_PHONES: "" } as never)).toBe(false);
  });
  it("владелец, которого нет среди администраторов, не считается; одинаковая маска у двух админов — никто", () => {
    expect(ownerPhones({ ADMIN_PHONES: "+7 900 111-22-44", ADMIN_OWNER_PHONES: "+7 900 111-22-33" } as never).size).toBe(0);
    expect(isOwnerActor("+7 900 ***-**-33", { ADMIN_PHONES: "+7 900 111-22-33, +7 900 555-22-33", ADMIN_OWNER_PHONES: "+7 900 111-22-33" } as never)).toBe(false);
  });
});
