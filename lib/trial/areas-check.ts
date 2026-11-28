// «Спросить площади» (план try-ploshchadi-01): проверка чисел человека до того, как они пойдут в пересборку. Число человека — СВИДЕТЕЛЬ, не
// истина: сумма комнат больше общей или расхождение втрое с тем, что нашли на листе, — вопрос «проверьте цифры» (человек может
// подтвердить), не тревога по плану. Пределы — как у разбора (`tools/floorplan/ask_areas.py:ROOM_M2`, `listing.AREA_MIN_M2/MAX_M2`).
// Чистые функции: проверяет `tests/unit/trial-areas-check.test.ts`.

import type { TrialAreasIn, TrialAskDoc } from "@/contracts/trial";

export const ROOM_M2 = { min: 0.5, max: 200 } as const;
export const TOTAL_M2 = { min: 10, max: 5000 } as const;
/** Сумма комнат может чуть превышать общую из-за округления подписей; дальше — вопрос. */
export const SUM_SLACK = 1.02;
/** Расхождение «втрое»: во сколько раз число человека отличается от найденного на листе. */
export const FAR_RATIO = 3;

export type Doubt = { why: "sum_gt_total" | "far_from_plan" | "total_far_from_rooms"; rooms: number[] };
export type PersonRoom = { x: number; y: number; m2: number };
export type Person = { v: 1; total: number | null; rooms: PersonRoom[]; doubtful: boolean };
export type AreasCheck =
  | { ok: true; person: Person; doubt: Doubt | null }
  | { ok: false; error: "empty" | "bad_room" | "out_of_range"; field?: string };

const within = (v: number, r: { min: number; max: number }) => v >= r.min && v <= r.max;
const round2 = (v: number) => Math.round(v * 100) / 100;

/** Числа человека → полезная нагрузка для воркера и сомнение (или null). Пустой ответ (ни общей, ни комнат) — `empty`: пропуск идёт отдельным `skip`. */
export function checkAreas(ask: TrialAskDoc, inp: Pick<TrialAreasIn, "total" | "rooms">): AreasCheck {
  const total = inp.total ?? null;
  if (total !== null && !within(total, TOTAL_M2)) return { ok: false, error: "out_of_range", field: "total" };
  const byN = new Map(ask.rooms.map((r) => [r.n, r]));
  const given = new Map<number, number>();
  for (const r of inp.rooms ?? []) {
    if (!byN.has(r.n)) return { ok: false, error: "bad_room", field: `room:${r.n}` };
    if (!within(r.m2, ROOM_M2)) return { ok: false, error: "out_of_range", field: `room:${r.n}` };
    given.set(r.n, round2(r.m2));
  }
  // человек вписал то же, что подставлено «с плана» (в пределах округления) — это число листа, не его: не отправляем
  const mine: PersonRoom[] = [];
  for (const [n, m2] of given) {
    const row = byN.get(n)!;
    if (row.areaM2 !== null && Math.abs(row.areaM2 - m2) <= 0.05) continue;
    mine.push({ x: row.x, y: row.y, m2 });
  }
  if (total === null && mine.length === 0) return { ok: false, error: "empty" };
  // свидетель: сумма всех известных комнат (число человека, иначе найденное на листе) и расхождение с листом
  const known = ask.rooms.map((r) => ({ n: r.n, v: given.get(r.n) ?? r.areaM2 }));
  const sum = known.reduce((s, r) => s + (r.v ?? 0), 0);
  let doubt: Doubt | null = null;
  if (total !== null && sum > total * SUM_SLACK) {
    doubt = { why: "sum_gt_total", rooms: known.filter((r) => r.v !== null).map((r) => r.n) };
  } else {
    const far = ask.rooms.filter((r) => {
      const g = given.get(r.n);
      return g !== undefined && r.areaM2 !== null && Math.max(g, r.areaM2) / Math.min(g, r.areaM2) >= FAR_RATIO;
    }).map((r) => r.n);
    if (far.length) doubt = { why: "far_from_plan", rooms: far };
    else if (total !== null && known.length > 0 && known.every((r) => r.v !== null) && total / sum >= FAR_RATIO) {
      doubt = { why: "total_far_from_rooms", rooms: known.map((r) => r.n) };
    }
  }
  return { ok: true, person: { v: 1, total, rooms: mine, doubtful: doubt !== null }, doubt };
}
