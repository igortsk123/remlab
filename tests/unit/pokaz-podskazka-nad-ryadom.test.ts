import { describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// Подсказка «Вы изменили интерьер — нажмите, чтобы сделать реалистичное фото» (Z28, директор 17.12): на телефоне 375×667 она стояла над 📷 и ложилась на ряд
// «комната · стиль». Настоящий код оболочки (podskazkaMesto) на подставных размерах — числа сняты с живого задания G7qzm83…: ряд 10…295 × 488…520, 📷 317…361 × 566…610.
const c = chitat();

function stand(o: { ryad: [number, number, number, number] | null; snap: [number, number, number, number]; w: number; h: number }) {
  const a = c.skript.indexOf("function podskazkaMesto()"), b = c.skript.indexOf("// ЧТО КОМНАТУ МЕНЯЛИ");
  if (a < 0 || b < a) throw new Error("в оболочке нет podskazkaMesto");
  const rect = (r: number[]) => ({ left: r[0]!, top: r[1]!, right: r[2]!, bottom: r[3]!, width: r[2]! - r[0]!, height: r[3]! - r[1]! });
  const vars: Record<string, string> = {}, cls = new Set<string>();
  const p = { hidden: false, offsetWidth: 300, offsetHeight: 62, style: { bottom: "", left: "", setProperty: (k: string, v: string) => { vars[k] = v; } },
    classList: { toggle: (k: string, on: boolean) => { if (on) cls.add(k); else cls.delete(k); } } };
  const els: Record<string, unknown> = { podsk: p, snap: { getBoundingClientRect: () => rect(o.snap) } };
  const doc = { querySelector: (s: string) => (s === ".bottom" && o.ryad ? { hidden: false, getBoundingClientRect: () => rect(o.ryad!) } : null) };
  new Function("$", "document", "innerWidth", "innerHeight", "requestAnimationFrame", `${c.skript.slice(a, b)}\npodskazkaMesto();`)(
    (id: string) => els[id], doc, o.w, o.h, () => 0,
  );
  const niz = innerNiz(p.style.bottom, o.h), verh = niz - p.offsetHeight;
  return { p, vars, vyshe: cls.has("vyshe"), niz, verh, left: Number.parseInt(p.style.left, 10) };
}
const innerNiz = (bottom: string, h: number) => h - Number.parseInt(bottom, 10);   // y нижней кромки подсказки

describe("подсказка про фото не закрывает ряд «комната · стиль»", () => {
  it("телефон: подсказка целиком выше ряда, стрелка тянется до 📷", () => {
    const s = stand({ ryad: [10, 488, 295, 520], snap: [317, 566, 361, 610], w: 375, h: 667 });
    expect(s.vyshe).toBe(true);
    expect(s.niz).toBeLessThanOrEqual(488 - 4);                         // нижняя кромка выше верха ряда
    expect(Number.parseInt(s.vars["--tyaga"]!, 10)).toBeGreaterThan(40); // линия от подсказки до кнопки
    expect(s.left + 300).toBeLessThanOrEqual(375 - 10);                  // по ширине экрана
  });

  it("ПК: 📷 в самом ряду, подсказка и так над ним — как было, без подъёма", () => {
    const s = stand({ ryad: [24, 740, 900, 784], snap: [640, 744, 760, 782], w: 1280, h: 800 });
    expect(s.vyshe).toBe(false);
    expect(s.p.style.bottom).toBe(`${800 - 744 + 14}px`);
    expect(s.vars["--tyaga"]).toBe("0px");
  });

  it("нет ряда внизу — как было", () => {
    const s = stand({ ryad: null, snap: [317, 566, 361, 610], w: 375, h: 667 });
    expect(s.vyshe).toBe(false);
    expect(s.p.style.bottom).toBe(`${667 - 566 + 14}px`);
  });

  it("подсказка и ряд не пересекаются по высоте — как было", () => {
    const s = stand({ ryad: [10, 300, 295, 332], snap: [317, 566, 361, 610], w: 375, h: 667 });
    expect(s.vyshe).toBe(false);
  });

  it("стрелка-линия в CSS есть только у поднятой подсказки", () => {
    expect(c.css).toContain(".podsk.vyshe i::before");
    expect(c.css).toMatch(/\.podsk\.vyshe i\{top:calc\(100% \+ var\(--tyaga/);
  });
});
