import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z41 (владелец TG 6395, 6397, 6398): лупа — только на фото листа (на плане нигде); правка плана «на весь экран» — тот же живой план с ручками, Delete и подписью ширины.
// Код — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
function cut(from: string, to: string): string {
  const a = html.indexOf(from), b = html.indexOf(to, a + from.length);
  if (a < 0 || b < 0) throw new Error(`нет участка «${from}» … «${to}»`);
  return html.slice(a, b);
}

describe("лупа — только на листе (TG 6398)", () => {
  const zoom = cut("function zoomOpen(", "document.body.appendChild(bk);");
  it("лупа включается только при kind==='sheet', мышью, не поверх кнопок", () => {
    expect(zoom).toContain("lp=kind==='sheet'&&e.pointerType==='mouse'&&!e.target.closest('.pgZB,.pgZF')");
  });
  it("других мест, где лупа ставится без этого условия, нет", () => {
    expect(html.match(/lp=e\.pointerType==='mouse'/g)).toBeNull();
    expect(html.match(/lp=kind==='sheet'/g)).toHaveLength(1);
  });
});

describe("правка плана на весь экран (TG 6395)", () => {
  it("в правке «на весь экран» у плана открывает живой план (fsOpen), у листа и вне правки — прежний просмотр", () => {
    expect(html).toContain("if(kind==='plan'&&TRIAL()&&TRO.on)return fsOpen();");
    const z = cut("function zoomOpen(kind){", "if(kind==='plan'&&TRIAL()&&TRO.on)");
    expect(z).toContain("if(!RU.plan_zoom||$('pgZoom'))return;");
  });
  const fs = cut("var FS={on:false", "// ПАНЕЛЬ ПЛАНА:");
  it("окно плана становится на весь экран, а не копией: класс pg-fs на .pg-win, ✕ + − справа", () => {
    expect(fs).toContain("w.classList.add('pg-fs')");
    expect(fs).not.toContain("cloneNode");
    expect(fs).toContain("mk('✕'");
    expect(fs).toContain("mk('+'");
    expect(fs).toContain("mk('−'");
  });
  it("после каждой отрисовки плана масштаб возвращается новому SVG; правка закончилась — выход", () => {
    expect(fs).toContain("if(typeof TRO!=='undefined'&&!TRO.on){ fsClose(); return; }");
    expect(fs).toContain("s.setAttribute('viewBox',FS.vb.join(' '))");
    expect(html).toMatch(/fsApply\(\);[^\n]*\n\s*furInit\(\); furApply\(\);/);
  });
  it("масштаб: колесо, щипок двумя пальцами, сдвиг средней/правой кнопкой; одним пальцем и левой — правка", () => {
    expect(fs).toContain("addEventListener('wheel'");
    expect(fs).toContain("FSP.size===2&&!TRO.drag");
    expect(fs).toContain("e.button===1||e.button===2");
  });
  it("Escape закрывает, только когда ничего не выбрано и не идёт правка", () => {
    expect(fs).toContain("e.key==='Escape'&&FS.on&&!TRO.add&&!TRO.ask&&!TRO.sel&&!TRO.wall");
  });
  it("стили: окно на весь экран, полоса правки — внизу экрана, прокрутка страницы заперта", () => {
    expect(html).toContain(".pg-win.pg-fs{position:fixed;inset:0");
    expect(html).toContain(".pg-two.pg-fs-on .tr-ob{position:fixed;left:0;right:0;bottom:0");
    expect(html).toContain("html.pg-fs-lock,html.pg-fs-lock body{overflow:hidden}");
  });
  it("Z40: окно на весь экран не мешает Delete — оно не #pgZoom и не .tr-ed", () => {
    expect(fs).not.toContain("id='pgZoom'");
    expect(html).toContain("document.querySelector('#pgZoom,#trSrcZoom,#areaEd,.tr-ed')");
  });
});
