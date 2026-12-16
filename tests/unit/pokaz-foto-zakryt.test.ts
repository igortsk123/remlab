import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ФОТО ВО ВЕСЬ ЭКРАН (владелец TG 6072, T-20261216-pokaz-zam, раздел В): нажатие на фото открывает его на весь экран (листается),
// повторное нажатие на фото или крестик — обратно в обычный вид. Правило для ВСЕХ фото страницы, включая планировку.
const dir = "tools/etazhi-stranica/";
const foto = readFileSync(dir + "pokaz-foto.js", "utf8");
const obol = readFileSync(dir + "pokaz-obolochka.js", "utf8");
const vid = readFileSync(dir + "pokaz-vid.js", "utf8");

describe("фото во весь экран", () => {
  it("тап по фото закрывает просмотр (двойной тап — увеличить), крестик закрывает; кнопки больше не прячутся тапом", () => {
    expect(foto).toMatch(/tapT = setTimeout\(\(\) => close\(\), 280\)/);
    expect(foto).toContain("bx.onclick = e => { e.stopPropagation(); close(); }");
    expect(foto).not.toContain("toggle('nox')");
    expect(foto).toContain("zoomAt(2.5, e.clientX, e.clientY, true)");   // двойной тап по-прежнему увеличивает, и тап-закрытие его не перебивает (clearTimeout(tapT))
    expect(foto).toMatch(/clearTimeout\(tapT\); lastTap = null;/);
    expect(foto).toContain("step(dx < 0 ? 1 : -1)");   // листается свайпом
  });

  it("все фото страницы — через один просмотр: кадр «Фото», снимок, «Планировка» (чертёж) — другого окна с фото нет", () => {
    expect(obol.match(/Foto\.zoom\(/g)!.length).toBeGreaterThanOrEqual(3);
    expect(obol).toContain("e.data.type === 'plan-kadr'");   // чертёж из «Планировки» открывается тем же просмотром
    expect(vid).toContain("type: 'plan-kadr'");
    for (const s of [obol, vid]) expect(s).not.toMatch(/createElement\('div'\)[^;]*(lightbox|fullscreen)/i);
  });
});
