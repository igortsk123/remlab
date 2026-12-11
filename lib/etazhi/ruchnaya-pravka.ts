// Ручная правка комнаты листа: название и/или площадь (T-20261211-nazvanie-ploshchad, владелец TG 5237/5284). Чистая функция без файлов и сети:
// (план и сборка версии, накопленные правки, запрос) → новые план и сборка, список изменённого, накопленные правки.
// Меняется ТОЛЬКО подпись: `name` и площадь комнаты. Тип комнаты (`kind`), контур, стены, проёмы, мебель — как были, байт в байт.
// Площади других комнат (пересчёт примерных) приходят готовыми от страницы — её модуль `lib/trial/areas-approx.ts` и сервер не расходятся.

import type { DorabotkaIzmenenie, DorabotkaPravka, DorabotkaRuchnaya } from "@/contracts/etazhi-dorabotka";

type Rec = Record<string, unknown>;
export type Sborka = { plan: Rec; result: Rec };
export type Pravit = Pick<DorabotkaRuchnaya, "komnata" | "name" | "ploshchad" | "drugie" | "kak_bylo">;
export type Pravlena = { plan: Rec; result: Rec; izmeneniya: DorabotkaIzmenenie[]; pravki: DorabotkaPravka[] };
export type Otkaz = "net_komnaty" | "net_izmeneniya" | "net_pravki";

/** Площадь, которую правил человек (значение `area_by`, как в `ploshchadi-primernye.json`). */
export const OT_CHELOVEKA = "человек";

const isRec = (x: unknown): x is Rec => !!x && typeof x === "object" && !Array.isArray(x);
const num = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
export const komnatySborki = (r: Rec): Rec[] =>
  (Array.isArray(r.panels) ? r.panels : []).flatMap((p) => (isRec(p) && Array.isArray(p.rooms) ? p.rooms.filter(isRec) : []));
const priblizitelnaya = (r: Rec): boolean => (typeof r.area_approx === "boolean" ? r.area_approx : Array.isArray(r.flags) && r.flags.includes("area_approx"));
const snimok = (r: Rec): DorabotkaPravka["bylo"] => ({
  name: typeof r.name === "string" ? r.name : "", areaM2: num(r.areaM2) ? r.areaM2 : null, area_approx: priblizitelnaya(r), area_by: typeof r.area_by === "string" ? r.area_by : null,
});
const takZhe = (a: DorabotkaPravka["bylo"], b: DorabotkaPravka["bylo"]): boolean => a.name === b.name && a.areaM2 === b.areaM2 && a.area_approx === b.area_approx;

/** Комната плана для комнаты сборки `pL-rR`: этаж L, комната R по порядку (так сборщик листа нумерует). */
function komnataPlana(plan: Rec, komnata: string): Rec | null {
  const m = /^p(\d+)-r(\d+)$/.exec(komnata);
  const lv = m && Array.isArray(plan.levels) ? plan.levels[Number(m[1])] : null;
  const r = m && isRec(lv) && Array.isArray(lv.rooms) ? lv.rooms[Number(m[2])] : null;
  return isRec(r) ? r : null;
}
const etazhPlana = (plan: Rec, komnata: string): string => {
  const lv = Array.isArray(plan.levels) ? plan.levels[Number(/^p(\d+)/.exec(komnata)?.[1])] : null;
  return isRec(lv) && typeof lv.id === "string" ? lv.id.slice(0, 80) : "L0";
};

function postavit(r: Rec, s: DorabotkaPravka["bylo"]): void {
  r.name = s.name;
  if (s.areaM2 === null) delete r.areaM2; else r.areaM2 = s.areaM2;
  r.area_approx = s.area_approx;
  if (s.area_by === null) delete r.area_by; else r.area_by = s.area_by;
}

export function pravit(baza: Sborka, bazovye: DorabotkaPravka[], p: Pravit): Pravlena | { error: Otkaz } {
  const plan = structuredClone(baza.plan) as Rec;
  const result = structuredClone(baza.result) as Rec;
  const vse = komnatySborki(result);
  const cel = vse.find((r) => r.id === p.komnata);
  if (!cel) return { error: "net_komnaty" };
  const celPlana = komnataPlana(plan, p.komnata);
  const bylo = new Map(bazovye.map((x) => [x.komnata, x.bylo]));
  const do_ = new Map(vse.map((r) => [String(r.id), snimok(r)]));

  if (p.kak_bylo) {
    const prezhnee = bylo.get(p.komnata);
    if (!prezhnee) return { error: "net_pravki" };
    const seichas = snimok(cel), ploshchadMenyalas = seichas.areaM2 !== prezhnee.areaM2 || seichas.area_approx !== prezhnee.area_approx;
    postavit(cel, prezhnee);
    if (celPlana) { celPlana.name = prezhnee.name; if (prezhnee.areaM2 !== null) celPlana.area = prezhnee.areaM2; }
    // площади, которые страница пересчитала вслед за человеком (не правленные им самим), возвращаются, только если вернулась площадь комнаты:
    // правка одного имени соседей не трогала, и их примерные площади (от других правок человека) остаются. Названия других комнат не трогаем
    if (ploshchadMenyalas) {
      for (const r of vse) {
        const b = bylo.get(String(r.id));
        if (r !== cel && b && r.area_by !== OT_CHELOVEKA) postavit(r, { ...b, name: typeof r.name === "string" ? r.name : b.name });
      }
    }
  } else {
    if (p.name !== undefined) {
      cel.name = p.name;
      if (celPlana) celPlana.name = p.name;
    }
    if (p.ploshchad !== undefined) {
      cel.areaM2 = p.ploshchad;
      cel.area_approx = false;
      cel.area_by = OT_CHELOVEKA;
      if (celPlana) celPlana.area = p.ploshchad;
      for (const d of p.drugie ?? []) {
        const r = vse.find((x) => x.id === d.komnata);
        // площадь, которую человек поправил сам (в другой вкладке), чужим пересчётом не затирается
        if (r && r !== cel && r.area_by !== OT_CHELOVEKA) { r.areaM2 = d.ploshchad; r.area_approx = d.primernaya; }
      }
    }
  }

  const izmeneniya: DorabotkaIzmenenie[] = [];
  const pravki: DorabotkaPravka[] = [];
  for (const r of vse) {
    const id = String(r.id), seichas = snimok(r), nachalo = do_.get(id)!, prezhnee = bylo.get(id) ?? nachalo;
    if (!takZhe(seichas, nachalo)) {
      const vidy: DorabotkaIzmenenie["vid"][] = [];
      if (seichas.name !== nachalo.name) vidy.push("podpis");
      if (seichas.areaM2 !== nachalo.areaM2 || seichas.area_approx !== nachalo.area_approx) vidy.push("ploshchad");
      for (const vid of vidy) izmeneniya.push({ uroven: etazhPlana(plan, id), vid, chto: "izmeneno", v_ramke: r === cel, bylo: null, stalo: null });
    }
    if (!takZhe(seichas, prezhnee)) {
      pravki.push({ komnata: id, name: seichas.name, areaM2: seichas.areaM2, area_approx: seichas.area_approx, area_by: seichas.area_by, bylo: prezhnee });
    }
  }
  if (!izmeneniya.length) return { error: "net_izmeneniya" };
  return { plan, result, izmeneniya, pravki };
}

/** Короткое описание правки для истории версий («Название: Гостиная → Спальня; площадь 17,3 → 21,4 м²»). */
export function opisanie(do_: Sborka, posle: Sborka, komnata: string, kakBylo = false): string {
  const stara = komnatySborki(do_.result).find((r) => r.id === komnata), nova = komnatySborki(posle.result).find((r) => r.id === komnata);
  if (!stara || !nova) return "Правка комнаты";
  const m2 = (v: unknown): string => (num(v) ? String(v).replace(".", ",") : "—");
  const chasti: string[] = [];
  if (stara.name !== nova.name) chasti.push(`Название: ${String(stara.name ?? "—")} → ${String(nova.name ?? "—")}`);
  if (stara.areaM2 !== nova.areaM2) chasti.push(`площадь ${m2(stara.areaM2)} → ${m2(nova.areaM2)} м²`);
  return ((kakBylo ? "Как было: " : "") + (chasti.join("; ") || "правка комнаты")).slice(0, 300);
}
