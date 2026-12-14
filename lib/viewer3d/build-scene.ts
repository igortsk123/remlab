// Раскладка разрешённой конфигурации на объекты сцены — ЧИСТАЯ функция (без three.js),
// поэтому её гоняет vitest: именно здесь живёт склейка «кухня = корпус + техника + столешница
// + фартук», из-за которой раньше всего легче всего разъехаться 3D и фото.

import type { Apartment, Placement } from "@/contracts/apartment";
import { findRoom } from "@/contracts/apartment";
import type { Catalogue } from "@/contracts/configurator";
import type { ResolvedScene, ResolvedSurface } from "@/lib/configurator/resolve";
import { meshUrl } from "@/lib/configurator/mesh-url";
import { textileInScene, textileRenders } from "@/lib/configurator/textile";
import { autoTv, baseRole, hungLiftCm } from "@/lib/viewer3d/scene-extras";

export interface RoomSurfaces {
  floor?: ResolvedSurface;
  wall?: ResolvedSurface;
  worktop?: ResolvedSurface;
  splashback?: ResolvedSurface;
}

export type ObjectSpec =
  | {
      kind: "mesh";
      slotId: string;
      roomId: string;
      titleRu: string;
      meshId: string;
      url: string;
      /** Роль предмета («кашпо», «ваза») — по ней носителю ставится растение (`kits/plants.ts`); неизвестна — null. */
      role?: string | null;
      yawDeg: number;
      tintRgb?: [number, number, number];
      placement: Placement;
    }
  | {
      kind: "kitchen";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      level: "base" | "practical" | "comfort" | "premium";
      features: string[];
      doorMaterialId?: string;
      worktopMaterialId?: string;
      splashbackMaterialId?: string;
    }
  | {
      kind: "bathroom";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      level: "base" | "practical" | "comfort" | "premium";
      features: string[];
      vanityMaterialId?: string;
    }
  | {
      /** Мебель без модели (T-20261208-41): брусок по месту и размеру — препятствие, как и модель. */
      kind: "box";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      /** Вид предмета («ванна», «кухня-ряд», …) — по нему рисуется модель кодом (`kits/fixtures.ts`). */
      features: string[];
    }
  | {
      kind: "bed" | "wardrobe" | "rug";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      level: "base" | "practical" | "comfort" | "premium";
      features: string[];
      materialId?: string;
    }
  | {
      /**
       * Настенная плоскость стратегии `procedural_plane` (зеркало, картина; T-20261106-73): рама по габаритам товара и полотно
       * на лицевой стороне, высота подвеса — `placement.elevCm`. Не препятствие для прогулки и старта камеры (`viewer.ts`).
       */
      kind: "wall-plane";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      mirror: boolean;
      materialId?: string;
    }
  | {
      /**
       * Условная ткань (T-20261112-74): штора у окна `opening` своей комнаты (полотна той же формы, что `window-light.ts`) или
       * сложенный плед на подлокотнике; цвет — материал товара, тюль — полупрозрачный. Не препятствие и не в рамке ракурса.
       */
      kind: "textile";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      shape: "curtain" | "throw" | "pillow";
      opening?: number;
      sheer: boolean;
      /** Без геометрии: прозрачная коробка в месте формы — место ярлыка (`data/flat3d/textile.json:label`), на ней страница рисует фото и цену. */
      label?: boolean;
      materialId?: string;
    }
  | {
      /** Телевизор над тумбой — производный объект, не слот: не выбирается, не препятствие (`sceneExtras`). */
      kind: "tv";
      slotId: string;
      roomId: string;
      titleRu: string;
      placement: Placement;
      hung: boolean;
    };

/** Производные объекты сцены (ТВ над тумбой): своего слота нет — не выбираются кликом и не мешают прогулке. */
export const EXTRA_PREFIX = "@extra:";
export const isExtra = (slotId: string): boolean => slotId.startsWith(EXTRA_PREFIX);

export function surfacesByRoom(scene: ResolvedScene): Map<string, RoomSurfaces> {
  const out = new Map<string, RoomSurfaces>();
  for (const s of scene.surfaces) {
    const cur = out.get(s.roomId) ?? {};
    cur[s.surface] = s;
    out.set(s.roomId, cur);
  }
  return out;
}

/**
 * Объекты сцены. Кухня собирается из НЕСКОЛЬКИХ слотов: корпус (категория kitchen),
 * техника (appliances) и материалы столешницы/фартука — это разные покупки у застройщика,
 * но одна вещь в комнате.
 */
export function planObjects(
  a: Apartment,
  _c: Catalogue,
  scene: ResolvedScene,
  opts: { lite?: boolean } = {},
): ObjectSpec[] {
  const surfaces = surfacesByRoom(scene);
  const out: ObjectSpec[] = [];
  const kitchenByRoom = new Map<string, ObjectSpec>();

  for (const item of scene.items) {
    const room = findRoom(a, item.roomId);
    if (!room || item.unplaced) continue; // ваза без опоры: в составе есть, в сцене нет (`resolve.placeTabletop`)
    const asset = item.asset;

    if (asset.kind === "mesh") {
      out.push({
        kind: "mesh",
        slotId: item.slotId,
        roomId: item.roomId,
        titleRu: item.titleRu,
        meshId: asset.meshId,
        url: meshUrl(asset.meshId, asset.runtimeUrl, opts.lite === true),
        role: item.photoRole,
        yawDeg: asset.yawDeg,
        tintRgb: asset.tintRgb,
        placement: item.placement,
      });
      continue;
    }
    if (asset.kind !== "kit") continue;

    if (asset.kit === "kitchen") {
      const s = surfaces.get(item.roomId) ?? {};
      const existing = kitchenByRoom.get(item.roomId);
      if (existing && existing.kind === "kitchen") {
        // второй слот той же кухни (техника): доливаем признаки и материалы, не плодим корпус
        existing.features = [...new Set([...existing.features, ...asset.features])];
        existing.doorMaterialId = existing.doorMaterialId ?? asset.materials.door;
        if (item.category === "kitchen") existing.level = asset.level;
        continue;
      }
      const spec: ObjectSpec = {
        kind: "kitchen",
        slotId: item.slotId,
        roomId: item.roomId,
        titleRu: item.titleRu,
        placement: item.placement,
        level: asset.level,
        features: [...asset.features],
        doorMaterialId: asset.materials.door,
        worktopMaterialId: s.worktop?.material.id,
        splashbackMaterialId: s.splashback?.material.id,
      };
      kitchenByRoom.set(item.roomId, spec);
      out.push(spec);
      continue;
    }

    if (asset.kit === "bathroom") {
      out.push({
        kind: "bathroom",
        slotId: item.slotId,
        roomId: item.roomId,
        titleRu: item.titleRu,
        placement: item.placement,
        level: asset.level,
        features: [...asset.features],
        vanityMaterialId: asset.materials.vanity,
      });
      continue;
    }

    if (asset.kit === "box") {
      out.push({ kind: "box", slotId: item.slotId, roomId: item.roomId, titleRu: item.titleRu, placement: item.placement,
        features: [...(asset.features ?? [])] });
      continue;
    }

    if (asset.kit === "wall-plane") {
      out.push({ kind: "wall-plane", slotId: item.slotId, roomId: item.roomId, titleRu: item.titleRu, placement: item.placement,
        mirror: asset.features.includes("mirror"), materialId: asset.materials.body });
      continue;
    }

    if (asset.kit === "textile") {
      const tx = a.slots.find((s) => s.id === item.slotId)?.textile;
      if (!tx || (tx.shape === "curtain" && tx.opening === undefined)) continue;   // штора без окна — только в списке
      // форма выключена правилом `data/flat3d/textile.json` — геометрии нет; с `label` на её месте стоит МЕСТО-ЯРЛЫК (T-20261117-10:
      // страница рисует фото и цену), без него — только список и сумма
      if (!textileInScene(tx.shape)) continue;
      out.push({ kind: "textile", slotId: item.slotId, roomId: item.roomId, titleRu: item.titleRu, placement: item.placement,
        shape: tx.shape, ...(tx.opening !== undefined ? { opening: tx.opening } : {}), sheer: asset.features.includes("sheer"),
        ...(textileRenders(tx.shape) ? {} : { label: true }), materialId: asset.materials.body });
      continue;
    }

    out.push({
      kind: asset.kit === "bed" ? "bed" : asset.kit === "rug" ? "rug" : "wardrobe",
      slotId: item.slotId,
      roomId: item.roomId,
      titleRu: item.titleRu,
      placement: item.placement,
      level: asset.level,
      features: [...asset.features],
      materialId: asset.materials.body ?? asset.materials.door,
    });
  }
  return [...out, ...sceneExtras(scene, out)];
}

/**
 * Плоское на полу или стене — ковёр и настенная плоскость (зеркало, картина; T-20261106-73): ни прогулке, ни старту камеры не
 * мешает. Зеркало висит над обувницей — препятствие там уже обувница. Штора у стены и плед на диване (T-20261112-74) — так же:
 * препятствие там стена и диван.
 */
export function isFlatOnSurface(spec: ObjectSpec): boolean {
  return spec.kind === "rug" || spec.kind === "wall-plane" || spec.kind === "textile";
}

/** Шторы-товары по комнатам: номера окон, у которых декоративную штору сцены не рисуем (`window-light.ts:buildCurtains`). */
export function productCurtains(a: Apartment): Map<string, Set<number>> {
  const out = new Map<string, Set<number>>();
  for (const s of a.slots) {
    if (s.textile?.shape !== "curtain" || s.textile.opening === undefined) continue;
    if (!out.has(s.roomId)) out.set(s.roomId, new Set());
    out.get(s.roomId)!.add(s.textile.opening);
  }
  return out;
}

/**
 * Авто-ТВ над тумбой — тем же правилом, что серверный кадр (`scene-extras.ts`, план demo-05 п.9). Считается из ТЕКУЩЕЙ
 * расстановки после выбора покупателя: передвинул, заменил или убрал тумбу — телевизор следует за ней без своего
 * состояния. Подвесная тумба (по названию товара) поднимается по норме `occupancy.json` → `hung_furniture`, как на серверном кадре.
 */
export function sceneExtras(scene: ResolvedScene, specs: ObjectSpec[]): ObjectSpec[] {
  const extras: ObjectSpec[] = [];
  const rooms = [...new Set(scene.items.map((i) => i.roomId))];
  for (const roomId of rooms) {
    const items = scene.items.filter((i) => i.roomId === roomId && i.photoRole);
    // подвесная тумба любой роли висит (T-20261112-43): комод и прикроватная «подвесная» стояли на полу, как серверный кадр — тоже
    // поднятые здесь — по норме роли; ТВ-тумбу под авто-ТВ ниже уточняет `autoTv` (крупный экран → тумба ниже, T-20261112-91)
    const lifted = new Set<string>();
    for (const it of items) {
      const lift = hungLiftCm(it.photoRole ?? undefined, it.titleRu, undefined, it.placement.hCm);
      const spec = lift ? specs.find((sp) => sp.slotId === it.slotId) : undefined;
      if (spec && !spec.placement.elevCm) {
        spec.placement = { ...spec.placement, elevCm: lift };
        lifted.add(spec.slotId);
      }
    }
    const tv = autoTv(items.map((i) => ({ role: i.photoRole ?? undefined, x: i.placement.x, y: i.placement.y, rot: i.placement.rot,
      w: i.placement.wCm, d: i.placement.dCm, h: i.placement.hCm, elev: i.placement.elevCm, name: i.titleRu })));
    if (!tv) continue;
    if (tv.standElevCm !== undefined) {
      const stand = items.find((i) => baseRole(i.photoRole ?? undefined) === "тв-тумба");
      const spec = specs.find((sp) => sp.slotId === stand?.slotId);
      if (spec && (!spec.placement.elevCm || lifted.has(spec.slotId))) spec.placement = { ...spec.placement, elevCm: tv.standElevCm };
    }
    extras.push({ kind: "tv", slotId: `${EXTRA_PREFIX}tv:${roomId}`, roomId, titleRu: `Телевизор ${tv.inch}″`, hung: tv.wall,
      placement: { x: tv.x, y: tv.y, rot: tv.rot, wCm: tv.wCm, dCm: tv.dCm, hCm: tv.hCm, elevCm: tv.elevCm } });
  }
  return extras;
}

/** Сколько мешей грузится для комнаты — нужен для бюджета мобильной версии. */
export function meshCountByRoom(specs: ObjectSpec[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const s of specs) {
    if (s.kind !== "mesh") continue;
    out[s.roomId] = (out[s.roomId] ?? 0) + 1;
  }
  return out;
}
