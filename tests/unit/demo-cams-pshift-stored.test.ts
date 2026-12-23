import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z87 (23.12, ❓11 директора): заказ фото воркера берёт ракурсы со сдвигом `pshift` из данных тура, страница пересчитывала его сама — у прихожей тура De6UCtEZ… вышло 0,05
// против 0,02: ключ кадра другой, оплаченные кадры страница не находила. Правило одно на все комнаты: камера из данных, не рукой, мебель не менялась — сдвиг из данных.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (a: string, b: string) => html.slice(html.indexOf(a), html.indexOf(b, html.indexOf(a)));
type Cam = { name: string; x: number; y: number; rot?: number; fov?: number; pshift?: number; user?: boolean };
type It = { role: string; x: number; y: number; rot?: number; w: number; d: number };

const stored = (cam: Cam, dataCams: Cam[] | undefined, items: It[], dataItems: It[]): number | null => {
  const src = [cut("function camSameItems(", "// РАКУРС — ЧАСТЬ ТОЖДЕСТВА"), cut("function camPShiftStored(", "const CAM_PS_MEMO")].join("\n");
  const fn = new Function("allVariants", "cur", "items", "camRole", `${src};return camPShiftStored;`);
  return fn(() => [{ cams: dataCams, items: dataItems }], 0, items, (it: It) => it.role)(cam);
};

const hall: [It, It] = [{ role: "шкаф-купе", x: 165, y: 362, rot: 270, w: 160, d: 60 }, { role: "обувница", x: 57, y: 205, rot: 0, w: 60, d: 35 }];
const data: [Cam, Cam] = [{ name: "C1", x: 172, y: 15, rot: 149, fov: 90, pshift: 0.02 }, { name: "C2", x: 463, y: 23, rot: -141, fov: 72, pshift: 0.05 }];

describe("сдвиг камеры из данных для нетронутой камеры (одно правило для всех комнат)", () => {
  it("прихожая тура De6UCtEZ…: камера и мебель из данных — сдвиг 0,02 из данных, а не заново", () => {
    expect(stored({ ...data[0] }, data, hall, hall)).toBe(0.02);
    expect(stored({ ...data[1] }, data, hall, hall)).toBe(0.05);
  });

  it("−контроль: камеру двигали, свой вид человека, другой объектив — считаем заново (null)", () => {
    expect(stored({ ...data[0], x: 180 }, data, hall, hall)).toBeNull();
    expect(stored({ ...data[0], rot: 150 }, data, hall, hall)).toBeNull();
    expect(stored({ ...data[0], fov: 72 }, data, hall, hall)).toBeNull();
    expect(stored({ ...data[0], user: true }, data, hall, hall)).toBeNull();
  });

  it("−контроль: мебель сдвинули или заменили — считаем заново; нет пары или нет записанного сдвига — null", () => {
    expect(stored({ ...data[0] }, data, [{ ...hall[0], x: 200 }, hall[1]], hall)).toBeNull();
    expect(stored({ ...data[0] }, data, [hall[0]], hall)).toBeNull();
    expect(stored({ ...data[0] }, undefined, hall, hall)).toBeNull();
    expect(stored({ ...data[0] }, [{ name: "C1", x: 172, y: 15, rot: 149, fov: 90 }, data[1]], hall, hall)).toBeNull();
  });

  it("поза для заказа и 3D берёт сдвиг из данных раньше пересчёта", () => {
    const f = cut("function camPoseOf(", "// ЗАПОМНЕННЫЕ ПОЗЫ");
    expect(f).toContain("const st=camPShiftStored(c); p.pshift=st!=null?st:camPShiftMemo(c,R);");
  });
});
