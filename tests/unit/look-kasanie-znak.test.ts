import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { isDirectPointer, lookDy, PLANWALK_TOUCH_X_SIGN, TOUCH_LOOK_Y_SIGN } from "@/lib/viewer3d/look-input";

// Владелец TG 4449/4450: в 3D-туре палец «тащит картинку» (свайп вниз — взгляд вверх), как в панорамах; мышь не меняется; «на любых ссылках».
// Здесь — знак и «сторож подключения»: каждый вызов `.look(` от события указателя обязан передать `e.pointerType`, иначе страница тихо
// вернётся к «штурвалу». Поведение на самих страницах — `e2e/tur-svajp.spec.ts`.

describe("знак вертикали взгляда (lib/viewer3d/look-input.ts)", () => {
  it("палец и перо: свайп вниз (dy>0) → зеркально; мышь и код — как было", () => {
    expect(TOUCH_LOOK_Y_SIGN).toBe(-1);
    expect(lookDy(40, "touch")).toBe(-40);
    expect(lookDy(-40, "touch")).toBe(40);
    expect(lookDy(40, "pen")).toBe(-40);
    expect(lookDy(40, "mouse")).toBe(40);
    expect(lookDy(40, undefined)).toBe(40);
    expect(lookDy(40, "")).toBe(40);
    expect(lookDy(0, "touch")).toBe(0);
    expect(Object.is(lookDy(0, "touch"), 0)).toBe(true);   // не −0
    expect(isDirectPointer("touch")).toBe(true);
    expect(isDirectPointer("mouse")).toBe(false);
  });

  it("свайп вниз пальцем → наклон ВВЕРХ: в Viewer.look наклон = −lookDy × 0,18, значит растёт", () => {
    const dPitch = (dy: number, t?: string) => -lookDy(dy, t) * 0.18;
    expect(dPitch(50, "touch")).toBeGreaterThan(0);   // палец вниз → взгляд вверх
    expect(dPitch(50, "mouse")).toBeLessThan(0);      // мышь вниз → взгляд вниз (ПК не менялся)
    expect(dPitch(-50, "touch")).toBeLessThan(0);     // палец вверх → взгляд вниз
  });
});

const read = (p: string) => readFileSync(p, "utf8");

describe("все места управления взглядом подключены к одной настройке", () => {
  // «от события» — страница/компонент отдаёт движку тип указателя; «из кода» — шаги сценария, не жест (знак не нужен)
  const ОТ_СОБЫТИЯ = ["tools/scout/flat215-demo/index.html", "components/flat3d/Scene3D.tsx"];
  const ИЗ_КОДА = ["tools/etazhi-stranica/pokaz-vid.js", "lib/viewer3d/demo-scene.ts"];

  it("каждый `.look(dx, dy…)` от события несёт e.pointerType (шаблон тура: 3 места, /flat: 1 + кнопка поворота с dy = 0)", () => {
    const вызовы = (f: string) => [...read(f).matchAll(/\b(?:LIVE\.scene|sc|viewerRef\.current\?)\.look\(([^)\n]*)\)/g)].map((m) => m[1] ?? "");
    for (const f of ОТ_СОБЫТИЯ) {
      for (const c of вызовы(f)) {
        const безВертикали = /,\s*0$/.test(c.trim());   // поворот кнопкой: dy = 0, знак не нужен
        expect(безВертикали || /e\.pointerType/.test(c), `${f}: .look(${c}) без e.pointerType`).toBe(true);
      }
    }
    expect(вызовы("tools/scout/flat215-demo/index.html")).toHaveLength(3);
    expect(вызовы("components/flat3d/Scene3D.tsx")).toHaveLength(2);
  });

  it("вызовы из кода (кнопки поворота, сценарии) не жесты — их знак не меняется", () => {
    const sc = read("components/flat3d/Scene3D.tsx");
    expect(sc).toMatch(/\.look\(deg \/ 0\.22, 0\)/);            // dy = 0: знак не важен
    expect(read("lib/viewer3d/demo-scene.ts")).toMatch(/viewer\.look\(-deg \/ 0\.22, 0\)/);
    expect(read("tools/etazhi-stranica/pokaz-vid.js")).toMatch(/sc\.look\(0, ostalos \/ n\)/);   // наклон «на предмет» — программный, без указателя
    for (const f of ИЗ_КОДА) expect(read(f).length).toBeGreaterThan(0);
  });

  it("движок: Viewer.look принимает тип указателя, обе сцены (демо и /flat) его пробрасывают", () => {
    expect(read("lib/viewer3d/viewer.ts")).toMatch(/look\(dxPx: number, dyPx: number, pointerType\?: string\): void/);
    expect(read("lib/viewer3d/viewer.ts")).toMatch(/lookDy\(dyPx, pointerType\) \* 0\.18/g);
    expect(read("lib/viewer3d/demo-scene.ts")).toMatch(/look: \(dx, dy, pointerType\) => viewer\.look\(dx, dy, pointerType\)/);
    expect(read("lib/viewer3d/flat-scene.ts")).toMatch(/look: \(dx, dy, pointerType\) => viewer\.look\(dx, dy, pointerType\)/);
  });

  it("вид «Сверху» тип не учитывает (там облёт сцены, не взгляд): в top-ветке lookDy нет", () => {
    const v = read("lib/viewer3d/viewer.ts");
    const a = v.indexOf("look(dxPx: number, dyPx: number, pointerType?: string)");
    const top = v.slice(a, v.indexOf('if (this.viewMode === "photo" && this.photo) {', a));
    expect(top).not.toMatch(/lookDy/);
    expect(top).toMatch(/this\.topPitch - dyPx \* 0\.2/);
  });

  it("Planwalk («Пройтись в 3D»): своя сборка — знак продублирован и равен общей настройке; мышь с блокировкой указателя не тронута", () => {
    const pw = read("public/vendor/planwalk/planwalk.html");
    expect(pw).toContain(`let LOOK_TOUCH_Y_SIGN=${TOUCH_LOOK_Y_SIGN},LOOK_TOUCH_X_SIGN=${PLANWALK_TOUCH_X_SIGN},Re=new Map;`);
    expect(pw).toContain("W.pitch=wn(W.pitch-(I.clientY-Q.y)*.005*LOOK_TOUCH_Y_SIGN,-1.35,1.35)");
    expect(pw.split("LOOK_TOUCH_Y_SIGN").length - 1).toBe(2);
    expect(pw).toContain("W.yaw+=(I.clientX-Q.x)*.005*LOOK_TOUCH_X_SIGN,");         // горизонталь касанием: палец вправо — взгляд налево
    expect(pw.split("LOOK_TOUCH_X_SIGN").length - 1).toBe(2);
    expect(pw).toContain("W.pitch=wn(W.pitch-I.movementY*.0022,-1.35,1.35)");   // мышь: как была
    expect(pw).toContain("W.yaw+=I.movementX*.0022");                             // мышь по горизонтали: как была
  });

  it("знак горизонтали Planwalk: палец вправо — поворот налево (yaw падает), картинка за пальцем", () => {
    expect(PLANWALK_TOUCH_X_SIGN).toBe(-1);
    expect(100 * 0.005 * PLANWALK_TOUCH_X_SIGN).toBeLessThan(0);
  });
});
