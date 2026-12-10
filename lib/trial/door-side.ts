// СТОРОНА ПО УМОЛЧАНИЮ у двери, которой нейросеть не дала стороны (T-20261208-16/3, владелец TG 4627: «рисуй дверь внутрь»).
// Только вид: данные плана не меняются. То же правило — `tools/scout/trial_room.py:storona_vnutr` и `flat215-demo/index.html:trVnutr`;
// общие примеры — `tests/fixtures/dveri-vnutr.json`. Слова имён комнат и отступы — `rules/plan-editor.json`.
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";

type Pt = [number, number];
export type SideRoom = { name?: string | null; contour: Pt[] };
export type SideInfo = { name: string; area: number } | null;

const BALKON = new RegExp(PLAN_EDITOR.vnutr_imena.balkon, "i");
const MOKRYE = new RegExp(PLAN_EDITOR.vnutr_imena.mokrye, "i");
const PROHODNYE = new RegExp(PLAN_EDITOR.vnutr_imena.prohodnye, "i");
const CHULANY = new RegExp(PLAN_EDITOR.vnutr_imena.chulany, "i");

/** По одну сторону стены `a`, по другую `b` (нет помещения — null): +1 — открывать в `a`, −1 — в `b`, 0 — комнат нет.
 *  Балконная — в квартиру; вход (за стеной нет помещения) — наружу; кладовка меньше порога — из неё; санузел — из него; иначе не в прихожую/коридор; между равными — в меньшее. */
export function vnutrRule(a: SideInfo, b: SideInfo): 1 | -1 | 0 {
  if (!a && !b) return 0;
  const is = (re: RegExp, x: SideInfo) => !!x && re.test(x.name);
  if (is(BALKON, a) !== is(BALKON, b)) return is(BALKON, a) ? -1 : 1;
  if (!a || !b) return a ? -1 : 1;
  const chulan = (x: SideInfo) => is(CHULANY, x) && x!.area < PLAN_EDITOR.vnutr_chulan_max_m2;
  if (chulan(a) !== chulan(b)) return chulan(a) ? -1 : 1;
  if (is(MOKRYE, a) !== is(MOKRYE, b)) return is(MOKRYE, a) ? -1 : 1;
  if (is(PROHODNYE, a) !== is(PROHODNYE, b)) return is(PROHODNYE, a) ? -1 : 1;
  return a.area <= b.area ? 1 : -1;
}

function inside(p: Pt, poly: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]!, [xj, yj] = poly[j]!;
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}
const areaOf = (poly: Pt[]): number => Math.abs(poly.reduce((s, [x, y], i) => { const q = poly[(i + 1) % poly.length]!; return s + x * q[1] - q[0] * y; }, 0)) / 2;

/** `c` — центр проёма, `n` — единичная нормаль стены, см. → сторона открывания вдоль `n` (+1 | −1) или null (комнат рядом нет). */
export function vnutrSide(c: Pt, n: Pt, rooms: SideRoom[]): 1 | -1 | null {
  const at = (s: 1 | -1): SideInfo => {
    for (const d of PLAN_EDITOR.vnutr_otstupy_cm) {
      const p: Pt = [c[0] + n[0] * s * d, c[1] + n[1] * s * d];
      const hit = rooms.filter((r) => r.contour.length >= 3 && inside(p, r.contour))
        .map((r) => ({ name: r.name ?? "", area: areaOf(r.contour) / 1e4 })).sort((x, y) => x.area - y.area)[0];
      if (hit) return hit;
    }
    return null;
  };
  return vnutrRule(at(1), at(-1)) || null;
}
