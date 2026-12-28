import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { workerFotoStatusIn } from "@/contracts/trial-foto";
import { AUTO_RULES, pickAutoRooms } from "@/lib/trial/auto-photos-pick";
import { fonRules } from "@/lib/trial/auto-photos-fon";
import { fonFotoOn, queueSiteOn } from "@/lib/trial/fon-switch";
import { FOTO_CODES, fotoReason } from "@/lib/trial/foto-prichiny";

// Z177 зона Е без базы: единый словарь причин, «все пригодные комнаты» (лимит 3 снят, порядок гостиная → спальни → прочие), очередь сайта — запасная за выключателем, схема отчёта воркера.
// Состояние комнат по версиям на настоящей Postgres — `foto-actual-db.test.ts`.

describe("словарь причин «кадра нет» — один на оба пути заказа", () => {
  const USED = ["no_active_variant", "no_furniture", "no_cams", "max_rooms", "bad_bundle", "tour_cap", "daily_cap", "retry_cap", "no_product_sheet", "no_credits",
    "not_furnished", "page_closed", "off", "camera_outside", "camera_near_furniture", "camera_view", "bad_item", "inputs_missing", "no_model", "partner_lane", "render_failed"];
  it("каждый код, который ставят TS-очередь и Python-воркер, есть в словаре с текстом RU и EN", () => {
    for (const c of USED) {
      const r = fotoReason(c);
      expect([c, r.code]).toEqual([c, c]);
      expect(r.ru.length).toBeGreaterThan(10);
      expect(r.en.length).toBeGreaterThan(10);
    }
    expect(FOTO_CODES.length).toBeGreaterThanOrEqual(USED.length);
  });
  it("неизвестный код и мусор — unknown (причину не выдумываем, пустого текста нет)", () => {
    for (const bad of ["что-то-новое", "", null, undefined, "A".repeat(50), "x'; drop"]) {
      const r = fotoReason(bad as never);
      expect(r.code).toBe("unknown");
      expect(r.ru).not.toBe("");
    }
  });
  it("кто исправит и есть ли траты: камера — агент (без трат), потолки — система", () => {
    expect(fotoReason("camera_view")).toMatchObject({ who: "agent", retry: true, spend: false });
    expect(fotoReason("tour_cap")).toMatchObject({ who: "system", retry: false, spend: true });
  });
  it("коды Python-воркера из `render_foto.py` (KAMERA_TEKST → camera_*) есть в словаре", () => {
    const src = readFileSync("tools/floorplan/etazhi/render_foto.py", "utf8");
    const block = src.slice(src.indexOf("KAMERA_TEKST = {"), src.indexOf("def kamery_otkaz"));
    const kinds = [...block.matchAll(/^\s+'(\w+)': \('/gm)].map((m) => m[1]!);
    expect(kinds.sort()).toEqual(["near_furniture", "outside", "view"]);
    for (const k of kinds) expect(fotoReason(`camera_${k}`).code).toBe(`camera_${k}`);
  });
});

describe("«все пригодные комнаты»: лимит 3 снят, порядок гостиная → спальни по площади → прочие", () => {
  const ROOMS = [["study", "cabinet", 6], ["bedroom-1", "bedroom", 12], ["living", "living", 20], ["bedroom-2", "bedroom", 15], ["bedroom-3", "bedroom", 9], ["bedroom-4", "bedroom", 8], ["kitchen", "kitchen", 9]] as const;
  const cam = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
  const geo = { w: 400, d: 300, openings: [] };
  const bundle = {
    rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
    apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: "ready", photo_ok: kind !== "kitchen" })),
    variants: ROOMS.map(([r]) => ({ id: `${r}-s`, room_id: r, style: "scandi", style_id: "scandi", items: [{ role: "диван", x: 1, y: 1, rot: 0, w: 200, d: 90, h: 80, sku: { sid: "1_a" } }], cams: cam(10), room_size: { w: 400, d: 300 } })),
    trial: { panels: [{ rooms: ROOMS.map(([id, , areaM2]) => ({ id, areaM2 })) }] },
  };
  it("в файле правил: fon_max_rooms null (без лимита), fon_all_kinds true; правила «фото сразу» — Infinity и все виды", () => {
    expect(AUTO_RULES.fon_max_rooms).toBeNull();
    expect(AUTO_RULES.fon_all_kinds).toBe(true);
    expect(fonRules()).toMatchObject({ max_rooms: Number.POSITIVE_INFINITY, all_kinds: true });
    expect(fonRules({ ...AUTO_RULES, fon_max_rooms: 2 }).max_rooms).toBe(2);              // число — прежнее ограничение, как было
    expect(fonRules({ ...AUTO_RULES, fon_max_rooms: undefined }).max_rooms).toBe(3);      // нет поля — 3, как было (ошибка в файле лимит не снимает)
    expect(AUTO_RULES.max_rooms).toBe(5);                                                  // обычный путь подтверждения не тронут
  });
  it("«фото сразу» берёт все 6 пригодных комнат (кухня без права — нет): гостиная, спальни по площади 15/12/9/8, кабинет последним", () => {
    const { picks, refused } = pickAutoRooms(bundle, fonRules());
    expect(picks.map((p) => p.roomId)).toEqual(["living", "bedroom-2", "bedroom-1", "bedroom-3", "bedroom-4", "study"]);
    expect(refused).toEqual([]);
  });
  it("обычный путь (подтверждение) как был: только гостиная и спальни, не больше 5", () => {
    const { picks, refused } = pickAutoRooms(bundle, AUTO_RULES);
    expect(picks.map((p) => p.roomId)).toEqual(["living", "bedroom-2", "bedroom-1", "bedroom-3", "bedroom-4"]);
    expect(refused).toEqual([]);
    expect(pickAutoRooms(bundle, { ...AUTO_RULES, max_rooms: 3 }).refused.map((r) => [r.room, r.code])).toEqual([["bedroom-3", "max_rooms"], ["bedroom-4", "max_rooms"]]);
  });
});

describe("очередь сайта — запасной путь за выключателем `ochered_sajta`", () => {
  it("в файле выключено (основной путь — Salad): «фото сразу» очереди сайта не ставит, даже при foto_srazu=true и пути Этажей", () => {
    const file = JSON.parse(readFileSync("tools/floorplan/etazhi/rules/render-foto.json", "utf8")) as Record<string, unknown>;
    expect(file.ochered_sajta).toBe(0);
    expect(queueSiteOn()).toBe(false);
    expect(fonFotoOn("etazhi")).toBe(false);
  });
  it("включается только числом 1; остальное — выкл; путь не Этажей — выкл в любом случае", () => {
    expect(queueSiteOn({ ochered_sajta: 1 })).toBe(true);
    for (const v of [0, "1", true, null, undefined]) expect(queueSiteOn({ ochered_sajta: v })).toBe(false);
    expect(fonFotoOn("etazhi", { foto_srazu: true }, { ochered_sajta: 1 })).toBe(true);
    expect(fonFotoOn("legacy", { foto_srazu: true }, { ochered_sajta: 1 })).toBe(false);
    expect(fonFotoOn("etazhi", { foto_srazu: false }, { ochered_sajta: 1 })).toBe(false);
  });
});

describe("отчёт воркера о комнатах — схема", () => {
  const id = "A".repeat(22), bundleSha = "a".repeat(64);
  it("принимает queued/refused/failed с кодом, ключами кадров, предметами без модели; отвергает ready (его определяет сайт), мусорный код, чужой id", () => {
    expect(workerFotoStatusIn.safeParse({ id, bundleSha, cause: "fon", rooms: [{ room: "living", state: "queued", variants: ["living-s"], frameKeys: ["k"], reused: true, executor: "salad" },
      { room: "b1", state: "refused", code: "camera_view" }, { room: "b2", state: "failed", code: "render_failed", noModel: ["Диван"] }] }).success).toBe(true);
    expect(workerFotoStatusIn.safeParse({ id, bundleSha, rooms: [{ room: "living", state: "ready" }] }).success).toBe(false);
    expect(workerFotoStatusIn.safeParse({ id, bundleSha, rooms: [{ room: "living", state: "refused", code: "Плохой Код" }] }).success).toBe(false);
    expect(workerFotoStatusIn.safeParse({ id: "короткий", bundleSha, rooms: [] }).success).toBe(false);
    expect(workerFotoStatusIn.safeParse({ id, bundleSha: "z", rooms: [] }).success).toBe(false);
    expect(workerFotoStatusIn.safeParse({ id, bundleSha, rooms: Array.from({ length: 41 }, (_, i) => ({ room: `r${i}`, state: "queued" })) }).success).toBe(false);
  });
});
