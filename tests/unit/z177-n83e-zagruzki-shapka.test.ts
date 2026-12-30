// Z177-n83е: «Все загрузки» — находки c5 на c5f: (1) поиск «Номер или адрес» виден целиком, (2) «Выгрузить в Excel» — одна кнопка на экран. Тест читает исходник.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const src = readFileSync(path.resolve(__dirname, "../../components/lk/UploadsView.tsx"), "utf8");

describe("Z177-n83е: шапка «Всех загрузок»", () => {
  it("«Выгрузить в Excel» — две кнопки в разметке, но не на одном экране: сверху с md, внизу только на телефоне (md:hidden)", () => {
    const buttons = [...src.matchAll(/<Button[^>]*href=\{exportHref\}[^>]*>/g)].map((m) => m[0]);
    expect(buttons).toHaveLength(2);
    const top = buttons.filter((b) => /\bhidden md:inline-flex\b/.test(b));
    const bottom = buttons.filter((b) => /\bmd:hidden\b/.test(b));
    expect(top).toHaveLength(1);
    expect(bottom).toHaveLength(1);
    expect(src.match(/Выгрузить в Excel\n/g)?.length).toBe(2);
  });
  it("поле поиска — не уже 240 px с md (подпись «Номер или адрес» целиком), на телефоне — во всю ширину", () => {
    const m = src.match(/<div className="([^"]*)"><Input[^>]*placeholder="Номер или адрес"/);
    expect(m, "поле поиска не найдено").not.toBeNull();
    const w = Number(m?.[1]?.match(/md:w-\[(\d+)px\]/)?.[1]);
    expect(w).toBeGreaterThanOrEqual(240);
    expect(m?.[1]).not.toMatch(/(^|\s)w-\[/);   // без фиксированной ширины на телефоне
  });
});
