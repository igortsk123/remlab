import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Фаза 4 (владелец TG 7930–7941): плашка «Дверь | Проём | Удалить» сразу под выбранным элементом, «Вы уверены?» — окном по центру.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const fnBody = (name: string): string => {
  const a = html.indexOf(`function ${name}(`);
  let d = 0;
  for (let i = html.indexOf("{", a); i < html.length; i++) {
    if (html[i] === "{") d++;
    if (html[i] === "}" && --d === 0) return html.slice(a, i + 1);
  }
  return "";
};
const popup = fnBody("troPopup");

describe("плашка под выбранным элементом", () => {
  it("у двери и проёма — «Дверь | Проём | Удалить», у остального выбранного — одна «Удалить»", () => {
    expect(popup).toContain("chip('door',EN?'Door':'Дверь')+chip('opening',EN?'Opening':'Проём')");
    expect(popup).toMatch(/else if\(pcs\|\|nws\|\|rms\)pop\.innerHTML=delBtn;/);
  });

  it("стоит вплотную под элементом, по центру; сдвигается только от края экрана", () => {
    expect(popup).toContain("midX=S[0].x");
    expect(popup).toContain("Math.max(vl+w/2,Math.min(vr-w/2,midX-r2.left))");
    expect(popup).toContain("pop.style.transform='translateX(-50%)'");
    expect(popup).not.toMatch(/stroke-dasharray|data-tr-op-lbl/);
  });

  it("раскладка пересчитывается после того, как вёрстка встала (rAF) — плашка не уезжает за край", () => {
    expect(popup).toContain("place(); requestAnimationFrame(place);");
  });

  it("нажатие на план убирает плашку у выбранного, другой элемент — снова под ним", () => {
    expect(html).toContain("if(TRO.drag||(on&&TRO.popOff===troPopKey()&&!TRO.ask))return;");
    expect(html).toContain("TRO.popOff=troPopKey();");
  });
});

describe("снятая или сдвинутая дверь — стена на её месте целая (владелец TG 7785 б)", () => {
  it("исходная ширина проёма запоминается, а дыра в полосах стен закрывается стеной в режиме правки", () => {
    expect(html).toContain("removed:false, touched:false, w0:w,");
    const fill = fnBody("troFillOps");
    expect(fill).toContain("op.src&&!op.draft&&op.touched&&(op.kind==='door'||op.kind==='opening')");
    expect(fill).toContain("c:op.c0, widthCm:op.w0||op.w");
    expect(html).toContain("if(TRO_ON)troFillOps().forEach(o=>{");
    expect(html).toContain("'data-tr-wall':'zadelka'");
  });
});

describe("«Вы уверены?» — всегда окном по центру", () => {
  it("любой вопрос про удаление и слияние — `tr-op-modal` на весь экран, текст «Вы уверены, что хотите удалить…»", () => {
    expect(popup).toContain("if(mg||(on&&TRO.ask)){");
    expect(popup).toContain("pop.className='tr-op-pop tr-op-modal'");
    for (const t of ["Вы уверены, что хотите удалить «", "Вы уверены, что хотите удалить новую стену?", "Вы уверены, что хотите удалить этот кусок стены?", "Are you sure you want to delete"]) {
      expect(popup).toContain(t);
    }
  });

  it("комната, площадь которой уходит соседу, — вопрос называет соседа", () => {
    expect(popup).toContain("Площадь перейдёт к «");
    expect(popup).toContain("Its area goes to “");
  });

  it("окно по центру: fixed, flex-центр; нажатие мимо = «Нет»; Escape закрывает", () => {
    expect(html).toMatch(/\.tr-op-pop\.tr-op-modal\{position:fixed;inset:0;[^}]*align-items:center;justify-content:center/);
    expect(html).toContain("classList.contains('tr-op-modal')");
    expect(html).toContain("e.key==='Escape'&&TRIAL()&&TRO.on&&TRO.ask&&!TRO.busy");
  });
});
