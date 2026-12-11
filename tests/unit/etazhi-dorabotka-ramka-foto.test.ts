// «Доработать» на странице сотни (T-20261211-dorabotka, п.5 брифа): рамка на фото ↔ те же стены в плане, на трёх настоящих листах пачки.
// Человек видит рамку на двух рисунках сразу (план и фото листа); воркер ищет «что внутри» по метрам плана. Если пересчёт метры → фото съезжает,
// рамка на фото обведёт ДРУГИЕ стены, чем увидит нейросеть. Эталон — сами стены листа: у каждой есть и метры (`from`/`to`), и пиксели фото (`px_from`/`px_to`).
// Листы: e001 (6 комнат), e003 (7), e050 (5); план — ответ нейросети как есть (`tests/fixtures/etazhi-dorabotka-ramka/*.json`).

import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { ramkaNaFoto } from "@/lib/etazhi/stranica/dorabotka-foto";

type T = [number, number];
type Stena = { id: string; from: T; to: T; px_from: T; px_to: T };
type Plan = { image_px: [number, number]; levels: { id: string; walls: Stena[]; rooms: { id: string; name?: string; polygon: T[] }[] }[] };

const LISTY = ["e001-01942f62", "e003-0997ece4", "e050-7a1a7504"];
const plan = (l: string): Plan => JSON.parse(readFileSync(path.join(__dirname, "../fixtures/etazhi-dorabotka-ramka", `${l}.json`), "utf8")) as Plan;

const BUFER_M = 0.15;      // рамка человека обычно чуть шире комнаты
const DOPUSK = 0.02;       // 2 % стороны листа (факт на трёх листах — до 0,9 %): лист в перспективе, привязка по метрам — приближение (так же считает воркер)

const vnutri = (p: T, b: { x1: number; y1: number; x2: number; y2: number }, d = 0): boolean => p[0] >= b.x1 - d && p[0] <= b.x2 + d && p[1] >= b.y1 - d && p[1] <= b.y2 + d;

/** Рамка вокруг комнаты, метры. */
function ramkaKomnaty(poly: T[]) {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  return { x1: Math.min(...xs) - BUFER_M, y1: Math.min(...ys) - BUFER_M, x2: Math.max(...xs) + BUFER_M, y2: Math.max(...ys) + BUFER_M };
}

describe.each(LISTY)("рамка на фото ↔ стены плана: %s", (l) => {
  const p = plan(l);
  const lv = p.levels[0]!;
  const [W, H] = p.image_px;

  it("стены внутри рамки в метрах лежат внутри рамки на фото (в допуске перспективы)", () => {
    let proveleno = 0;
    for (const r of lv.rooms) {
      const mb = ramkaKomnaty(r.polygon);
      const d = ramkaNaFoto(p, mb, lv.id)!;
      expect(d, `комната ${r.id}: рамка на фото есть`).not.toBeNull();
      const fb = { x1: d.x * W, y1: d.y * H, x2: (d.x + d.w) * W, y2: (d.y + d.h) * H };
      const dopusk = DOPUSK * Math.max(W, H);
      const svoi = lv.walls.filter((w) => vnutri(w.from, mb) && vnutri(w.to, mb));
      expect(svoi.length, `комната ${r.id}: в рамке есть стены`).toBeGreaterThan(0);
      for (const w of svoi) {
        expect(vnutri(w.px_from, fb, dopusk) && vnutri(w.px_to, fb, dopusk), `комната ${r.id}: стена ${w.id} в рамке плана, но не на фото`).toBe(true);
        proveleno++;
      }
    }
    expect(proveleno).toBeGreaterThan(lv.rooms.length);
  });

  it("и обратно: стены, целиком лежащие в рамке на фото (с запасом), в плане не вылетают за рамку", () => {
    for (const r of lv.rooms) {
      const mb = ramkaKomnaty(r.polygon);
      const d = ramkaNaFoto(p, mb, lv.id)!;
      const zapas = DOPUSK * Math.max(W, H);
      const fb = { x1: d.x * W + zapas, y1: d.y * H + zapas, x2: (d.x + d.w) * W - zapas, y2: (d.y + d.h) * H - zapas };
      // метры допуска: во сколько метров плана укладывается допуск в пикселях
      const mPerPx = Math.sqrt(((mb.x2 - mb.x1) * (mb.y2 - mb.y1)) / (d.w * W * d.h * H));
      for (const w of lv.walls) {
        if (vnutri(w.px_from, fb) && vnutri(w.px_to, fb)) {
          expect(vnutri(w.from, mb, 2 * zapas * mPerPx) && vnutri(w.to, mb, 2 * zapas * mPerPx), `комната ${r.id}: стена ${w.id} на фото внутри, в плане далеко снаружи`).toBe(true);
        }
      }
    }
  });

  it("рамки разных комнат различаются: каждая обводит свой набор стен, а не весь лист", () => {
    const nabory = lv.rooms.map((r) => {
      const mb = ramkaKomnaty(r.polygon);
      return lv.walls.filter((w) => vnutri(w.from, mb) && vnutri(w.to, mb)).map((w) => w.id).sort().join(",");
    });
    expect(new Set(nabory).size).toBeGreaterThan(1);
    expect(Math.max(...nabory.map((n) => n.split(",").length))).toBeLessThan(lv.walls.length);
  });

  it("−контроль: рамка, сдвинутая на 8 % листа, проверку не проходит (допуск не пустой)", () => {
    const mb = ramkaKomnaty(lv.rooms[0]!.polygon);
    const d = ramkaNaFoto(p, mb, lv.id)!;
    const sdvig = 0.08 * W;
    const fb = { x1: d.x * W + sdvig, y1: d.y * H, x2: (d.x + d.w) * W + sdvig, y2: (d.y + d.h) * H };
    const dopusk = DOPUSK * Math.max(W, H);
    const svoi = lv.walls.filter((w) => vnutri(w.from, mb) && vnutri(w.to, mb));
    expect(svoi.some((w) => !(vnutri(w.px_from, fb, dopusk) && vnutri(w.px_to, fb, dopusk)))).toBe(true);
  });

  it("весь план — весь лист", () => {
    expect(ramkaNaFoto(p, "ves_plan", lv.id)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
  });
});
