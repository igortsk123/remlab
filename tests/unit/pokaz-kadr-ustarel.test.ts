import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

// Z87 (23.12, директор ❓8): после замены товара вкладка «Фото» всё ещё показывает старый снимок, а цена сверху уже новая — владелец видит рассогласование.
// Теперь над снимком плашка «Кадр снят до замены — сделать новое фото». Она ничего не заказывает (платное — только кнопкой 📷).
const obol = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
const telo = readFileSync("tools/etazhi-stranica/pokaz-telo.html", "utf8");
const i18n = JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-i18n.json", "utf8")) as Record<"ru" | "en", Record<string, string>>;

const telo_ustarel = (js: string) => js.slice(js.indexOf("function ustarelUi()"), js.indexOf("function snimokUi() { snimokUi1(); ustarelUi(); }"));

describe("плашка «Кадр снят до замены» на вкладке «Фото»", () => {
  it("показывается только на «Фото» со снимком, когда комнату меняли, и пока не занято статусом заказа", () => {
    const f = telo_ustarel(obol);
    expect(f).toContain("S.tab === 'foto' && fotos().length > 0 && !!menyali[r.id] && $('snimok').hidden");
    expect(f).toContain("b.hidden = !est");
  });

  it("обновляется при каждой перерисовке и при смене «меняли» (через snimokUi)", () => {
    expect(obol).toContain("function snimokUi() { snimokUi1(); ustarelUi(); }");
    expect(obol).toContain("const menyal = id => { if (!id || menyali[id]) return; menyali[id] = true; if (D) snimokUi(); };");   // замена товара → menyal → snimokUi
    expect(obol).toContain("S.zam[m.komnata + '|' + m.tip] = m; vStsenu(m); menyal(m.komnata);");                                  // замена — «меняли»
    expect(obol).toMatch(/function fotoGotovo\(id\) \{[^}]*delete menyali\[id\];[^}]*snimokUi\(\);/);                              // фото сделано — плашка уходит
  });

  it("ничего не заказывает: ни рендера, ни запроса, ни сообщения странице 3D о снимке", () => {
    const f = telo_ustarel(obol), h = obol.slice(obol.indexOf("$('ustarel').onclick"), obol.indexOf("\n", obol.indexOf("$('ustarel').onclick")));
    for (const s of ["fetch(", "zakazat(", "tell(", "vStsenu(", "type: 'snimok'", "type: 'foto'"]) { expect(f).not.toContain(s); expect(h).not.toContain(s); }
    expect(h).toContain("S.tab = 'interyer'");   // ведёт на «Интерьер», где стоит 📷
  });

  it("разметка и надписи RU/EN; боевой слой pokaz-sloy.json пересобран", () => {
    expect(telo).toMatch(/<button[^>]*id="ustarel"[^>]*hidden/);
    expect(i18n.ru.ustarel).toBe("Кадр снят до замены — сделать новое фото");
    expect(i18n.en.ustarel).toMatch(/before the swap/);
    expect(SLOY.skript).toContain("function ustarelUi()");
    expect(SLOY.telo).toContain('id="ustarel"');
    expect(JSON.parse(SLOY.i18n).ru.ustarel).toBe(i18n.ru.ustarel);
    expect(JSON.parse(SLOY.i18n).en.ustarel).toBe(i18n.en.ustarel);
    expect(SLOY.css).toContain(".view .ustarel{cursor:pointer}");
  });
});
