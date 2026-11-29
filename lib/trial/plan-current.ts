// План Этажей для бродилки «Пройтись в 3D» ТЕКУЩЕЙ версии тура (T-try-brodilka-versiya; директор 29.11: «в 3D Комната 1 ~13.2, в 2D Room 1 14.59»).
// Файл `<id>.plan.json` пишет воркер как прочитал агент; правка комнаты и таблицы его не трогает (`tools/floorplan/room_edits.py` меняет только пакет
// страницы), поэтому имена и площади в нём устаревают, а язык к ним не применяется. 2D берёт их из текущего пакета (`apartment_rooms[].titleRu/titleEn`,
// `areaM2`; `trial.panels[].rooms[]` — запасной источник). Здесь при ОТДАЧЕ те же имена (на языке страницы) и те же площади кладутся в копию плана —
// одно правило для любого задания, без ID; файл на диске не меняется. Комната плана `levels[i].rooms[j]` ↔ комната панели `p{i}` с `src_id = p{i}-r{j}`
// (как `planFacts` в `repo-owner-plan.ts`) ↔ комната страницы по `id`. Контуры и стены не трогаем: у правленой комнаты 2D масштабирует контур, а стены
// стоят (`room_edits.py`), окна и двери после правок уже в самом плане (С4).

import type { TrialLang } from "@/lib/trial/i18n";

const UNIT_CM: Record<string, number> = { cm: 1, m: 100, mm: 0.1 };   // = repo-owner-plan.ts / plan_edits.py

type Named = { name?: unknown; titleRu?: unknown; titleEn?: unknown; areaM2?: unknown };
type PageBundle = {
  apartment_rooms?: (Named & { id?: unknown })[];
  trial?: { panels?: { id?: unknown; rooms?: (Named & { id?: unknown; src_id?: unknown })[] }[] };
};
export type RoomNow = { name: string; areaM2: number | null };

const str = (v: unknown): string => (typeof v === "string" ? v.trim() : "");
const m2 = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null);

/** Комнаты текущей версии по id комнаты плана `p{i}-r{j}`: имя на языке страницы, площадь, как в списке комнат 2D. Пакет битый или пустой — пусто. */
export function roomsNow(bundleJson: string | null, lang: TrialLang): Map<string, RoomNow> {
  const out = new Map<string, RoomNow>();
  if (!bundleJson) return out;
  let b: PageBundle;
  try { b = JSON.parse(bundleJson) as PageBundle; } catch { return out; }
  if (!b || typeof b !== "object") return out;
  const page = new Map((Array.isArray(b.apartment_rooms) ? b.apartment_rooms : []).map((r) => [str(r?.id), r] as const));
  for (const p of Array.isArray(b.trial?.panels) ? b.trial!.panels! : []) {
    for (const r of Array.isArray(p?.rooms) ? p.rooms : []) {
      const src = r?.src_id === undefined || r?.src_id === null ? "" : String(r.src_id);
      if (!src) continue;
      const pg = page.get(str(r.id));
      const first = lang === "en" ? [pg?.titleEn, pg?.titleRu, r.name] : [pg?.titleRu, pg?.titleEn, r.name];
      const name = first.map(str).find((s) => s !== "") ?? "";
      out.set(src, { name, areaM2: m2(pg?.areaM2) ?? m2(r.areaM2) });
    }
  }
  return out;
}

/** План для бродилки: верхнее `name` — наш заголовок; имя и площадь каждой комнаты — из текущей версии (нет пакета или комнаты — как лежало). */
export function planForWalk(planText: string, bundleJson: string | null, lang: TrialLang, title: string): string {
  let plan: Record<string, unknown>;
  try {
    const p = JSON.parse(planText) as unknown;
    if (!p || typeof p !== "object" || Array.isArray(p)) return planText;   // не объект JSON (не должно быть: файл пишет сервер из проверенного plan.v1)
    plan = p as Record<string, unknown>;
  } catch {
    return planText;
  }
  const now = roomsNow(bundleJson, lang);
  const k = UNIT_CM[String(plan.units ?? "m")];
  if (now.size > 0 && Array.isArray(plan.levels)) {
    plan = { ...plan, levels: plan.levels.map((lv: unknown, i: number) => {
      const L = lv as { rooms?: unknown };
      if (!L || typeof L !== "object" || !Array.isArray(L.rooms)) return lv;
      return { ...L, rooms: L.rooms.map((r: unknown, j: number) => {
        const cur = now.get(`p${i}-r${j}`);
        if (!cur || !r || typeof r !== "object") return r;
        const next: Record<string, unknown> = { ...(r as Record<string, unknown>) };
        if (cur.name) next.name = cur.name;
        // площадь плана — в единицах плана²; число страницы — м² (обратно к `planFacts`); единицы незнакомые — площадь не трогаем
        if (cur.areaM2 !== null && k) next.area = Math.round((cur.areaM2 * 1e4) / (k * k) * 1e6) / 1e6;
        return next;
      }) };
    }) };
  }
  return JSON.stringify({ ...plan, name: title });
}
