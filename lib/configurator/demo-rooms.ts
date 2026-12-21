// Комнаты квартиры витрины для `/flat` (onb-11, ADR-0330 п.3): какой вариант в какой комнате и где комната стоит в 3D.
//
// ЗАЧЕМ. Раньше мост собирал одну гостиную (`roomId: "living"` жёстко), и спальни/кухня витрины в 3D не попадали. Теперь
// комната — это `room_id` варианта; комната без вариантов в данных не появляется (честно: «скоро» показывает витрина).
//
// ГЕОМЕТРИЯ — `rooms_geo[room_id]` сборки витрины (onb-07); у гостиной — `room` (её псевдоним, байт-в-байт прежний путь).
// Нет своей геометрии — нынешняя геометрия гостиной: комната видна и считается, размеры уточнит сборка.
//
// РАССТАНОВКА КОМНАТ — лесенкой: следующая комната правее И дальше предыдущей на зазор. Настоящего плана квартиры №215 у нас
// нет (схема — с чертежа №180, размеры не совпадают с замерами комнат), а наложение комнат ломало бы прогулку. В простой ряд
// нельзя: вид за окном — плоскость на 30 см за стеной шириной на 10 м в стороны (`openings.ts:skirtMesh`), в ряду она проходила
// сквозь соседнюю комнату (живая проверка 05.11 — улица на месте стены гостиной). Лесенкой плоскость любого окна лежит между
// комнатами. Гостиная всегда в (0,0) — её координаты прежние.

import { roomKind, type RoomKind } from "@/contracts/apartment";

export const LIVING = "living";
/** Зазор между комнатами лесенки по обеим осям, см: больше отступа вида за окном (`opening-ir.ts:VIEW_BACK_CM` + кайма). */
export const ROOM_GAP_CM = 100;

export type RoomGeo = {
  w?: number;
  d?: number;
  title?: string;
  height_cm?: number;
  window_view?: string;
  finish?: Record<string, { id?: string; colorHex?: string }>;
  openings?: {
    kind?: string; wall?: string; offset_cm?: number; width_cm?: number; sill_cm?: number; height_cm?: number;
    swing_cm?: number; hinge?: string; into?: boolean; is_entrance?: boolean; junction?: boolean; open?: boolean;
  }[];
  /** Контур комнаты с косыми стенами (А2): вершины от юго-западного угла ядра, против часовой; проёмы на его рёбрах — `edge` + `offset_cm`
   *  вдоль ребра (`contracts/apartment.ts:room.poly`). */
  poly?: [number, number][];
  poly_openings?: (NonNullable<RoomGeo["openings"]>[number] & { edge?: number })[];
  /** Толщина стены у каждого ребра `poly`, см (А3, `contracts/apartment.ts:room.polyWallCm`). */
  poly_wall_cm?: number[];
  /** Балкон/лоджия по схеме владельца (Z82): у каждого ребра `poly` — стена дома / ограждение / стекло (`contracts/apartment.ts:room.polyEdges`). */
  poly_edges?: { kind?: string; hCm?: number }[];
  /** Пристройки тура (`contracts/apartment.ts:annex`, T-20261111-08): остаток контура за порталом, с его проёмами;
   *  `outdoor` — балкон за наружной стеной `wall` комнаты (T-20261111-20/2). */
  annexes?: { x?: number; y?: number; w?: number; d?: number; openings?: RoomGeo["openings"]; outdoor?: boolean; wall?: string }[];
};
type Variant = { id?: string; style?: string; room_id?: string; room_type?: string };
type RoomMeta = { id?: string; kind?: string; ordinal?: number; titleRu?: string; titleEn?: string };
/** Где комната стоит на плане, см: юго-западный угол ЯДРА комнаты (начало координат её `poly`/проёмов) в координатах плана этажа. */
export type RoomPos = { x: number; y: number };
type Data<V> = { room?: RoomGeo; rooms_geo?: Record<string, RoomGeo>; apartment_rooms?: RoomMeta[]; variants?: V[];
  /** РАССТАНОВКА ПО ПЛАНУ (T-20261209-04 п.9): есть — комнаты встают на свои места плана (стык в стык, двери ведут в соседние),
   *  а не лесенкой; комнаты без места здесь (другой этаж) в квартиру не входят, кроме комнаты открытого варианта. Нет — лесенка. */
  rooms_pos?: Record<string, RoomPos> };

/** Комната варианта (ADR-0330 п.3): `room_id`; у старой сборки поля нет — гостиная (как `index.html:roomOfV`). */
export const roomIdOf = (v: { room_id?: string }): string => v.room_id || LIVING;

/** Где комната в квартире и чем её обставить. `prefix` — к id мест и опций: у гостиной пусто, сохранённые подборы не сдвигаются. */
export type RoomAt<V> = {
  id: string;
  kind: RoomKind;
  titleRu: string;
  titleEn: string;
  geo: RoomGeo & { w: number; d: number };
  /** Юго-западный угол комнаты в квартире, см: к нему прибавляются места, ракурсы и старт прогулки. */
  ox: number;
  oy: number;
  prefix: string;
  variant: V;
};

const kindOf = (...xs: (string | undefined)[]): RoomKind => {
  for (const x of xs) {
    const k = roomKind.safeParse(x);
    if (k.success) return k.data;
  }
  return "living";
};

/**
 * Комнаты квартиры по вариантам витрины: в комнате открытого варианта — он сам, в остальных — вариант того же стиля, нет —
 * первый. Порядок: гостиная, дальше по `apartment_rooms[].ordinal`. `fits` — пригоден ли вариант (есть ли что поставить):
 * соседняя комната с пустым вариантом не появляется; комната ОТКРЫТОГО варианта — всегда, и пустой (проба: «мебель
 * подбирается», «нет подходящих товаров» — покупатель видит саму комнату в 3D, T-20261109-20).
 */
export function planRooms<V extends Variant>(data: Data<V>, open: V, fits: (v: V) => boolean): RoomAt<V>[] {
  const vs = data.variants ?? [];
  const meta = new Map((data.apartment_rooms ?? []).filter((r) => r.id).map((r) => [r.id!, r]));
  const order = (id: string): number => (id === LIVING ? -1 : meta.get(id)?.ordinal ?? Number.MAX_SAFE_INTEGER);
  const ids = [...new Set([roomIdOf(open), ...vs.map(roomIdOf)])].map((id, i) => ({ id, i }))
    .sort((a, b) => order(a.id) - order(b.id) || a.i - b.i).map((x) => x.id);
  const out: RoomAt<V>[] = [];
  const pos = data.rooms_pos && Object.keys(data.rooms_pos).length ? data.rooms_pos : undefined;
  let nextX = 0, nextY = 0;   // где кончается предыдущая комната (с зазором); у косой комнаты — по охвату контура, не ядра
  for (const id of ids) {
    const mine = vs.filter((v) => roomIdOf(v) === id);
    // по плану (`rooms_pos`) комната нужна и пустая — это стена между соседями; лесенкой пустую комнату не показываем (как раньше)
    const variant = id === roomIdOf(open) ? open : mine.find((v) => v.style === open.style && fits(v)) ?? mine.find(fits) ?? (pos?.[id] ? mine[0] : undefined);
    if (!variant || (variant !== open && !fits(variant) && !pos?.[id])) continue;
    const own = id === LIVING ? data.room ?? data.rooms_geo?.[LIVING] : data.rooms_geo?.[id];
    const geo = own ?? data.room;
    if (!geo?.w || !geo?.d) continue;
    const m = meta.get(id);
    const ext = geoExtent(geo as RoomGeo & { w: number; d: number });
    const at = pos?.[id];
    if (pos && !at && id !== roomIdOf(open)) continue;   // комната другого этажа плана
    const ox = at ? at.x : nextX - ext.x0, oy = at ? at.y : nextY - ext.y0;
    out.push({
      id,
      kind: id === LIVING ? "living" : kindOf(m?.kind, variant.room_type, id.replace(/-\d+$/, "")),
      // заголовок гостиной — прежний (`room.title`); чужая геометрия-заглушка свой заголовок комнате не даёт
      titleRu: id === LIVING ? geo.title ?? "Гостиная" : (own?.title ?? m?.titleRu ?? id),
      titleEn: id === LIVING ? "Living room" : m?.titleEn ?? id,
      geo: geo as RoomGeo & { w: number; d: number },
      ox,
      oy,
      prefix: id === LIVING ? "" : `${id}/`,
      variant,
    });
    nextX = ox + ext.x1 + ROOM_GAP_CM;
    nextY = oy + ext.y1 + ROOM_GAP_CM;
  }
  return out;
}

/**
 * Места комнат по плану тура (`trial.panels[].rooms[].bbox`, см): комнаты ОДНОГО листа (этажа) — того, где комната `openId` (нет такой —
 * первого листа). Угол bbox = начало координат ядра комнаты (контур `poly` и проёмы сборщик считает от него: `poly = contour − bbox`).
 * Меньше двух комнат с местом — null: плана для сборки нет, остаётся лесенка.
 */
export function roomsPosFromPanels(
  panels: { rooms?: { id?: string; bbox?: { x?: number; y?: number } }[] }[] | undefined, openId?: string,
): Record<string, RoomPos> | null {
  const ps = (panels ?? []).filter((p) => Array.isArray(p?.rooms));
  const panel = ps.find((p) => p.rooms!.some((r) => r?.id === openId)) ?? ps[0];
  const out: Record<string, RoomPos> = {};
  for (const r of panel?.rooms ?? []) {
    const b = r?.bbox;
    if (r?.id && b && Number.isFinite(b.x) && Number.isFinite(b.y)) out[r.id] = { x: b.x!, y: b.y! };
  }
  return Object.keys(out).length >= 2 ? out : null;
}

/** Охват комнаты от угла ядра, см: ядро `0…w × 0…d`; у косой комнаты (`poly`) — охват контура (он выходит за ядро и в минус). */
export function geoExtent(geo: { w: number; d: number; poly?: [number, number][] }): { x0: number; x1: number; y0: number; y1: number } {
  const xs = [0, geo.w, ...(geo.poly ?? []).map((p) => p[0])], ys = [0, geo.d, ...(geo.poly ?? []).map((p) => p[1])];
  return { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
}
