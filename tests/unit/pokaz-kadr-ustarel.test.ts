import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

// Z87 (23.12, владелец TG 4748): после замены товара вкладка «Фото» всё ещё показывает старый снимок, а цена сверху уже новая.
// Над снимком подсказка «Фотографии устарели» + кнопка «Обновить»: платный рендер — только по нажатию кнопки.
const obol = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
const telo = readFileSync("tools/etazhi-stranica/pokaz-telo.html", "utf8");
const i18n = JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-i18n.json", "utf8")) as Record<"ru" | "en", Record<string, string>>;

const ustarelUi = (js: string) => js.slice(js.indexOf("function ustarelUi()"), js.indexOf("function obnovitFoto()"));
const obnovitFoto = (js: string) => js.slice(js.indexOf("function obnovitFoto()"), js.indexOf("$('obnovit').onclick"));

describe("подсказка «Фотографии устарели» + «Обновить» на вкладке «Фото»", () => {
  it("показывается только на «Фото» со снимком, когда комнату меняли, и пока не занято статусом заказа", () => {
    const f = ustarelUi(obol);
    expect(f).toContain("S.tab === 'foto' && fotos().length > 0 && !!menyali[r.id] && $('snimok').hidden");
    expect(f).toContain("b.hidden = !est");
  });

  it("обновляется при каждой перерисовке и при смене «меняли» (через snimokUi)", () => {
    expect(obol).toContain("function snimokUi() { snimokUi1(); ustarelUi(); }");
    expect(obol).toContain("const menyal = id => { if (!id || menyali[id]) return; menyali[id] = true; if (D) snimokUi(); };");
    expect(obol).toContain("S.zam[m.komnata + '|' + m.tip] = m; vStsenu(m); menyal(m.komnata);");
    expect(obol).toMatch(/function fotoGotovo\(id\) \{[^}]*delete menyali\[id\];[^}]*snimokUi\(\);/);
  });

  it("платное только по нажатию: показ подсказки ничего не заказывает, «Обновить» заказывает как 📷", () => {
    const f = ustarelUi(obol);
    for (const s of ["fetch(", "zakazat(", "tell(", "vStsenu(", "type: 'snimok'", "type: 'foto'", "obnovitFoto("]) expect(f).not.toContain(s);
    expect(obol).toContain("$('obnovit').onclick = obnovitFoto;");
    expect(obol.split("obnovitFoto").length - 1).toBe(3);   // объявление, комментарий и одно подключение — других вызовов нет
    const h = obnovitFoto(obol);
    expect(h).toContain("vStsenu({type: 'foto', komnata: S.snap})");   // боевой тур — та же команда, что у 📷
    expect(h).toContain("tell({type: 'snimok', komnata: room().id})"); // стенд — тот же заказ, что у 📷
  });

  it("разметка и надписи RU/EN; боевой слой pokaz-sloy.json пересобран", () => {
    expect(telo).toMatch(/<div[^>]*id="ustarel"[^>]*hidden><span id="ustareltext"><\/span><button[^>]*id="obnovit"/);
    expect(i18n.ru.ustarel).toBe("Фотографии устарели");
    expect(i18n.ru.obnovit).toBe("Обновить");
    expect(i18n.en.ustarel).toBe("Photos are out of date");
    expect(i18n.en.obnovit).toBe("Update");
    expect(SLOY.skript).toContain("function obnovitFoto()");
    expect(SLOY.telo).toContain('id="obnovit"');
    expect(JSON.parse(SLOY.i18n).ru.obnovit).toBe(i18n.ru.obnovit);
    expect(JSON.parse(SLOY.i18n).en.ustarel).toBe(i18n.en.ustarel);
    expect(SLOY.css).toContain(".view .ustarel button");
  });
});
