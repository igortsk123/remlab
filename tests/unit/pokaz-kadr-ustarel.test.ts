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
const fotoMozhnoSrc = (js: string) => js.slice(js.indexOf("const fotoMozhno ="), js.indexOf("function ustarelUi()")).split("\n")[0];
const snimokUi1 = (js: string) => js.slice(js.indexOf("function snimokUi1()"), js.indexOf("// вместо «Фото этой комнаты ещё нет»"));
// условие «Обновить» из исходника, запущенное на подставных данных страницы
const mozhno = (PROD: boolean, items: (r: unknown) => unknown[], snimokVkl: () => boolean, izm: Record<string, unknown>, r: Record<string, unknown>) =>
  new Function("PROD", "items", "snimokVkl", "izm", `${fotoMozhnoSrc(obol)}; return fotoMozhno;`)(PROD, items, snimokVkl, izm)(r) as boolean;

describe("подсказка «Фотографии устарели» + «Обновить» на вкладке «Фото»", () => {
  it("показывается только на «Фото» со снимком, когда комнату меняли, и пока не занято статусом заказа", () => {
    const f = ustarelUi(obol);
    expect(f).toContain("S.tab === 'foto' && fotos().length > 0 && !!menyali[r.id] && $('snimok').hidden && fotoMozhno(r)");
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

  it("«Обновить» показывается при тех же условиях, что 📷: боевой тур — foto_mozhno и есть предметы, стенд — snimokVkl() и m.mozhno", () => {
    const dvoe = [() => [1], () => [] as unknown[]];
    const [est, net] = dvoe;
    expect(mozhno(true, est, () => false, {}, { id: 'a', foto_mozhno: true })).toBe(true);
    expect(mozhno(true, est, () => false, {}, { id: 'a', foto_mozhno: false })).toBe(false);      // фото комнате не разрешено
    expect(mozhno(true, net, () => false, {}, { id: 'a', foto_mozhno: true })).toBe(false);       // предметов уже нет
    expect(mozhno(false, est, () => true, { a: { mozhno: true } }, { id: 'a' })).toBe(true);
    expect(mozhno(false, est, () => false, { a: { mozhno: true } }, { id: 'a' })).toBe(false);    // заказ снимка на стенде выключен
    expect(mozhno(false, est, () => true, { a: { mozhno: false } }, { id: 'a' })).toBe(false);    // комнате нельзя
    expect(mozhno(false, est, () => true, {}, { id: 'a' })).toBe(false);                          // страница 3D ещё не сказала про комнату
    // те же слова, что в условии 📷 (`snimokUi1`): правка там без правки тут заметна
    const k = snimokUi1(obol);
    for (const s of ["!room().foto_mozhno", "!items(room()).length", "snimokVkl()", "m.mozhno"]) expect(k).toContain(s);
    for (const s of ["r.foto_mozhno", "items(r).length", "snimokVkl()", "izm[r.id].mozhno"]) expect(fotoMozhnoSrc(obol)).toContain(s);
  });

  it("«Обновить» в боевом туре заказывает кадр только при готовом 3D страницы (`if (gotovo)`), как 📷; без этого заказ не уходит", () => {
    const h = obnovitFoto(obol);
    expect(h).toContain("if (gotovo) { vStsenu({type: 'foto', komnata: S.snap}); S.snap = ''; }");
    expect(h.split("vStsenu(").length - 1).toBe(1);                                  // заказ один, и он под проверкой
    expect(h.indexOf("if (gotovo)")).toBeGreaterThan(-1);
    expect(h.indexOf("if (gotovo)")).toBeLessThan(h.indexOf("vStsenu("));
    expect(h).toContain("S.snap = room().id");                                       // не готово — запомнили комнату: заказ уйдёт, когда страница 3D скажет «готово» (как у 📷)
    expect(obol).toContain("if (S.snap) { vStsenu({type: 'foto', komnata: S.snap}); S.snap = ''; }");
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
