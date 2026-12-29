// Д1-мелочь (Pixel 7): ряд «RU/EN · Правка плана · Ссылка покупателю» в шторке телефона (`.yaz`) имел нулевые поля и упирался в края экрана.
// На телефоне (≤700px) у ряда те же боковые поля 14px, что у `.room` и `.flat`; на ПК правило не меняется. Боевой слой pokaz-sloy.json пересобран из pokaz.css.
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

const css = readFileSync("tools/etazhi-stranica/pokaz.css", "utf8");
const phone = (c: string) => c.slice(c.indexOf("@media (max-width:700px){"));
const RULE = /\.yaz\{order:3;padding-left:14px;padding-right:14px\}/;

describe("шторка телефона: поля у ряда RU/EN и кнопок агента", () => {
  it("в блоке телефона у .yaz боковые поля 14px, как у комнаты и плоской карточки", () => {
    expect(phone(css)).toMatch(RULE);
    expect(phone(css)).toMatch(/\.room\{order:1;padding:0 14px 8px\}/);
    expect(phone(css)).toMatch(/\.flat\{order:2;[^}]*padding:14px 14px 4px\}/);
  });
  it("общее правило ряда (ПК): боковые поля 14px, как у .room и .flat; перенос строк и центр сохранены", () => {
    expect(css).toContain(".yaz{display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:10px;padding:8px 14px 16px}");
    expect(css).not.toMatch(/\.yaz\{[^}]*padding:8px 0 16px/);
    expect(css.slice(0, css.indexOf("@media (max-width:700px){"))).not.toMatch(RULE);
  });
  it("боевой слой pokaz-sloy.json пересобран из этого css", () => {
    expect(SLOY.css).toBe(css);
    expect(phone(SLOY.css)).toMatch(RULE);
  });
});
