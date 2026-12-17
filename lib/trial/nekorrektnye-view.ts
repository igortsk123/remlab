// Служебная страница «Некорректные планировки» (Z44 К14, владелец TG 6687): чистые функции показа — без диска, сети и базы.
// План версии рисуется в SVG из plan.v1 (стены, проёмы, комнаты, мебель; метры, y вниз) — тем же видом, что кадры «фото | 2D» сотни; рамки правки — поверх.

import type { NekorrektnaRecord, NekorrektnaVersiya } from "@/contracts/trial-nekorrektna";

export type { NekorrektnaRecord, NekorrektnaVersiya };

export type Ramka = { n: number; uroven: string | null; oblast_m: "ves_plan" | { x1: number; y1: number; x2: number; y2: number } };

export const PODPIS_RU: Record<NekorrektnaVersiya["podpis"], string> = { iskhodnaya: "Исходная", pervaya: "1-я исправленная", vtoraya: "2-я исправленная" };
export const NOMER_PODPIS: Record<0 | 1 | 2, NekorrektnaVersiya["podpis"]> = { 0: "iskhodnaya", 1: "pervaya", 2: "vtoraya" };

const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const esc = (s: string): string => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const r3 = (n: number): number => Math.round(n * 1000) / 1000;

/** Время по Лондону с днём недели: «ср, 17 декабря 2026, 13:55 (Лондон)». */
export function londonStamp(v: string | Date | null | undefined): string {
  if (!v) return "—";
  const d = v instanceof Date ? v : new Date(v);
  if (Number.isNaN(d.getTime())) return "—";
  const s = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/London", weekday: "short", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
  return `${s} (Лондон)`;
}

/** Рамки запроса из `trial_dorabotki.oblasti` (или `03-ramki.json`): годные — как есть, мусор отбрасывается. */
export function ramkiOf(raw: unknown): Ramka[] {
  if (!Array.isArray(raw)) return [];
  const out: Ramka[] = [];
  raw.forEach((o, i) => {
    if (!isObj(o)) return;
    const n = num(o.n) ? o.n : i + 1;
    const uroven = typeof o.uroven === "string" ? o.uroven : null;
    const m = o.oblast_m ?? o.oblast;
    if (m === "ves_plan") out.push({ n, uroven, oblast_m: "ves_plan" });
    else if (isObj(m) && num(m.x1) && num(m.y1) && num(m.x2) && num(m.y2) && m.x2 > m.x1 && m.y2 > m.y1) {
      out.push({ n, uroven, oblast_m: { x1: m.x1, y1: m.y1, x2: m.x2, y2: m.y2 } });
    }
  });
  return out;
}

/** Рамки, что привели к версии: у 1-й — рамки правки 1, у 2-й — правки 2, у исходной — нет. */
export function ramkiVersii(rec: NekorrektnaRecord, nomer: 0 | 1 | 2): Ramka[] {
  if (nomer === 0) return [];
  return ramkiOf(rec.snimok.dorabotki.find((d) => d.nomer === nomer)?.oblasti);
}

export type VersiyaCard = { nomer: 0 | 1 | 2; podpis: string; version: number | null; plan_path: string | null; derzhal: boolean; ramki: Ramka[]; izZhurnala: boolean };

/** Всегда три карточки (исходная, 1-я, 2-я): нет версии — `plan_path: null` (страница рисует серую заглушку). */
export function versiiCards(rec: NekorrektnaRecord): VersiyaCard[] {
  const held = rec.vybrano_nomer ?? rec.snimok.vybrano_nomer ?? null;
  return ([0, 1, 2] as const).map((nomer) => {
    const v = rec.snimok.versii.find((x) => x.nomer === nomer);
    return { nomer, podpis: PODPIS_RU[NOMER_PODPIS[nomer]], version: v?.version ?? null, plan_path: v?.plan_path ?? null, derzhal: held === nomer && !!v, ramki: v ? ramkiVersii(rec, nomer) : [], izZhurnala: v?.istochnik === "zhurnal" };
  });
}

// ── SVG плана ────────────────────────────────────────────────────────────────────────────────────────────

type Pt = [number, number];
const pt = (v: unknown): Pt | null => (Array.isArray(v) && v.length >= 2 && num(v[0]) && num(v[1]) ? [v[0], v[1]] : null);
type Level = { id: string; walls: { id: string; a: Pt; b: Pt; t: number; exterior: boolean }[]; openings: Record<string, unknown>[]; rooms: Record<string, unknown>[]; furniture: Record<string, unknown>[] };

/** plan.v1 → этажи; не план (пакет страницы, пусто, мусор) — null. */
export function parsePlan(text: string | null): Level[] | null {
  if (!text) return null;
  let d: unknown;
  try { d = JSON.parse(text); } catch { return null; }
  if (!isObj(d) || !Array.isArray(d.levels) || !d.levels.length) return null;
  const out: Level[] = [];
  d.levels.forEach((l, i) => {
    if (!isObj(l)) return;
    const walls = (Array.isArray(l.walls) ? l.walls : []).flatMap((w): Level["walls"] => {
      if (!isObj(w)) return [];
      const a = pt(w.from), b = pt(w.to);
      return a && b ? [{ id: String(w.id ?? ""), a, b, t: num(w.thickness) && w.thickness > 0 ? w.thickness : 0.15, exterior: w.kind === "exterior" }] : [];
    });
    out.push({
      id: typeof l.id === "string" ? l.id : `L${i}`, walls,
      openings: (Array.isArray(l.openings) ? l.openings : []).filter(isObj),
      rooms: (Array.isArray(l.rooms) ? l.rooms : []).filter(isObj),
      furniture: (Array.isArray(l.furniture) ? l.furniture : []).filter(isObj),
    });
  });
  return out.length ? out : null;
}

function bbox(l: Level): [number, number, number, number] | null {
  const xs: number[] = [], ys: number[] = [];
  for (const w of l.walls) { xs.push(w.a[0], w.b[0]); ys.push(w.a[1], w.b[1]); }
  for (const r of l.rooms) for (const p of Array.isArray(r.polygon) ? r.polygon : []) { const q = pt(p); if (q) { xs.push(q[0]); ys.push(q[1]); } }
  return xs.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : null;
}

function ramkaSvg(r: Ramka, box: [number, number, number, number], fs: number): string {
  const o = r.oblast_m === "ves_plan" ? { x1: box[0], y1: box[1], x2: box[2], y2: box[3] } : r.oblast_m;
  const dash = r.oblast_m === "ves_plan" ? ` stroke-dasharray="${r3(fs * 0.9)} ${r3(fs * 0.5)}"` : "";
  const w = o.x2 - o.x1, bx = o.x1 + fs * 0.9, by = o.y1 + fs * 0.9;
  return `<g class="ramka" data-ramka="${r.n}"><rect x="${r3(o.x1)}" y="${r3(o.y1)}" width="${r3(w)}" height="${r3(o.y2 - o.y1)}" fill="#e0482b" fill-opacity="0.10" stroke="#e0482b" stroke-width="${r3(fs * 0.14)}"${dash}/>`
    + `<circle cx="${r3(bx)}" cy="${r3(by)}" r="${r3(fs * 0.8)}" fill="#e0482b"/><text x="${r3(bx)}" y="${r3(by + fs * 0.34)}" font-size="${r3(fs * 1.05)}" text-anchor="middle" fill="#fff" font-weight="700">${r.n}</text></g>`;
}

function openingSvg(o: Record<string, unknown>, walls: Map<string, Level["walls"][number]>, fs: number): string {
  const w = walls.get(String(o.wall ?? ""));
  if (!w || !num(o.offset) || !num(o.width) || o.width <= 0) return "";
  const dx = w.b[0] - w.a[0], dy = w.b[1] - w.a[1], len = Math.hypot(dx, dy);
  if (len < 1e-6) return "";
  const ux = dx / len, uy = dy / len;
  const p1: Pt = [w.a[0] + ux * o.offset, w.a[1] + uy * o.offset], p2: Pt = [p1[0] + ux * o.width, p1[1] + uy * o.width];
  const gap = `<line x1="${r3(p1[0])}" y1="${r3(p1[1])}" x2="${r3(p2[0])}" y2="${r3(p2[1])}" stroke="#faf7f2" stroke-width="${r3(w.t + 0.03)}"/>`;
  if (o.type === "window") {
    return gap + `<line x1="${r3(p1[0])}" y1="${r3(p1[1])}" x2="${r3(p2[0])}" y2="${r3(p2[1])}" stroke="#5aa0c8" stroke-width="${r3(Math.max(w.t * 0.35, fs * 0.12))}"/>`;
  }
  // дверь: полотно от петли под прямым углом и дуга поворота; сторона — по `opens_to` (left/right от направления стены)
  const hingeStart = o.hinge !== "end";
  const h = hingeStart ? p1 : p2, free = hingeStart ? p2 : p1;
  const side = o.opens_to === "right" ? 1 : -1;
  const nx = -uy * side, ny = ux * side;
  const tip: Pt = [h[0] + nx * o.width, h[1] + ny * o.width];
  const sweep = (hingeStart ? 1 : -1) * side === 1 ? 0 : 1;
  return gap + `<line x1="${r3(h[0])}" y1="${r3(h[1])}" x2="${r3(tip[0])}" y2="${r3(tip[1])}" stroke="#8a6d5c" stroke-width="${r3(fs * 0.1)}"/>`
    + `<path d="M ${r3(tip[0])} ${r3(tip[1])} A ${r3(o.width)} ${r3(o.width)} 0 0 ${sweep} ${r3(free[0])} ${r3(free[1])}" fill="none" stroke="#8a6d5c" stroke-width="${r3(fs * 0.06)}"/>`;
}

function levelSvg(l: Level, ramki: Ramka[], ariaLabel: string): string {
  const box = bbox(l);
  if (!box) return "";
  const size = Math.max(box[2] - box[0], box[3] - box[1], 1);
  const fs = size / 42;
  const pad = fs * 2.5;
  const vx = box[0] - pad, vy = box[1] - pad, vw = box[2] - box[0] + pad * 2, vh = box[3] - box[1] + pad * 2;
  const parts: string[] = [];
  for (const r of l.rooms) {
    const poly = (Array.isArray(r.polygon) ? r.polygon : []).map(pt).filter((p): p is Pt => !!p);
    if (poly.length < 3) continue;
    parts.push(`<polygon points="${poly.map((p) => `${r3(p[0])},${r3(p[1])}`).join(" ")}" fill="#efe6d8" stroke="none"/>`);
  }
  for (const f of l.furniture) {
    const c = pt(f.center), s = pt(f.size);
    if (!c || !s) continue;
    const rot = num(f.rotation) ? f.rotation : 0;
    parts.push(`<rect x="${r3(c[0] - s[0] / 2)}" y="${r3(c[1] - s[1] / 2)}" width="${r3(s[0])}" height="${r3(s[1])}" fill="#fff" fill-opacity="0.7" stroke="#b9a78f" stroke-width="${r3(fs * 0.07)}" transform="rotate(${rot} ${r3(c[0])} ${r3(c[1])})"/>`);
  }
  for (const w of l.walls) {
    parts.push(`<line x1="${r3(w.a[0])}" y1="${r3(w.a[1])}" x2="${r3(w.b[0])}" y2="${r3(w.b[1])}" stroke="${w.exterior ? "#2a2522" : "#5b514a"}" stroke-width="${r3(w.t)}"/>`);
  }
  const byId = new Map(l.walls.map((w) => [w.id, w]));
  for (const o of l.openings) parts.push(openingSvg(o, byId, fs));
  for (const r of l.rooms) {
    const poly = (Array.isArray(r.polygon) ? r.polygon : []).map(pt).filter((p): p is Pt => !!p);
    if (poly.length < 3) continue;
    const cx = poly.reduce((s, p) => s + p[0], 0) / poly.length, cy = poly.reduce((s, p) => s + p[1], 0) / poly.length;
    const name = typeof r.name === "string" ? r.name : "";
    const area = num(r.area) ? `${String(r.area).replace(".", ",")} м²` : "";
    if (name) parts.push(`<text x="${r3(cx)}" y="${r3(cy)}" font-size="${r3(fs)}" text-anchor="middle" fill="#2a2522" font-weight="600">${esc(name)}</text>`);
    if (area) parts.push(`<text x="${r3(cx)}" y="${r3(cy + fs * 1.2)}" font-size="${r3(fs * 0.85)}" text-anchor="middle" fill="#8a6d5c">${esc(area)}</text>`);
  }
  for (const r of ramki) parts.push(ramkaSvg(r, box, fs));
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${r3(vx)} ${r3(vy)} ${r3(vw)} ${r3(vh)}" role="img" aria-label="${esc(ariaLabel)}" data-level="${esc(l.id)}" preserveAspectRatio="xMidYMid meet">${parts.join("")}</svg>`;
}

/** SVG-страницы плана версии: по одному на этаж; рамка рисуется на этаже `uroven` (null — на первом). Не план — null (страница пишет «план не читается»). */
export function planSvgs(planText: string | null, ramki: Ramka[], ariaLabel: string): { level: string; svg: string }[] | null {
  const levels = parsePlan(planText);
  if (!levels) return null;
  const out = levels.map((l, i) => ({ level: l.id, svg: levelSvg(l, ramki.filter((r) => (r.uroven === null ? i === 0 : r.uroven === l.id)), ariaLabel) })).filter((x) => x.svg);
  return out.length ? out : null;
}

// ── журнал правки ────────────────────────────────────────────────────────────────────────────────────────

/** Рамка словами: «№1 · 2,3×1,8 м · (4,99; 7,92)» или «весь план». */
export function ramkaText(r: Ramka): string {
  if (r.oblast_m === "ves_plan") return `№${r.n} · весь план`;
  const f = (n: number) => String(Math.round(n * 100) / 100).replace(".", ",");
  const o = r.oblast_m;
  return `№${r.n} · ${f(o.x2 - o.x1)}×${f(o.y2 - o.y1)} м · от (${f(o.x1)}; ${f(o.y1)})${r.uroven ? ` · этаж ${r.uroven}` : ""}`;
}

const SOST_RU: Record<string, string> = { net: "не заказывали", ochered: "в очереди", idet: "система правит", gotovo: "готово", sboj: "не получилось" };
export const sostoyanieRu = (s: string): string => SOST_RU[s] ?? s;

/** Слова «нейросеть» на странице нет: в чужих текстах причины она заменяется на «система». */
export const bezNejroseti = (s: string): string => s.replace(/нейро[-\s]?сет\p{L}*/giu, "система");

const ITOG_RU: Record<string, string> = { prinyato: "принято: правка слита в план", sboj: "сбой: правка не слита", otkaz: "отказ: правка не слита" };

export type ZhurnalKratko = { itog: string | null; prichina: string | null; izmeneno: number | null; stroki: string[] };

/** Журнал правки коротко из `08-meta.json` и `07-otchet-sliyaniya.json` (формы не жёсткие: список записей или словарь отчёта слияния). */
export function zhurnalKratko(meta: unknown, otchet: unknown): ZhurnalKratko {
  const m = isObj(meta) ? meta : {};
  const pick = (...keys: string[]): string | null => {
    for (const k of keys) { const v = m[k]; if (typeof v === "string" && v.trim()) return bezNejroseti(v.trim()); }
    return null;
  };
  const itogRaw = pick("itog", "итог", "result");
  const itog = itogRaw ? (ITOG_RU[itogRaw] ?? itogRaw) : null;
  const prichina = pick("prichina", "причина", "otkaz", "error");
  const stroki: string[] = [];
  let izmeneno: number | null = null;
  if (Array.isArray(otchet)) {
    const ch = otchet.filter(isObj);
    izmeneno = ch.filter((e) => e.chto === "izmeneno").length;
    for (const e of ch.slice(0, 40)) stroki.push(`${typeof e.vid === "string" ? e.vid : "элемент"} — ${typeof e.chto === "string" ? e.chto : "?"}${e.v_ramke === false ? " (вне рамки)" : ""}`);
  } else if (isObj(otchet)) {
    for (const [k, v] of Object.entries(otchet).slice(0, 40)) {
      if (typeof v === "number" || typeof v === "boolean" || typeof v === "string") stroki.push(`${k}: ${String(v)}`);
      else if (Array.isArray(v)) stroki.push(`${k}: ${v.length}`);
    }
    const n = otchet.izmeneno ?? otchet.svyazannye_izmeneno;
    if (num(n)) izmeneno = n;
  }
  return { itog, prichina, izmeneno, stroki: stroki.map(bezNejroseti) };
}
