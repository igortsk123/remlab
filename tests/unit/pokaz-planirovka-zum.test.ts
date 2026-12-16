import { describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// «ПЛАНИРОВКА» на телефоне (владелец TG 6084–6089, T-20261216-pokaz-zam, раздел Б): внизу «☑ Мебель» и «Изменить расстановку», «+/−» как в «3D виде»,
// приближение 1…2, сдвиг пальцем, ручка «перетащить», щипок не приближает саму страницу.
const c = chitat();
const I = JSON.parse(c.i18n) as Record<string, Record<string, string>>;

// Приближение чертежа — настоящий код страницы (pzPrimenit, pzMasshtab) на подставном окне: пределы, точка под пальцем, границы сдвига.
function stand() {
  const a = c.vid.indexOf("  function pzPrimenit()"), b = c.vid.indexOf("  function pzObnovit()");
  if (a < 0 || b < a) throw new Error("в слое показа нет pzPrimenit / pzObnovit");
  const flat = { style: { transformOrigin: "", transform: "" } as Record<string, string> };
  const okno = { clientWidth: 325, clientHeight: 400, classList: { toggle: () => {} } };
  const zum = { children: [{ disabled: false }, { disabled: true }] };
  const doc = { getElementById: (id: string) => (id === "flatRooms" ? flat : id === "pokazPlanZum" ? zum : null) };
  const pz = { k: 1, x: 0, y: 0 };
  const f = new Function("pz", "PZ_MAX", "document", "pzOkno", "pravka", "prRis", `${c.vid.slice(a, b)}\nreturn {pzPrimenit, pzMasshtab};`)(pz, 2, doc, () => okno, false, () => {}) as { pzPrimenit: () => void; pzMasshtab: (k: number, x: number, y: number) => void };
  return { pz, flat, zum, ...f };
}

describe("«Планировка»: приближение чертежа", () => {
  it("не больше чем вдвое и не меньше исходного — сколько ни жми", () => {
    const s = stand();
    for (let i = 0; i < 10; i++) s.pzMasshtab(s.pz.k * 1.25, 162, 200);
    expect(s.pz.k).toBe(2);
    expect(s.zum.children[0]!.disabled).toBe(true);    // «+» погас
    for (let i = 0; i < 10; i++) s.pzMasshtab(s.pz.k / 1.25, 162, 200);
    expect(s.pz.k).toBe(1);
    expect(s.zum.children[1]!.disabled).toBe(true);    // «−» погас
    expect(s.flat.style.transform).toBe("");           // исходный вид — без преобразования
    expect([s.pz.x, s.pz.y]).toEqual([0, 0]);
  });

  it("точка под пальцем остаётся на месте; сдвиг не выходит за чертёж", () => {
    const s = stand();
    s.pzMasshtab(2, 100, 120);                         // в точке (100,120) окна чертёж остаётся
    expect(s.pz.x).toBeCloseTo(-100, 5);
    expect(s.pz.y).toBeCloseTo(-120, 5);
    s.pz.x = 500; s.pz.y = 500; s.pzPrimenit();        // потянули вправо-вниз дальше края
    expect([s.pz.x, s.pz.y]).toEqual([0, 0]);
    s.pz.x = -9999; s.pz.y = -9999; s.pzPrimenit();    // влево-вверх дальше края: остаётся ровно половина (ширина × (1 − k))
    expect([s.pz.x, s.pz.y]).toEqual([-325, -400]);
    expect(s.flat.style.transform).toBe("translate(-325px,-400px) scale(2)");
  });
});

describe("«Планировка»: кнопки, ручка, щипок", () => {
  it("телефон: внизу «Мебель» и «Изменить расстановку», комнаты и стиля нет; на ПК — как было", () => {
    expect(c.skript).toContain("document.body.classList.toggle('pl-rezhim', pokaz)");
    expect(c.css).toMatch(/@media \(max-width:700px\)\{[\s\S]*body\.pl-rezhim #room,body\.pl-rezhim #style\{display:none\}/);
    expect(c.css).toContain("body.pl-rezhim .bottom{flex-wrap:nowrap");
    const pk = c.css.slice(0, c.css.indexOf("@media (max-width:900px)"));
    expect(pk).not.toContain("pl-rezhim");              // правило только в телефонной части
    expect(c.telo).toContain('<span id="mebeltext"></span><span id="mebelkr"></span>');
    for (const l of ["ru", "en"]) expect(I[l]!.mebelKr, l).toBeTruthy();
    expect(I.ru!.mebelKr!.length).toBeLessThan(I.ru!.mebel!.length);
  });

  it("ручка «перетащить» — рядом с поворотом; за неё тянется предмет, при щипке чертежа предмет не хватается", () => {
    expect(c.vid).toContain("'data-pokaz-peretyan'");
    expect(c.vid).toMatch(/if \(per && vybran\) return prNachat\(e, vybran, false\)/);
    expect(c.vid).toMatch(/if \(pzTochki\.size\) return;/);
    expect(c.vidCss).toContain("[data-pokaz-peretyan]");
    expect(c.vid).toContain("g.rsRot.setAttribute");    // стрелки поворота остались, ручка поворота — как была
    expect(c.vid).toContain("data-pokaz-ruchka");
    expect(c.vid).toContain("prKnopki();");
  });

  it("щипок не приближает страницу целиком (оболочка), чертёж двигается пальцем без жеста браузера", () => {
    expect(c.skript).toContain("'gesturestart'");
    expect(c.skript).toContain("maximum-scale=1");
    expect(c.vidCss).toMatch(/\.pokaz-vid\.pokaz-plan:not\(\.pokaz-chist\)[^{]*body \{ touch-action: none; \}/);
    expect(c.vid).toContain("pzGasit = Date.now() + 400");   // после сдвига или щипка «клик» не открывает чертёж на весь экран
  });

  it("«+/−» — только у «Планировки» покупателя и не на экране «было | стало»", () => {
    expect(c.vid).toContain("q.get('chist') !== '1'");
    expect(c.vid).toContain("zum.hidden = !nado");
    expect(c.vid).toMatch(/tolkoSmotret\(\);\n\s+pzObnovit\(\);/);
  });
});
