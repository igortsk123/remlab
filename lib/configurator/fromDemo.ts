// Мост «витрина → конфигуратор»: вариант со страницы /demo открывается в 3D той же мебелью.
//
// ЗАЧЕМ (владелец 13.10: «3D должен открываться по кнопке конкретного варианта»). До этого
// кнопка вела на абстрактную демо-квартиру: человек смотрел джапанди, нажимал «в 3D» и попадал
// в другую комнату с другой мебелью. Теперь берём РОВНО тот набор, который он видит на карточке.
//
// ИСТОЧНИК — ЖИВОЙ `demo-data.json` ВИТРИНЫ, а не копия. Ночная пересборка меняет наборы, и
// любая копия на нашей стороне назавтра показывала бы не то, что на странице. Берём текущий файл
// и собираем квартиру из него: расхождение между фото и 3D становится невозможным по построению.
//
// КООРДИНАТЫ СОВПАДАЮТ. Витрина отдаёт `x`/`y` как ЦЕНТР footprint в сантиметрах от юго-западного
// угла комнаты — та же конвенция, что у конфигуратора (`contracts/apartment.ts`). Проверено на
// данных: диван 162 см шириной стоит в x=166 при комнате 439 см, то есть 85…247 — у стены.
// Поворот витрины — градусы по часовой, 0 — «лицом на +y», тоже как у нас.

import { isDoubleDoor } from "@/lib/viewer3d/opening-ir";
import { alternatives, feedForStyle, placeOf, roomFeedKey, type FeedItem } from "@/lib/configurator/demo-feeds";
import { planRooms, type RoomAt, type RoomGeo } from "@/lib/configurator/demo-rooms";
import { maskedName, roleEn, styleEn } from "@/lib/configurator/demo-mask";
import { finishPassport } from "@/lib/viewer3d/finish-passport";
import { reconcilePlanDoors, type JointRoom, type PlanFill } from "@/lib/configurator/plan-joints";
import { accentWallFor, hasTileFloor, texturedFinish, wetFloorMaterial } from "@/lib/viewer3d/finish-textures";
import { DEFAULT_CEILING_CM, apartment as apartmentSchema, type Annex, type Apartment, type CropWindow, type Opening, type Room } from "@/contracts/apartment";
import { catalogue as catalogueSchema, type Catalogue, type Configuration } from "@/contracts/configurator";
import { isTextileDecor, textilePart, type TextileLook, type TextilePlace } from "@/lib/configurator/textile";
import { CARRIER_STRATEGY, carrierLink, isCarrierDecor, type CarrierPlace } from "@/lib/configurator/carrier-decor";
import wallArtRules from "@/data/flat3d/wall-art.json";
import { orientedFlat } from "@/lib/configurator/flat-orient";

export { isTextileDecor } from "@/lib/configurator/textile";

/** Роль картины и толщина подрамника — одно место с подбором и расчётом места (`data/flat3d/wall-art.json`). */
const WALL_ART_ROLE = wallArtRules.role;
const WALL_ART_DEPTH_CM = wallArtRules.depth_cm;

/** Чья квартира и в какой валюте: из реестра застройщиков (b2b-06), не из файла витрины. */
export type DemoContext = {
  apartmentId: string;
  partnerId: string;
  currency: "RUB" | "GBP";
  basePrice: number;
  /** Адрес витрины (страница или её demo-data.json): от него считаются относительные картинки товаров (`img/…`). */
  assetBase?: string;
  /** Пол застройщика (demo-06): материал вместо ровного цвета паспорта отделки — фактура ламината/паркета. */
  floorMaterial?: Record<string, unknown> & { id: string };
  /** Пол на выбор (demo-06, группа «пол» карточки квартиры): варианты — опциями поверхности пола `opt:floor:<вариант>`. */
  floorChoice?: DemoFloorChoice;
  /**
   * Курс рубль → валюта застройщика (ADR-0298): цены витрины — рубли фидов; у британского двойника каталог в £ — пересчёт здесь,
   * ОДИН раз на цену, с округлением до целого. Нет — цены как есть. Пол из карточки (`floorChoice`) уже в валюте застройщика.
   */
  fxRate?: number;
  /** Стены на выбор (demo-07) — тем же видом, что пол. */
  wallChoice?: DemoFloorChoice;
  /**
   * Британская маска квартиры (demo-31, `apartmentRef.demoMask`): английские названия товаров (`name_en` сборки, нет — по роли),
   * без магазина и ссылки. Наценка маски уже в `fxRate` (`source.ts:fxOf`).
   */
  mask?: { englishNames: boolean; hideShops: boolean };
  /** Стиль варианта для акцентной стены живой сцены (лофт — кирпич, `finish-textures.ts:accentWallFor`); нет — стиль варианта данных. */
  accentStyle?: string;
  /** Стены живой сцены окна (выбранный вариант): материал и акцент. */
  wallMaterial?: { material: Record<string, unknown> & { id: string }; accent?: { material: Record<string, unknown> & { id: string }; anchor: "behind-sofa" | "behind-focal" } };
};

/** Варианты пола застройщика для `/flat`: цена — доплата, куда идёт — `settlement` группы (RF — застройщику). */
export type DemoFloorChoice = {
  groupId: string;
  defaultVariantId: string;
  settlement: "allowance" | "developer_surcharge" | "property_price";
  variants: { id: string; titleRu: string; titleEn: string; price: number; material: Record<string, unknown> & { id: string };
    /** Акцентная стена варианта стен (demo-07). */
    accent?: { material: Record<string, unknown> & { id: string }; anchor: "behind-sofa" | "behind-focal" } }[];
};

/** Подкраска из данных витрины — только три разумных множителя (чужим данным не доверяем). */
export function tintOf(t: unknown): { tintRgb: [number, number, number] } | Record<string, never> {
  if (!Array.isArray(t) || t.length !== 3 || !t.every((x) => typeof x === "number" && x >= 0.2 && x <= 3)) return {};
  return { tintRgb: [t[0], t[1], t[2]] as [number, number, number] };
}

/** Опция отделки варианта группы — одно имя у моста, страницы и ссылки `?opt=` (`opt:floor:<в>`, `opt:wall:<в>`). */
export const finishOptionId = (surface: "floor" | "wall", variantId: string): string => `opt:${surface}:${variantId}`;
export const floorOptionId = (variantId: string): string => finishOptionId("floor", variantId);

/**
 * Имя места — роль + номер внутри роли («диван#0», «стул#2»), а не порядковый номер в файле.
 * Ночная пересборка меняет состав набора; при сквозной нумерации сохранённый выбор «места 3»
 * переехал бы на другой предмет (рецензия 13.10, P0).
 */
export function stableSlotIds(items: DemoItem[]): string[] {
  const seen = new Map<string, number>();
  return items.map((it) => {
    const role = (it.role ?? "предмет").trim().toLowerCase();
    const k = seen.get(role) ?? 0;
    seen.set(role, k + 1);
    return `${role}#${k}`;
  });
}

/** Снимок «место → модель» исходного набора: пишется в сохранение, сверяется при открытии. */
export function baseSnapshotOf(a: Apartment, c: Catalogue): Record<string, string> {
  const out: Record<string, string> = {};
  for (const s of a.slots) {
    const o = c.options.find((x) => x.id === s.defaultOptionId);
    if (o?.asset.kind === "mesh") out[s.id] = o.asset.meshId;
    // ковёр — фото товара в материале: смена ковра тоже «набор обновился» (Codex 15.10)
    else if (o?.asset.kind === "kit" && o.asset.kit === "rug") out[s.id] = `rug:${o.asset.materials.body ?? ""}`;
    // настенная плоскость (зеркало, картина) — товар в имени материала, как у ковра (T-20261106-73)
    else if (o?.asset.kind === "kit" && o.asset.kit === "wall-plane") out[s.id] = `plane:${o.asset.materials.body ?? ""}`;
  }
  return out;
}

/** Какие места сохранённого подбора больше не совпадают с набором витрины (товар сменился/пропал). */
export function staleSlots(saved: Configuration, current: Record<string, string>): string[] {
  if (!saved.baseSnapshot) return [];
  return Object.entries(saved.baseSnapshot).filter(([slot, mesh]) => current[slot] !== mesh).map(([slot]) => slot);
}

type DemoItem = {
  role?: string;
  x?: number;
  y?: number;
  rot?: number;
  w?: number;
  /** Глубина «для сцены»; у стульев К2 — по мешу, каталожная тогда в `d_catalog` (T-20261107-25/9). */
  d?: number;
  d_catalog?: number;
  h?: number;
  elev?: number;
  corner?: boolean;
  corner_left?: boolean;
  /**
   * Стратегия 3D-ассета роли из канона (`tools/scout/rules/asset-strategies.json` через `asset_strategy.strategy`) — пишет
   * сборщик витрины (T-20261106-73). Канон лежит в `tools/`, которых нет в образе приложения, поэтому решение идёт ДАННЫМИ, а
   * не копией таблицы ролей. Нет поля — как раньше (меш по `msid`, ковёр по роли).
   */
  strategy?: string;
  /** Картина из декора варианта (`wallArtItems`): место считает `resolve` → `wall-art.ts:placeWallArt`, а не солвер. */
  wallArt?: boolean;
  /** Место картины, выбранное покупателем (`sku.wall_at` декора, T-20261112-97) — в слот как `wallPin`. */
  wallPin?: WallPin;
  sku?: { name?: string; name_en?: string; price?: number; url?: string; shop?: string; msid?: string; sid?: string; pack?: number; yaw?: number; img?: string; img_art?: string;
    /** Ш/В фото плоского предмета (зеркало, картина) — пишет сборщик витрины (`flat_orient.annotate_aspect`); по нему сцена решает, не перепутаны ли Ш и В карточки (`flat-orient.ts`). */
    img_aspect?: number;
    /** Подкраска цветового варианта на модели семейства (`flat215_demo.annotate_tint`): множитель цвета по каналу. */
    tint?: number[] };
};
/** Настольный декор варианта (`flat215_demo`: ваза) — габариты в карточке товара, места нет: его даёт опора. */
/** `list_only` — строка списка без места в 3D (лампа на тумбе спальни, `demo_bedroom.LIST_ROLES`, T-20261106-77/2). */
/** Картина (`strategy: procedural_plane`, роль «картина»; `tools/scout/wall_art.py`): `img_art` — фото без белого поля. */
/** Люстра (`strategy: ceiling_over`, `tools/scout/chandelier.py`): `w/d/h` — каталог (диаметр, корпус), `hang` — Ш×Г×В сцены по мешу. */
type DemoDecor = { role?: string; list_only?: boolean; strategy?: string;
  /** Штора и плед (`strategy: textile_abstract`, T-20261112-74): место и цвет — `tools/scout/textile_abstract.py`. */
  /** Лампа на комоде (`strategy: carrier_surface`, T-20261112-101): носитель, поза и норма — `tools/scout/dependent_decor.py`. */
  place?: { x?: number; y?: number; bottom_cm?: number; slot_instance_id?: string } & TextilePlace & CarrierPlace; look?: TextileLook;
  sku?: DemoItem["sku"] & { w?: number; d?: number; h?: number; img_art?: string; dia?: number; hang?: { w?: number; d?: number; h?: number };
    /** Картина, перевешенная покупателем «✥» (T-20261112-97): страница пишет место в товар декора — так его несут история и правки. */
    wall_at?: WallPin } };
type WallPin = { wall: "north" | "south" | "east" | "west"; along: number; elev: number };
type DemoVariant = { id?: string; title?: string; style?: string; items?: DemoItem[]; decor?: DemoDecor[];
  /** Комната варианта (ADR-0330 п.3, `demo-rooms.ts:roomIdOf`); нет — гостиная. */
  room_id?: string; room_type?: string;
  /** Ракурсы окна (`tools/flat3d/demo-cams.mjs`) — режим «Фото» в /flat снимает ими (demo-05 п.8). */
  cams?: { name?: string; x?: number; y?: number; rot?: number; fov?: number; pose?: number; pshift?: number; crop?: Record<string, CropWindow> }[] };

const isRugRole = (role?: string): boolean => String(role ?? "").startsWith("ковёр");
/**
 * Глубина в подписи «Ш×Г×В» покупателю — КАТАЛОЖНАЯ (то, что он увидит у магазина), а сцена берёт `d` (у стульев К2 — по мешу,
 * `flat215_demo.scene_dims`; решение ведущего T-20261107-25/9, план dims-effective-01).
 */
export const captionDepth = (x: { d?: number; d_catalog?: number }): number | undefined => x.d_catalog ?? x.d;
/** Картинка товара витрины: абсолютная — как есть, относительная (`img/…`) — от адреса витрины. */
function assetUrl(img: string | undefined, base: string | undefined): string | undefined {
  if (!img || /^https?:|^\//.test(img) || !base) return img;
  // адрес страницы (с `?…#…`) — по правилам URL; путь сайта (`/demo/demo-data.json` у /flat) — до последнего «/»
  if (/^https?:/.test(base)) return new URL(img, base).toString();
  return base.replace(/[?#].*$/, "").replace(/[^/]*$/, "") + img;
}
/**
 * Геометрия комнаты витрины: `window_view` — вид из окна по карточке квартиры (`flat215_demo.py`: `windowView` застройщика),
 * `finish` — паспорт отделки из ночной сборки (`finish-passport.ts`).
 */
type DemoRoom = RoomGeo;
/**
 * `variant_aliases` — история номеров вариантов → стиль (`flat215_demo.merge_aliases`, demo-05 п.10); `rooms_geo` — геометрия
 * комнат по `room_id` (onb-07; `room` — псевдоним гостиной); `apartment_rooms` — список комнат реестра (порядок, тип, подписи).
 */
export type DemoData = { room?: DemoRoom; rooms_geo?: Record<string, DemoRoom>;
  apartment_rooms?: { id?: string; kind?: string; ordinal?: number; titleRu?: string; titleEn?: string }[];
  variants?: DemoVariant[]; variant_aliases?: Record<string, string>; feeds?: Record<string, FeedItem[]>;
  /** Места комнат на плане (`demo-rooms.ts:roomsPosFromPanels`): есть — комнаты стык в стык по плану, нет — лесенкой. */
  rooms_pos?: Record<string, { x: number; y: number }>;
  /** Дыры плана (`plan-joints.ts:planFillFromPanels`): участки внутри квартиры без комнаты — каждый получает свою закрытую коробку. */
  rooms_fill?: PlanFill[] };

/**
 * Какой вариант открыть по ссылке (demo-05 п.10): номер варианта меняется при пересборке витрины, а ссылки менеджеров
 * живут дольше (14.10 `?demo=set2` дал 404). Есть такой — он; нет — текущий вариант ТОГО ЖЕ СТИЛЯ по истории номеров;
 * стиля нет — первый вариант. Замена возвращается явно (`from`), страница говорит о ней покупателю.
 */
export function resolveVariantId(data: DemoData, wanted: string): { id: string; from?: string; style?: string } | null {
  const vs = data.variants ?? [];
  if (vs.some((v) => v.id === wanted)) return { id: wanted };
  const style = data.variant_aliases?.[wanted];
  const same = style ? vs.find((v) => v.style === style && v.id) : undefined;
  if (same?.id) return { id: same.id, from: wanted, style };
  const first = vs.find((v) => v.id)?.id;
  return first ? { id: first, from: wanted } : null;
}

const WALLS = ["north", "south", "east", "west"] as const;
type Wall = (typeof WALLS)[number];
const wallOf = (s?: string): Wall => (WALLS as readonly string[]).includes(s ?? "") ? (s as Wall) : "north";

/** Куда открывается и насколько: наружу — `swingCm` 0 (зоны открывания в комнате нет); двустворчатую наружу помечаем `double`, иначе
 *  3D нарисовал бы одну створку на весь проём. */
function swing(o: { into?: boolean; swing_cm?: number }, kind: Opening["kind"], widthCm: number): Pick<Opening, "swingCm" | "double"> {
  if (o.into !== false && o.swing_cm !== 0) return o.swing_cm !== undefined ? { swingCm: o.swing_cm } : {};
  return { swingCm: 0, ...(isDoubleDoor({ kind, widthCm, swingCm: o.swing_cm }) ? { double: true } : {}) };
}

/** Проёмы витрины → проёмы конфигуратора: другие имена полей, та же геометрия. */
export function openings(room: DemoRoom): Opening[] {
  return (room.openings ?? [])
    .filter((o) => o.width_cm && o.width_cm > 0)
    .map((o) => ({
      kind: o.kind === "window" || o.kind === "balcony" || o.kind === "opening" ? o.kind : ("door" as const),
      wall: wallOf(o.wall),
      offsetCm: Math.max(0, o.offset_cm ?? 0),
      widthCm: o.width_cm as number,
      ...(o.sill_cm !== undefined ? { sillCm: o.sill_cm } : {}),
      ...(o.height_cm !== undefined ? { heightCm: o.height_cm } : {}),
      // петли и створка с плана витрины (`index.html:doorGeom`: hinge start|end, into) — та же дверь в 3D и на кадре
      ...(o.hinge === "end" || o.hinge === "right" ? { hinge: "right" as const } : {}),
      ...swing(o, o.kind === "window" || o.kind === "balcony" || o.kind === "opening" ? o.kind : "door", o.width_cm as number),
      // входная дверь — флаг данных экземпляра (`flat215-hall.json` is_entrance, T-20261106-72)
      ...(o.is_entrance === true ? { isEntrance: true } : {}),
      // стык частей одной комнаты тура (T-20261112-41): портал без стены над ним и без наличника
      ...(o.kind === "opening" && o.junction === true ? { junction: true } : {}),
      // открытый проход без стены на листе (T-20261112-51/2) — так же, без перемычки и наличника
      ...(o.kind === "opening" && o.open === true ? { open: true } : {}),
    }));
}

/** Рёбра балкона/лоджии (Z82): по записи на ребро `poly`; число не сошлось или вид неизвестен — поля нет (стены, как были). */
export function polyEdges(room: DemoRoom): NonNullable<Room["polyEdges"]> | undefined {
  const n = room.poly?.length ?? 0;
  const e = room.poly_edges;
  if (!e || e.length !== n || n < 3) return undefined;
  const out: NonNullable<Room["polyEdges"]> = [];
  for (const x of e) {
    if (x.kind !== "wall" && x.kind !== "rail" && x.kind !== "glass") return undefined;
    const h = typeof x.hCm === "number" && Number.isFinite(x.hCm) ? Math.min(150, Math.max(50, x.hCm)) : undefined;
    out.push(h === undefined || x.kind === "wall" ? { kind: x.kind } : { kind: x.kind, hCm: h });
  }
  return out;
}

/** Проёмы на рёбрах контура комнаты с косыми стенами (А2): `edge` + смещение вдоль ребра; прочие поля — как у `openings`. */
export function polyOpenings(room: DemoRoom): Opening[] {
  const n = room.poly?.length ?? 0;
  return (room.poly_openings ?? []).flatMap((o): Opening[] => {
    const edge = o.edge, width = o.width_cm;
    if (width === undefined || width <= 0 || edge === undefined || !Number.isInteger(edge) || edge < 0 || edge >= n) return [];
    return [{
      kind: o.kind === "window" || o.kind === "opening" ? o.kind : ("door" as const),
      wall: "north" as const,   // у проёма на ребре сторона не читается — поле обязательно для схемы
      edge,
      offsetCm: Math.max(0, o.offset_cm ?? 0),
      widthCm: width,
      ...(o.sill_cm !== undefined ? { sillCm: o.sill_cm } : {}),
      ...(o.height_cm !== undefined ? { heightCm: o.height_cm } : {}),
      ...(o.hinge === "end" || o.hinge === "right" ? { hinge: "right" as const } : {}),
      ...swing(o, o.kind === "window" || o.kind === "opening" ? o.kind : "door", width),
      ...(o.is_entrance === true ? { isEntrance: true } : {}),
      ...(o.kind === "opening" && o.open === true ? { open: true } : {}),
    }];
  });
}

/** Пристройки комнаты тура (T-20261111-08): остаток контура за порталом — с размерами, проёмы тем же переводом, что у комнаты. */
export function annexes(room: DemoRoom): Annex[] {
  return (room.annexes ?? [])
    .filter((a) => typeof a.x === "number" && typeof a.y === "number" && (a.w ?? 0) > 0 && (a.d ?? 0) > 0)
    .map((a) => ({
      x: a.x as number, y: a.y as number, w: a.w as number, d: a.d as number, openings: openings({ openings: a.openings }),
      // балкон за наружной стеной (T-20261111-20/2): плита с ограждением, сторона комнаты — без ограждения
      ...(a.outdoor === true ? { outdoor: true } : {}),
      ...(a.outdoor === true && a.wall ? { wall: wallOf(a.wall) } : {}),
    }));
}

/**
 * НАСТЕННАЯ ПЛОСКОСТЬ (T-20261106-73, план hall-demo-01 этап 2): предмет стратегии `procedural_plane`, который выше своей
 * глубины, — зеркало или картина на стене. Признак — стратегия и геометрия, не список ролей: ковёр той же стратегии лежит
 * (высота ≤ глубины) и идёт своим путём ниже. Модели у такого предмета нет никогда — даже если в карточке нашёлся `msid`.
 */
export const isWallPlane = (it: { strategy?: string; w?: number; d?: number; h?: number }): boolean =>
  it.strategy === "procedural_plane" && !!it.w && !!it.d && !!it.h && it.h > it.d;

/**
 * Места настенных плоскостей варианта: место — след товара от солвера (`x`, `y`, `rot`, `w`×`d`) и высота подвеса `elev`
 * (солвер прихожей поднимает зеркало к уровню глаз, `planner/hall.py:_place`); опция — набор `wall-plane` с материалом рамы
 * (зеркало) или фото товара (картина). Материал назван по товару: смена товара — «набор обновился» (`baseSnapshotOf`).
 * Ленты замен у плоскостей пока нет (план hall-demo-01 этап 3).
 */
function wallPlanes(items: DemoItem[], at: RoomAt<DemoVariant>, kinds: string[], ctx: DemoContext, rub: (v?: number) => number,
  shopOf: (sku: DemoItem["sku"]) => object): { material: Mat; option: Mat; slot: object }[] {
  const planes = items.filter(isWallPlane);
  const ids = stableSlotIds(planes);
  return planes.map((it, k) => {
    const id = `${at.prefix}${ids[k]}`;
    const mirror = baseRoleOf(it.role) === "зеркало";
    const img = assetUrl(it.sku?.img, ctx.assetBase);
    // карточка и фото спорят о ориентации (Verda Арена 101×51, а на фото вертикальный «стадион») — верим фото: общее правило
    // плоских, `tools/scout/rules/flat-orient.json`; середина предмета остаётся на месте — меняется только вытянутость
    const fo = orientedFlat(it.role, it.w as number, it.h as number, it.sku?.img_aspect);
    const [w, d, h] = [fo.w, it.d as number, fo.h];
    const elev = fo.swapped ? Math.max(0, (it.elev ?? 0) + ((it.h as number) - h) / 2) : Math.max(0, it.elev ?? 0);
    const mat = `plane:${at.prefix}${k}:${it.sku?.sid ?? it.sku?.img ?? ""}`;
    return {
      // рама зеркала — светлый нейтральный цвет; у картины полотно — фото товара
      material: { id: mat, titleRu: mirror ? "Рама зеркала" : "Картина", titleEn: mirror ? "Mirror frame" : "Picture",
        colorHex: mirror ? "#d8d2c8" : "#cfc8bd", roughness: 0.6, tileCm: [w, h], ...(!mirror && img ? { baseColorUrl: img } : {}) },
      option: { id: `opt:${id}`, category: "furniture", titleRu: it.sku?.name ?? it.role ?? "Зеркало",
        titleEn: it.sku?.name_en ?? it.sku?.name ?? roleEn(it.role), descRu: `${Math.round(w)}×${Math.round(h)} см`,
        tier: "standard", price: rub(it.sku?.price), availability: "available", roomKinds: kinds,
        asset: { kind: "kit", kit: "wall-plane", materials: { body: mat }, features: mirror ? ["mirror"] : [] },
        ...(img ? { previewUrl: img } : {}), ...shopOf(it.sku) },
      slot: { id, roomId: at.id, category: "furniture" as const, kind: "furniture" as const, titleRu: it.role ?? "зеркало",
        titleEn: roleEn(it.role), photoRole: it.role, defaultOptionId: `opt:${id}`, optionIds: [`opt:${id}`],
        // картина из декора: место — заглушка, настоящее считает `wall-art.ts:placeWallArt` от текущей опоры
        ...(it.wallArt ? { wallArt: true } : {}),
        ...(it.wallArt && it.wallPin ? { wallPin: it.wallPin } : {}),
        placement: { x: (it.x ?? 0) + at.ox, y: (it.y ?? 0) + at.oy, rot: it.rot ?? 0, wCm: w, dCm: d, hCm: h,
          elevCm: elev } },
    };
  });
}

const baseRoleOf = (role?: string): string => String(role ?? "").replace(/\s+\d+$/, "").trim();

/**
 * КАРТИНА ИЗ ДЕКОРА ВАРИАНТА (viz-decor-01 шаг 3): товар каталога роли «картина» со стратегией плоскости и размерами Ш×В —
 * настенная плоскость с фото товара (без белого поля — `img_art`). Глубины у картин в каталоге нет — толщина подрамника из правил.
 */
export const isWallArtDecor = (x: DemoDecor): boolean =>
  !x.list_only && (x.strategy === "procedural_plane" || baseRoleOf(x.role) === WALL_ART_ROLE) && !!x.sku?.w && !!x.sku.h;

/**
 * ЛЮСТРА ИЗ ДЕКОРА ВАРИАНТА (T-20261112-66): товар со стратегией `ceiling_over`, моделью, габаритом по мешу и МЕСТОМ от решателя
 * паспорта (`place` — `tools/scout/chandelier.py:solve` → `planner/dependents.py:resolve`, место `ceiling.chandelier`): своего
 * расчёта центра у сцены нет (условие директора 12.11 — одно правило). Без места — не в сцене; на столешницу не идёт.
 */
export const isCeilingDecor = (x: DemoDecor): boolean =>
  !x.list_only && x.strategy === "ceiling_over" && !!x.sku?.msid && !!x.sku.hang?.w && !!x.sku.hang.d && !!x.sku.hang.h
  && Number.isFinite(x.place?.x) && Number.isFinite(x.place?.y) && Number.isFinite(x.place?.bottom_cm);

/**
 * НАСТОЛЬНЫЙ ДЕКОР (ваза на столике): модель с размерами, не картина, не люстра, не ткань и не декор на носителе — ставится на опору
 * правилом `resolve.placeTabletop`. Один признак для моста (место `decor:<роль>`) и номера сцены (`demo-scene.sceneSlotIndex`, T-20261112-111:
 * свой ценник, тап и карточка — как у мебели).
 */
export const isTabletopDecor = (x: DemoDecor): boolean =>
  !x.list_only && !isWallArtDecor(x) && !isCeilingDecor(x) && !isTextileDecor(x) && x.strategy !== CARRIER_STRATEGY
  && !!x.sku?.msid && !!x.sku.w && !!x.sku.d && !!x.sku.h;

export function wallArtItems(decor: DemoDecor[]): DemoItem[] {
  return decor.filter(isWallArtDecor).map((x) => {
    const sk = x.sku!;
    const fo = orientedFlat(x.role, sk.w!, sk.h!, sk.img_aspect);   // Ш и В карточки перепутаны — по фото (`flat-orient.ts`)
    const d = sk.d && sk.d > 0 && sk.d < fo.h ? sk.d : WALL_ART_DEPTH_CM;
    const pin = sk.wall_at;
    const okPin = !!pin && ["north", "south", "east", "west"].includes(pin.wall) && Number.isFinite(pin.along) && Number.isFinite(pin.elev);
    return { role: x.role, strategy: "procedural_plane", wallArt: true, x: 0, y: 0, rot: 0, w: fo.w, d, h: fo.h,
      ...(okPin ? { wallPin: { wall: pin.wall, along: +pin.along, elev: +pin.elev } } : {}),
      sku: { ...sk, img: sk.img_art ?? sk.img } };
  });
}

/**
 * МЕБЕЛЬ ПО ОТВЕТУ НЕЙРОСЕТИ (T-20261208-41, `tools/scout/opus_mebel_tur.py`): у предмета без модели `strategy: opus_box` — его
 * место показывается бруском того же размера. Ставит метку только та сборка; у остальных данных предмет без модели не показывается.
 */
const isBox = (it: { strategy?: string }): boolean => it.strategy === "opus_box";
/** Комната такой сборки показывается и пустой (коридор без мебели): владелец смотрит ВСЕ комнаты. */
const isOpusRoom = (v: DemoVariant): boolean => String(v.id).startsWith("opus-");

/** Что ставит вариант: предметы с моделью и габаритами (без меша серая коробка хуже отсутствия) и коробки ответа нейросети. */
const placeable = (v: DemoVariant): DemoItem[] =>
  (v.items ?? []).filter((it) => it.w && it.d && it.h && (it.sku?.msid || isBox(it)) && !isWallPlane(it) && !isRugRole(it.role));

/** Запись каталога до проверки схемой (материал, опция): у всех есть id. */
type Mat = Record<string, unknown> & { id: string };
/** Одна комната квартиры: места (в координатах квартиры), опции, материалы и ракурсы её варианта. */
type RoomPart = { slots: object[]; options: Mat[]; materials: Mat[]; cameras: object[] };

/**
 * Квартира и каталог по варианту витрины (onb-11): комната варианта — с ним, остальные комнаты с вариантами в данных — со
 * своими (того же стиля, нет — первым), по `room_id` (`demo-rooms.ts:planRooms`). Итог по комнатам и общий считает сцена
 * (`resolve.totals.byRoom`/`total`) — мосту достаточно разложить места по комнатам.
 *
 * Комната без пригодного варианта в квартиру не попадает (помещения чертежа — заглушки с другого плана, обещать «та же квартира»
 * было бы неправдой): пока у витрины варианты только гостиной, квартира однокомнатная, как раньше. Комнаты стоят лесенкой с зазором
 * (`demo-rooms.ts:ROOM_GAP_CM`), общих стен нет — двери каждой рисуются закрытыми (`contracts/apartment.ts:isIsolatedRoom` → `viewer.ts`).
 */
export function fromDemoVariant(data: DemoData, variantId: string, ctx: DemoContext): { apartment: Apartment; catalogue: Catalogue } | null {
  const v = (data.variants ?? []).find((x) => x.id === variantId);
  if (!v) return null;
  const rooms = planRooms(data, v, (x) => isOpusRoom(x) || placeable(x).length > 0);
  const main = rooms.find((r) => r.variant === v);
  if (!main) return null;
  const parts = rooms.map((at) => roomPart(data, at, ctx));
  // первая комната (гостиная) — как есть; у следующих повтор id (общий материал отделки) пропускается
  const merge = <T>(lists: T[][], id: (x: T) => string): T[] => {
    const seen = new Set((lists[0] ?? []).map(id));
    return [...(lists[0] ?? []), ...lists.slice(1).flat().filter((x) => !seen.has(id(x)) && !!seen.add(id(x)))];
  };

  const title = v.style ? v.style.charAt(0).toUpperCase() + v.style.slice(1) : (v.title ?? "Вариант");
  const titleEn = styleEn(v.style) || title;   // английские подписи — без кириллицы стиля (demo-31)
  const living = main.prefix === "";
  const roomObjs = rooms.map((r) => ({
      id: r.id,
      kind: r.kind,
      titleRu: r.titleRu,
      titleEn: r.titleEn,
      x: r.ox,
      y: r.oy,
      w: r.geo.w,
      d: r.geo.d,
      heightCm: r.geo.height_cm ?? DEFAULT_CEILING_CM,   // потолок квартиры из реестра (`apartmentRef.ceilingCm` → `flat215_demo`)
      ...(r.geo.window_view && /^[a-z0-9-]{1,32}$/.test(r.geo.window_view) ? { windowView: r.geo.window_view } : {}),
      ...(r.geo.finish ? { finish: finishPassport(r.geo.finish) } : {}),
      openings: openings(r.geo),
      ...(annexes(r.geo).length ? { annexes: annexes(r.geo) } : {}),
      // КОСЫЕ СТЕНЫ (А2): контур комнаты — от угла ядра, в квартиру переносится сдвигом комнаты; проёмы на рёбрах — как есть
      ...(r.geo.poly && r.geo.poly.length >= 3
        ? {
            poly: r.geo.poly.map(([px, py]): [number, number] => [px + r.ox, py + r.oy]),
            polyOpenings: polyOpenings(r.geo),
            // толщина стены у ребра (А3): только если по ребру контура (длина совпала) и числа годны
            ...(r.geo.poly_wall_cm && r.geo.poly_wall_cm.length === r.geo.poly.length && r.geo.poly_wall_cm.every((t) => Number.isFinite(t) && t >= 0 && t <= 150)
              ? { polyWallCm: r.geo.poly_wall_cm } : {}),
            ...(polyEdges(r.geo) ? { polyEdges: polyEdges(r.geo) } : {}),
          }
        : {}),
    }));
  // КОМНАТЫ ПО ПЛАНУ: общие двери — створка у одной комнаты, проём у другой; дыры плана — своя коробка (`plan-joints.ts`)
  const planned = data.rooms_pos ? reconcilePlanDoors(roomObjs as JointRoom[]) : roomObjs;
  const fills = data.rooms_pos ? (data.rooms_fill ?? []).map((f) => ({
    id: f.id, kind: "bedroom" as const, titleRu: "Закрытый участок плана", titleEn: "Closed part of the plan", x: f.x, y: f.y, w: f.w, d: f.d,
    heightCm: DEFAULT_CEILING_CM, openings: [], poly: f.poly.map(([px, py]): [number, number] => [px + f.x, py + f.y]), polyOpenings: [],
    finish: finishPassport({ floor: { colorHex: "#c9c3b8" }, wall: { colorHex: "#e8e5e0" } }),
  })) : [];
  const apartment = apartmentSchema.parse({
    id: ctx.apartmentId,
    baseVariant: variantId,
    ...(v.style ? { style: v.style } : {}),
    titleRu: `${title} — ${living ? main.geo.title ?? "гостиная" : main.titleRu}`,
    titleEn: `${titleEn} — ${living ? "living room" : main.titleEn}`,
    areaM2: Math.round((rooms.reduce((s, r) => s + r.geo.w * r.geo.d, 0) / 10000) * 10) / 10,
    developerId: ctx.partnerId,
    basePrice: ctx.basePrice,
    rooms: [...planned, ...fills],
    slots: parts.flatMap((x) => x.slots),
    cameras: parts.flatMap((x) => x.cameras),
    // Старт прогулки — у середины комнаты открытого варианта, лицом вглубь: так человек сразу видит расстановку.
    spawn: { x: main.ox + main.geo.w / 2, y: main.oy + Math.min(120, main.geo.d / 3), rot: 0 },
  });

  const catalogue = catalogueSchema.parse({
    developerId: ctx.partnerId,
    titleRu: `Набор «${title}»`,
    titleEn: `${titleEn} set`,
    currency: ctx.currency,
    materials: merge(parts.map((x) => x.materials), (m) => m.id),
    options: merge(parts.map((x) => x.options), (o) => o.id),
  });

  return { apartment, catalogue };
}

/**
 * Места, опции и материалы одной комнаты из её варианта. Id мест и опций — с приставкой комнаты (`bedroom-1/диван#0`), у
 * гостиной приставки нет: сохранённые подборы, `?opt=` и группа пола застройщика (места `floor`/`wall`) остаются прежними.
 */
function roomPart(data: DemoData, at: RoomAt<DemoVariant>, ctx: DemoContext): RoomPart {
  const v = at.variant, pre = at.prefix, ox = at.ox, oy = at.oy, kinds = [at.kind];
  const items = placeable(v);
  // УПАКОВКА: «Стул АСТИ 2 шт.» на двух местах — ОДНА покупка (как в списке витрины, `index.html` `buys = ceil(мест/упаковку)`).
  // Считает её расчёт сцены по фактически выбранным местам (`resolve.packPrices`: опции с одним `packKey`), а не статическая
  // раскладка цены здесь — иначе замена, убранный стул или смешанный подбор давали бы неверную сумму (разбор Codex 15.10)
  // цена витрины (рубли) → валюта каталога: одно место для товаров, лент, ковров и декора (коллекции идут сюда же)
  const rub = (v?: number): number => Math.max(0, Math.round((v ?? 0) * (ctx.fxRate ?? 1)));
  const packOf = (pack?: number): object => (Math.round(pack ?? 1) > 1 ? { pack: Math.round(pack!) } : {});
  // БРИТАНСКАЯ МАСКА (demo-31): английское название товара, магазин и ссылка не передаются — «view in shop» пропадает сам
  const nameEnOf = (sku: { name?: string; name_en?: string } | undefined, role: string | undefined, plain: string): string =>
    ctx.mask?.englishNames ? maskedName(sku, role) : (sku?.name ?? plain);
  const shopOf = (sku: { url?: string; shop?: string } | undefined): object =>
    ctx.mask?.hideShops || !sku ? {} : { ...(sku.url ? { shopUrl: sku.url } : {}), ...(sku.shop ? { shopName: sku.shop } : {}) };

  const ids = stableSlotIds(items).map((id) => pre + id);
  const baseOf = (role?: string): string => String(role ?? "").replace(/\s+\d+$/, "").trim();
  // упаковка считается внутри комнаты: сумма комнаты не зависит от того, что стоит в соседней
  const keyOf = (it: DemoItem): string => `${pre}${it.sku?.url ?? ""}|${it.sku?.name ?? ""}`;
  // СТУЛЬЯ ЗА ОДНИМ СТОЛОМ МЕНЯЮТСЯ ВСЕ РАЗОМ (владелец 30.09; клиент — `useFlatConfig.choose`, сервер — `resolve.sameInGroups`):
  // у группы одна общая опция; упаковки считает `resolve.packPrices`
  const chairIdx = items.map((it, i) => ({ it, i })).filter(({ it }) => baseOf(it.role) === "стул" && !isBox(it)).map(({ i }) => i);
  const chairGroup = chairIdx.length >= 2 && chairIdx.every((i) => keyOf(items[i]!) === keyOf(items[chairIdx[0]!]!)) ? chairIdx : [];
  const inGroup = new Set(chairGroup);
  const defaultOf = (i: number): string => (inGroup.has(i) ? `opt:${pre}стул` : `opt:${ids[i]}`);
  // ЛЕНТЫ ЗАМЕН (demo-05 п.9): варианты места из ленты витрины своей роли и стиля, ближайшие по размеру, разные модели раньше
  // цветов, диван — той же формы, что место (demo-18 п.1, `demo-feeds.ts`)
  const feedOptions = new Map<string, Mat>();
  const feedIdsOf = (i: number): string[] => {
    const it = items[i]!;
    const base = baseOf(it.role);
    const feed = feedForStyle(data.feeds?.[roomFeedKey(at.id, base)] ?? [], v.style);
    return alternatives(feed, placeOf(it, items), new Set([it.sku?.sid ?? "", it.sku?.name ?? ""])).map((p) => {
      const id = `feed:${pre}${base}:${p.sid ?? p.name}`;
      if (!feedOptions.has(id)) {
        feedOptions.set(id, { id, category: "furniture", titleRu: p.name ?? base, titleEn: nameEnOf(p, base, p.name ?? base),
          descRu: `${Math.round(p.w!)}×${Math.round(captionDepth(p)!)}×${Math.round(p.h!)} см${(p.pack ?? 1) > 1 ? ` · ${p.pack} шт. в упаковке` : ""}`,
          tier: "standard", price: rub(p.price), ...packOf(p.pack), packKey: id,
          listPrice: rub(p.price), availability: "available", roomKinds: kinds,
          asset: { kind: "mesh", meshId: p.msid, yawDeg: p.yaw ?? 0, wCm: p.w, dCm: p.d, hCm: p.h, ...tintOf(p.tint) },
          ...(assetUrl(p.img, ctx.assetBase) ? { previewUrl: assetUrl(p.img, ctx.assetBase) } : {}),
          ...shopOf(p) });
      }
      return id;
    });
  };
  const slots: object[] = items.map((it, i) => ({
    id: ids[i]!,
    roomId: at.id,
    category: "furniture" as const,
    kind: "furniture" as const,
    titleRu: it.role ?? "Предмет",
    titleEn: roleEn(it.role),
    photoRole: it.role,
    defaultOptionId: defaultOf(i),
    optionIds: [defaultOf(i), ...feedIdsOf(inGroup.has(i) ? chairGroup[0]! : i)],
    ...(inGroup.has(i) ? { selectionGroup: `${pre}стул` } : {}),
    placement: {
      x: (it.x ?? 0) + ox,
      y: (it.y ?? 0) + oy,
      rot: it.rot ?? 0,
      wCm: it.w as number,
      dCm: it.d as number,
      hCm: it.h as number,
      elevCm: Math.max(0, it.elev ?? 0),
      // сторона оттоманки Г-дивана — как у расстановщика: движок зеркалит модель, нарисованную с другой стороны
      ...(it.corner ? { cornerLeft: !!it.corner_left } : {}),
    },
  }));

  // КОВЁР И НАСТОЛЬНЫЙ ДЕКОР — ТОВАРЫ ВАРИАНТА (demo-05 п.9, разбор Codex): раньше мост брал только предметы с моделью и
  // высотой, и в /flat не было ни ковра, ни вазы, хотя в окне и в цене они были. Ковёр — плита с фото товара (как серверный
  // «фото-ковёр»), ваза — модель на опоре (место пересчитывает `resolve.placeTabletop`)
  const rugs = (v.items ?? []).filter((it) => isRugRole(it.role) && it.w && it.d);
  // декор на носителе (лампа на комоде, T-20261112-101) — своей группой, не в ряду ваз (`carrier-decor.ts`); строка с той же
  // стратегией, но без модели или нормы — ни туда, ни туда (не вазой на столик)
  const decor = (v.decor ?? []).filter(isTabletopDecor);
  const onTop = (v.decor ?? []).filter(isCarrierDecor);
  const lights = (v.decor ?? []).filter(isCeilingDecor);
  const extraOptions: Mat[] = [];
  const extraMaterials: Mat[] = [];
  // плита ковра: материал с фото товара (повтор — один на ковёр) и опция-кит с размером товара вдоль длинной стороны места
  const rugOption = (id: string, mat: string, sku: { name?: string; name_en?: string; price?: number; url?: string; shop?: string; img?: string; img_art?: string },
    w: number, d: number): void => {
    const img = assetUrl(sku.img, ctx.assetBase);
    const paint = assetUrl(sku.img_art ?? sku.img, ctx.assetBase);   // плита ковра — фото без белого поля (`wall_art.annotate_crop`); карточка — плитка
    extraMaterials.push({ id: mat, titleRu: "Ковёр", titleEn: "Rug", colorHex: "#b8b0a4", roughness: 0.95, tileCm: [w, d],
      surfaces: ["rug"], ...(paint ? { baseColorUrl: paint } : {}) });
    extraOptions.push({ id, category: "furniture", titleRu: sku.name ?? "Ковёр", titleEn: nameEnOf(sku, "ковёр", sku.name ?? "Rug"),
      descRu: `${Math.round(Math.max(w, d))}×${Math.round(Math.min(w, d))} см`,
      tier: "standard", price: rub(sku.price), availability: "available", roomKinds: kinds,
      asset: { kind: "kit", kit: "rug", materials: { body: mat }, wCm: w, dCm: d },
      ...(img ? { previewUrl: img } : {}), ...shopOf(sku) });
  };
  const rugFeed = new Set<string>();
  rugs.forEach((it, k) => {
    const id = `${pre}ковёр#${k}`;
    // материал назван по ТОВАРУ: подпись ковра в движке — по материалу, и замена ковра того же размера иначе оставила бы
    // старое фото (verify 14.10)
    rugOption(`opt:${id}`, `rug:${pre}${k}:${it.sku?.sid ?? it.sku?.img ?? ""}`, it.sku ?? {}, it.w as number, it.d as number);
    // ЗАМЕНЫ КОВРА (demo-18 п.2): лента ковров стиля, ближайшие по размеру, длинная сторона не короче дивана (`placeOf`);
    // размер плиты — товара, вдоль длинной стороны места (`resolve.fitPlacement`)
    const alts = alternatives(feedForStyle(data.feeds?.[roomFeedKey(at.id, "ковёр")] ?? [], v.style), placeOf(it, v.items ?? []),
      new Set([it.sku?.sid ?? "", it.sku?.name ?? ""]));
    const along = (p: FeedItem): [number, number] => {
      const [a, b] = [Math.max(p.w!, p.d!), Math.min(p.w!, p.d!)];
      return (it.w as number) >= (it.d as number) ? [a, b] : [b, a];
    };
    const feedIds = alts.map((p) => {
      const fid = `feed:${pre}ковёр:${p.sid ?? p.name}`;
      if (!rugFeed.has(fid)) {
        rugFeed.add(fid);
        rugOption(fid, `rug:feed:${pre}${p.sid ?? p.name}`, p, ...along(p));
      }
      return fid;
    });
    slots.push({ id, roomId: at.id, category: "furniture" as const, kind: "furniture" as const, titleRu: it.role ?? "ковёр",
      titleEn: "rug", photoRole: it.role, defaultOptionId: `opt:${id}`, optionIds: [`opt:${id}`, ...feedIds],
      placement: { x: (it.x ?? 0) + ox, y: (it.y ?? 0) + oy, rot: it.rot ?? 0, wCm: it.w as number, dCm: it.d as number, hCm: 1, elevCm: 0 } });
  });
  wallPlanes([...(v.items ?? []), ...wallArtItems(v.decor ?? [])], at, kinds, ctx, rub, shopOf).forEach((x) => {
    extraMaterials.push(x.material);
    extraOptions.push(x.option);
    slots.push(x.slot);
  });
  const decorIds = stableSlotIds(decor.map((x) => ({ role: x.role ?? "декор" })));
  decor.forEach((x, k) => {
    const id = `${pre}decor:${decorIds[k]}`;
    const sk = x.sku!;
    extraOptions.push({ id: `opt:${id}`, category: "furniture", titleRu: sk.name ?? x.role ?? "Декор", titleEn: nameEnOf(sk, x.role, sk.name ?? "Decor"),
      descRu: `${Math.round(sk.w!)}×${Math.round(sk.d!)}×${Math.round(sk.h!)} см`, tier: "standard",
      price: rub(sk.price), availability: "available", roomKinds: kinds,
      asset: { kind: "mesh", meshId: sk.msid, yawDeg: sk.yaw ?? 0, wCm: sk.w, dCm: sk.d, hCm: sk.h, ...tintOf((sk as { tint?: unknown }).tint) },
      ...shopOf(sk) });
    // место — заглушка: настоящее считает `resolve.placeTabletop` от текущей опоры при каждом расчёте сцены
    slots.push({ id, roomId: at.id, category: "furniture" as const, kind: "furniture" as const, titleRu: x.role ?? "декор",
      titleEn: roleEn(x.role ?? "декор"), photoRole: x.role, tabletop: true, defaultOptionId: `opt:${id}`, optionIds: [`opt:${id}`],
      placement: { x: 0, y: 0, rot: 0, wCm: sk.w!, dCm: sk.d!, hCm: sk.h!, elevCm: 0 } });
  });
  // ЛАМПА НА КОМОДЕ (T-20261112-101): носитель — место комода варианта по номеру среди комодов (как `dependent_decor.carrier_objs`),
  // место считает `carrier-decor.placeOnCarriers` от текущего комода; исходная точка решателя — в `placement`
  const carrierSlot = (role: string, ordinal: number): string | undefined => {
    const raw = (v.items ?? []).filter((it) => baseOf(it.role) === role && it.w && it.d)[ordinal];
    const i = raw ? items.indexOf(raw) : -1;
    return i >= 0 ? ids[i] : undefined;
  };
  const topIds = stableSlotIds(onTop.map((x) => ({ role: x.role ?? "лампа" })));
  onTop.forEach((x, k) => {
    const id = `${pre}carrier:${topIds[k]}`;
    const sk = x.sku!, pl = x.place!;
    const link = carrierLink(pl, carrierSlot(pl.carrier!.role!, pl.carrier!.ordinal!));
    extraOptions.push({ id: `opt:${id}`, category: "furniture", titleRu: sk.name ?? x.role ?? "Лампа", titleEn: nameEnOf(sk, x.role, sk.name ?? "Lamp"),
      descRu: `${Math.round(sk.w!)}×${Math.round(sk.d!)}×${Math.round(sk.h!)} см`, tier: "standard",
      price: rub(sk.price), availability: "available", roomKinds: kinds,
      asset: { kind: "mesh", meshId: sk.msid, yawDeg: sk.yaw ?? 0, wCm: sk.w, dCm: sk.d, hCm: sk.h, ...tintOf((sk as { tint?: unknown }).tint) },
      ...(assetUrl(sk.img, ctx.assetBase) ? { previewUrl: assetUrl(sk.img, ctx.assetBase) } : {}), ...shopOf(sk) });
    slots.push({ id, roomId: at.id, category: "furniture" as const, kind: "furniture" as const, titleRu: x.role ?? "лампа",
      titleEn: roleEn(x.role ?? "лампа"), photoRole: x.role, defaultOptionId: `opt:${id}`, optionIds: [`opt:${id}`],
      ...(link ? { onCarrier: link } : {}),
      placement: { x: ox + pl.x!, y: oy + pl.y!, rot: 0, wCm: sk.w!, dCm: sk.d!, hCm: sk.h!, elevCm: pl.bottom_cm! } });
  });
  const lightIds = stableSlotIds(lights.map((x) => ({ role: x.role ?? "люстра" })));
  lights.forEach((x, k) => {
    const id = `${pre}ceiling:${lightIds[k]}`;
    const sk = x.sku!, hg = sk.hang!;
    // подпись — диаметр и корпус по каталогу; в сцене — Ш×Г×В по мешу (у подвесной с фото снят и шнур)
    const size = `⌀${Math.round(sk.dia ?? sk.w ?? hg.w!)}${sk.h ? ` × ${Math.round(sk.h)}` : ""} см`;
    extraOptions.push({ id: `opt:${id}`, category: "furniture", titleRu: sk.name ?? x.role ?? "Люстра", titleEn: nameEnOf(sk, x.role, sk.name ?? "Chandelier"),
      descRu: size, tier: "standard", price: rub(sk.price), availability: "available", roomKinds: kinds,
      asset: { kind: "mesh", meshId: sk.msid, yawDeg: sk.yaw ?? 0, wCm: hg.w, dCm: hg.d, hCm: hg.h, ...tintOf((sk as { tint?: unknown }).tint) },
      ...(assetUrl(sk.img, ctx.assetBase) ? { previewUrl: assetUrl(sk.img, ctx.assetBase) } : {}), ...shopOf(sk) });
    // место — как прислал решатель паспорта (оси комнаты → квартиры), низ — его же; сцена не пересчитывает
    const pl = x.place!;
    slots.push({ id, roomId: at.id, category: "furniture" as const, kind: "furniture" as const, titleRu: x.role ?? "люстра",
      titleEn: roleEn(x.role ?? "люстра"), photoRole: x.role, defaultOptionId: `opt:${id}`, optionIds: [`opt:${id}`],
      ceilingOver: { placeId: pl.slot_instance_id ?? "ceiling.chandelier#0" },
      placement: { x: ox + pl.x!, y: oy + pl.y!, rot: 0, wCm: hg.w!, dCm: hg.d!, hCm: hg.h!, elevCm: pl.bottom_cm! } });
  });
  // ШТОРЫ И ПЛЕД — УСЛОВНО, ЦВЕТОМ ТОВАРА (T-20261112-74): место и цвет — от сборки витрины, форму строит сцена
  const cloth = (v.decor ?? []).filter(isTextileDecor);
  const clothIds = stableSlotIds(cloth.map((x) => ({ role: x.role ?? "шторы" })));
  const roomOps = openings(at.geo);
  cloth.forEach((x, k) => {
    const part = textilePart(x, `${pre}textile:${clothIds[k]}`, k, { id: at.id, prefix: pre, ox, oy }, roomOps, at.geo.openings,
      { kinds, price: rub(x.sku?.price), titleEn: nameEnOf(x.sku, x.role, x.sku?.name ?? "Textile"),
        previewUrl: assetUrl(x.sku?.img, ctx.assetBase), shop: shopOf(x.sku) });
    if (!part) return;
    extraMaterials.push(part.material);
    extraOptions.push(part.option);
    slots.push(part.slot);
  });

  // СТЕНЫ И ПОЛ — СВОИ МАТЕРИАЛЫ (живая проверка 14.10, /flat 15.10): у набора витрины своей отделки нет, и движок брал на
  // оболочку первый материал каталога — фото ковра легло на стены, пол и потолок. Цвета — из паспорта отделки
  // (`finish-passport.ts`), тем же красится серверный кадр; материалы стен и пола — ПЕРВЫМИ в каталоге
  const fp = finishPassport(at.geo.finish);
  // ПОЛ И СТЕНЫ НА ВЫБОР (demo-06/07): варианты группы застройщика — опциями своего места (`opt:floor:<в>`, `opt:wall:<в>`),
  // доплата — по `settlement` группы; акцентная стена — составной частью опции стен (сторону считает `resolveScene`).
  // Группа застройщика меняет места `floor`/`wall` (`partner.optionGroup.slotIds`) — это гостиная; у остальных комнат отделка
  // — их паспорт, без доплаты (доплату за пол по комнатам застройщик пока не задаёт). Живая сцена окна — тоже только гостиная.
  const mine = pre === "";
  const choiceOf = (c?: DemoFloorChoice) => (mine && c?.variants.length ? c : undefined);
  const defOf = (c?: DemoFloorChoice) => c?.variants.find((x) => x.id === c.defaultVariantId) ?? c?.variants[0];
  const fc = choiceOf(ctx.floorChoice), wc = choiceOf(ctx.wallChoice);
  // материал паспорта соседней комнаты — со своим id: одинаковый id с другим цветом слился бы с гостиной при сборке каталога
  // нет выбора застройщика — паспортная поверхность с фактурой CC0 (`finish-textures.ts`, цвет паспорта сохраняется), иначе плоская краска
  const floorMat: Mat = defOf(fc)?.material ?? (mine ? ctx.floorMaterial : undefined)
    ?? (hasTileFloor(at.id, at.kind) && !at.geo.finish?.floor ? wetFloorMaterial(pre + "tile-floor") : undefined)   // санузел и балкон — плитка, не паркет
    ?? texturedFinish("floor", fp.floor, pre + fp.floor.id)
    ?? { id: pre + fp.floor.id, titleRu: "Пол", titleEn: "Floor", colorHex: fp.floor.colorHex, roughness: 0.7 };
  const wallMat: Mat = defOf(wc)?.material ?? (mine ? ctx.wallMaterial?.material : undefined)
    ?? texturedFinish("wall", fp.wall, pre + fp.wall.id)
    ?? { id: pre + fp.wall.id, titleRu: "Стены", titleEn: "Walls", colorHex: fp.wall.colorHex, roughness: 0.95 };
  extraMaterials.unshift(wallMat, floorMat);
  const seen = new Set([wallMat.id, floorMat.id]);
  const addMat = (m?: Mat) => { if (m && !seen.has(m.id)) { seen.add(m.id); extraMaterials.push(m); } };
  const accentOf = (a?: { material: Mat; anchor: "behind-sofa" | "behind-focal" }) => (a ? (addMat(a.material), { accent: { materialId: a.material.id, anchor: a.anchor } }) : {});
  for (const [surface, category, base, choice] of [["floor", "flooring", floorMat, fc], ["wall", "walls", wallMat, wc]] as const) {
    if (choice) {
      for (const v of choice.variants) {
        addMat(v.material);
        extraOptions.push({ id: finishOptionId(surface, v.id), category, titleRu: v.titleRu, titleEn: v.titleEn, tier: v.price > 0 ? "standard" : "base",
          price: v.price, settlement: choice.settlement, availability: "available", roomKinds: kinds,
          asset: { kind: "material", materialId: v.material.id, ...accentOf(v.accent) },
          ...(v.material.previewUrl ? { previewUrl: String(v.material.previewUrl) } : {}) });
      }
    } else {
      const live = mine && surface === "wall" ? accentOf(ctx.wallMaterial ? ctx.wallMaterial.accent : accentWallFor(ctx.accentStyle ?? v.style)) : {};   // стены застройщика (devWall) — его выбор, акцент по стилю не добавляем
      extraOptions.push({ id: `opt:${pre}${surface}`, category, titleRu: surface, titleEn: surface, tier: "standard", price: 0,
        availability: "available", roomKinds: kinds, asset: { kind: "material", materialId: base.id, ...live } });
    }
    slots.push({ id: pre + surface, roomId: at.id, category, kind: "surface", surface, titleRu: surface === "wall" ? "Стены" : "Пол",
      titleEn: surface === "wall" ? "Walls" : "Floor",
      defaultOptionId: choice ? finishOptionId(surface, defOf(choice)!.id) : `opt:${pre}${surface}`,
      optionIds: choice ? choice.variants.map((v) => finishOptionId(surface, v.id)) : [`opt:${pre}${surface}`] });
  }

  const cameras = (v.cams ?? []).filter((c) => c.x !== undefined && c.y !== undefined).map((c, k) => ({ id: `${pre}cam${k + 1}`, roomId: at.id,
    titleRu: `Ракурс ${k + 1}`, x: (c.x as number) + ox, y: (c.y as number) + oy, rot: c.rot ?? 0, fov: c.fov ?? 72, ...(c.pose ? { pose: c.pose } : {}),
    ...(typeof c.pshift === "number" ? { pshift: c.pshift } : {}), ...(c.crop ? { crop: c.crop } : {}) }));

  const itemOptions = items.map((it, i) => ({ it, i })).filter(({ i }) => !inGroup.has(i) || i === chairGroup[0]).map(({ it, i }) => ({
      id: defaultOf(i),
      category: "furniture" as const,
      titleRu: it.sku?.name ?? it.role ?? "Предмет",
      titleEn: nameEnOf(it.sku, it.role, it.sku?.name ?? it.role ?? "Item"),
      descRu: `${Math.round(it.w as number)}×${Math.round(captionDepth(it) as number)}×${Math.round(it.h as number)} см`,
      // Мебель витрины в цену квартиры не входит: это покупка за счёт сертификата/доплаты, поэтому
      // ступень «стандарт» и настоящая цена товара — иначе «выбрано на» в 3D было бы всегда 0.
      tier: "standard" as const,
      price: rub(it.sku?.price),
      ...packOf(it.sku?.pack),
      packKey: keyOf(it),
      ...(it.sku?.img ? { previewUrl: assetUrl(it.sku.img, ctx.assetBase) } : {}),
      availability: "available" as const,
      roomKinds: kinds,
      asset: isBox(it) ? { kind: "kit" as const, kit: "box" as const, materials: {}, features: [baseOf(it.role)] } : {
        kind: "mesh" as const,
        // Ссылку не кладём: `meshUrl()` сам возьмёт лёгкую runtime-копию, а её нет — исходник
        // галереи по meshId. Своя ссылка отключила бы этот выбор.
        meshId: it.sku?.msid as string,
        // разворот фронта модели — тот же, что у 3D-сцены демо (`orient.json` + ручные поправки, `flat215_demo.annotate_yaw`)
        yawDeg: it.sku?.yaw ?? 0,
        wCm: it.w as number,
        dCm: it.d as number,
        hCm: it.h as number,
        // цветовой вариант на модели семейства — подкраской (demo-02 приёмка 16.10 п.11б)
        ...tintOf(it.sku?.tint),
      },
      // Ссылка в магазин — ПАРТНЁРСКАЯ, прямо как на витрине: иначе теряется комиссия (ADR-0016).
      ...shopOf(it.sku),
  }));

  return { slots, options: [...itemOptions, ...extraOptions, ...feedOptions.values()], materials: extraMaterials, cameras };
}

/**
 * Коллекция покупателя (план b2b-05) → вариант витрины для того же моста в 3D. Предметы коллекции — в той же форме,
 * что предметы варианта; цены — ТЕКУЩИЕ (`lib/collections/prices.ts`), пропавший с витрины товар остаётся на месте, но
 * в сумму не входит; разворот модели — из вариантов витрины по msid (как у `flat215_demo.annotate_yaw`).
 */
export function collectionAsVariant(
  data: DemoData,
  coll: { baseVariant: string; style?: string; items: DemoItem[] },
  prices: Record<string, { price: number | null; unavailable: boolean }>,
  /** sid → английское название текущей витрины (`priceIndex` → `nameEn`): коллекция хранит только русское (demo-31). */
  namesEn?: ReadonlyMap<string, string>,
): DemoData {
  const yaw = new Map<string, number>();
  for (const v of data.variants ?? []) for (const it of v.items ?? []) if (it.sku?.msid && it.sku.yaw !== undefined) yaw.set(it.sku.msid, it.sku.yaw);
  const items = coll.items.map((it) => {
    if (!it.sku) return it;
    const cur = it.sku.sid ? prices[it.sku.sid] : undefined;
    const price = cur && !cur.unavailable && cur.price !== null ? cur.price : cur?.unavailable ? 0 : it.sku.price;
    const y = it.sku.msid ? yaw.get(it.sku.msid) : undefined;
    const en = it.sku.sid ? namesEn?.get(it.sku.sid) : undefined;
    return { ...it, sku: { ...it.sku, price, ...(y !== undefined ? { yaw: y } : {}), ...(en ? { name_en: en } : {}) } };
  });
  return { ...data, variants: [{ id: coll.baseVariant, title: coll.style, style: coll.style, items }] };
}
