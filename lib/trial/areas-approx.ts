// Пересчёт ПРИМЕРНЫХ площадей комнат (план ploshchadi-primernye-01 Ф3; владелец TG 4402/4403/4417, T-20261209-a5-noch Н8).
// Нейросеть (промпт v11) помечает площадь, которую на листе не разобрать, `area_approx: true` — это оценка. Человек правит любую площадь: она становится
// ТОЧНОЙ (`area_approx: false`, `area_by: "человек"`), остальные ПРИМЕРНЫЕ пересчитываются по пропорции плана. ТОЧНЫЕ (с листа или от человека) — никогда.
// Правило одно, на все планы, без ID; числа и выключатель — `tools/scout/rules/ploshchadi-primernye.json`:
//  • есть общая площадь S: остаток S − ΣT (T — точные) делится между примерными пропорционально площадям их контуров;
//  • лоджия/балкон (`outdoor: true`) в расчёт не входит НИКОГДА (ни с S, ни без): общая — без них, их площадь пересчёт не меняет и в масштаб не берёт;
//  • S нет: масштаб k = ΣT / Σ(контуры точных), примерная = контур × k; нет ни одной точной — остаются оценками нейросети (без флага);
//  • area = null (нейросеть площадь не дала), а length и width комнаты есть: площадь = length × width, area_approx = true, area_by = "код" (шаг до пересчёта);
//  • остаток ≤ 0, примерная меньше минимума, нет контура — НЕ пересчитывать (без подгонки), `check = true`: «проверьте площади».
// Тот же модуль на Python — `tools/floorplan/etazhi/ploshchadi_primernye.py`; общие примеры — `tests/fixtures/ploshchadi-primernye.json`.
// Чистые функции: входные списки не меняются.
import RULES from "@/tools/scout/rules/ploshchadi-primernye.json";

type Pt = [number, number];
export type ApproxRoom = {
  id?: string | number;
  area?: number | null;
  area_approx?: boolean;
  area_by?: string;
  outdoor?: boolean;
  length?: number | null;
  width?: number | null;
  contour?: Pt[];
  polygon?: Pt[];
  [k: string]: unknown;
};
export type ApproxRules = { enabled: boolean; min_primernaya_m2: number; okruglenie_znakov: number; area_by_chelovek: string; area_by_kod: string };
export type ApproxWhy = "ostatok" | "malo" | "bez_kontura" | null;
export type ApproxResult<R extends ApproxRoom> = { rooms: R[]; check: boolean; why: ApproxWhy };

const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const round = (v: number, n: number) => Math.floor(v * 10 ** n + 0.5) / 10 ** n;
const copy = <R extends ApproxRoom>(rooms: R[]): R[] => rooms.map((r) => ({ ...r }));

/** Площадь многоугольника (шнурок); меньше трёх точек — 0. */
export function contourM2(poly: Pt[] | undefined): number {
  if (!poly || poly.length < 3) return 0;
  let s = 0;
  poly.forEach(([x, y], i) => {
    const [x2, y2] = poly[(i + 1) % poly.length]!;
    s += x * y2 - x2 * y;
  });
  return Math.abs(s) / 2;
}
const contourOf = (r: ApproxRoom) => contourM2(r.contour?.length ? r.contour : r.polygon);

/** Копии комнат, где area не число (null), а length и width — положительные числа: area = length × width, area_approx = true, area_by = "код". Выключатель выключен — копии как пришли. */
export function estimateByDims<R extends ApproxRoom>(rooms: R[], rules: Partial<ApproxRules> = {}): R[] {
  const pr: ApproxRules = { ...(RULES as ApproxRules), ...rules };
  const out = copy(rooms);
  if (!pr.enabled) return out;
  for (const r of out) {
    const { length: d, width: w } = r;
    if (!num(r.area) && num(d) && num(w) && d > 0 && w > 0) {
      r.area = round(d * w, pr.okruglenie_znakov);
      r.area_approx = true;
      r.area_by = pr.area_by_kod;
    }
  }
  return out;
}

/** Комнаты → копии с пересчитанными примерными. `total` — общая площадь квартиры (null — нет). */
export function recalcApprox<R extends ApproxRoom>(rooms: R[], total: number | null = null, rules: Partial<ApproxRules> = {}): ApproxResult<R> {
  const pr: ApproxRules = { ...(RULES as ApproxRules), ...rules };
  const out = estimateByDims(rooms, rules);
  if (!pr.enabled) return { rooms: out, check: false, why: null };
  const n = pr.okruglenie_znakov;
  const hasTotal = num(total) && total > 0;
  const pool = out.filter((r) => r.outdoor !== true);   // лоджии и балконы не входят в общую и не пересчитываются никогда: ни в точных (масштаб), ни в примерных
  const approx = pool.filter((r) => r.area_approx === true && num(r.area));
  if (!approx.length) return { rooms: out, check: false, why: null };
  const exact = pool.filter((r) => r.area_approx !== true && num(r.area) && r.area > 0);
  const cp = approx.map(contourOf);
  if (Math.min(...cp) <= 0) return { rooms: out, check: true, why: "bez_kontura" };
  const sumCp = cp.reduce((a, b) => a + b, 0);
  let rest = 0;
  let next: number[];
  if (hasTotal) {
    rest = total - exact.reduce((a, r) => a + (r.area as number), 0);
    if (rest <= 0) return { rooms: out, check: true, why: "ostatok" };
    next = cp.map((c) => (rest * c) / sumCp);
  } else {
    const kt = exact.map((r) => [r.area as number, contourOf(r)] as const).filter(([, c]) => c > 0);
    if (!kt.length) return { rooms: out, check: false, why: null };   // нет ни одной точной с контуром — остаются оценками нейросети
    const k = kt.reduce((a, [m]) => a + m, 0) / kt.reduce((a, [, c]) => a + c, 0);
    next = cp.map((c) => c * k);
  }
  if (Math.min(...next) < pr.min_primernaya_m2) return { rooms: out, check: true, why: "malo" };
  const rounded = next.map((v) => round(v, n));
  if (hasTotal) {
    const nevyazka = round(rest - rounded.reduce((a, b) => a + b, 0), n);
    let big = 0;
    cp.forEach((c, j) => { if (c > cp[big]!) big = j; });   // самая большая примерная (при равных — первая)
    rounded[big] = round(rounded[big]! + nevyazka, n);
  }
  approx.forEach((r, j) => { r.area = rounded[j]!; });
  return { rooms: out, check: false, why: null };
}

/** Человек поправил площадь: комната точная (`area_approx: false`, `area_by: "человек"`), остальные примерные пересчитаны. Число ≤ 0 или нет комнаты — null (правка не принимается). */
export function editArea<R extends ApproxRoom>(rooms: R[], id: string | number, value: number, total: number | null = null, rules: Partial<ApproxRules> = {}): ApproxResult<R> | null {
  const pr: ApproxRules = { ...(RULES as ApproxRules), ...rules };
  if (!num(value) || value <= 0) return null;
  const out = copy(rooms);
  const r = out.find((x) => x.id === id);
  if (!r) return null;
  r.area = round(value, pr.okruglenie_znakov);
  r.area_approx = false;
  r.area_by = pr.area_by_chelovek;
  return recalcApprox(out, total, rules);
}
