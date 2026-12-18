import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

// ТЁМНЫЙ ЭКРАН ТУРА ПОКУПАТЕЛЯ (владелец TG 7706, z47-001): ссылка ?quiz=1 открывалась на «Фото», у комнаты фото нет — рамка 3D скрыта
// (drawView: fr.hidden = foto && !fon), а опрос (класс .opros) прячет и подпись «нет фото» → сплошной тёмный фон.
const obol = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
const css = readFileSync("tools/etazhi-stranica/pokaz.css", "utf8");

describe("опрос и вкладка «Фото»", () => {
  it("ссылка с ?quiz открывается на «Интерьере»; без quiz по умолчанию «Фото» как было", () => {
    expect(obol).toContain("return VKLADKI.includes(v) ? v : q.has('quiz') ? 'interyer' : 'foto';");
  });

  it("открытый опрос на «Фото» переводит на «Интерьер» — рамка с опросом видна", () => {
    expect(obol).toMatch(/if \(e\.data\.open && S\.tab === 'foto'\) \{ S\.tab = 'interyer'; S\.shot = 0; S\.snova = true; draw\(\); \}/);
    expect(css + SLOY.css).toContain(".app.opros .view>:not(iframe){display:none!important}");   // причина: всё, кроме рамки, при опросе скрыто
  });

  it("первые данные: у комнаты нет фото — открываем «Интерьер» (боевой тур и показ); есть фото — «Фото» как было", () => {
    expect(obol).toContain("pervyj = !D;");
    expect(obol).toContain("(pervyj && S.tab === 'foto' && !fotos().length)");
    expect(obol).toContain("(S.tab === 'foto' && !fotos().length)) S.tab = 'interyer';");
    expect(obol).not.toMatch(/S\.tab = 'interyer'[^;]*\n[^\n]*fotos\(\)\.length\) S\.tab = 'foto'/);
  });

  it("боевой слой pokaz-sloy.json пересобран из этих файлов", () => {
    expect(SLOY.skript).toContain("q.has('quiz') ? 'interyer' : 'foto'");
    expect(SLOY.skript).toContain("pervyj && S.tab === 'foto' && !fotos().length");
    expect(SLOY.skript).toContain("e.data.open && S.tab === 'foto'");
  });
});
