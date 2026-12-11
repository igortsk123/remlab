// «Доработать» на листе сотни — экран «Стало»: что изменилось, видно без пояснений (T-20261211-dorabotka, правка директора 11.12 по пробе 1).
// Прежняя подсветка (`geom.ts::podsvetit`) красила и изменённое, и добавленное одной полупрозрачной рыжей полосой, а проём — линией толщиной со стену:
// убранная стена читалась как НОВАЯ толстая стена. Здесь три разных знака (список изменённого — с сервера, код считает, человек решает):
//   убрано     — место пустое (как пол), по контуру тонкий серый пунктир, без заливки;
//   добавлено  — сам новый элемент сплошным цветом выделения;
//   перенесено/изменено — пунктир на прежнем месте + сплошной новый элемент на новом (проём: сам проём цветом, тонкой линией, не стеной).
// Под планом — одна короткая строка «что изменилось» из того же списка и из названий комнат плана (не из текста человека).
// `geom.ts` (экран этажей v4) не меняется.

import type { Izmenenie, Tochka } from "@/lib/etazhi/stranica/api";
import { vnutri } from "@/lib/etazhi/stranica/geom";

const SM = 100;                       // рисунок плана — в сантиметрах, список изменённого — в метрах
const AKCENT = "#b06a4a";
const SERYJ = "#8a817c";
const okr = (v: number): number => Math.round(v * 1000) / 1000;

/** Полутолщина оси из двух точек, м: контур убранного/нового элемента. */
const POLU: Partial<Record<Izmenenie["vid"], number>> = { stena: 0.1, proem: 0.12, lestnica: 0.45 };

const tochki = (t: Tochka[]): string => t.map((p) => `${okr(p[0] * SM)},${okr(p[1] * SM)}`).join(" ");

/** Контур элемента: ось из двух точек → прямоугольник её толщины, иначе сам многоугольник. */
function kontur(vid: Izmenenie["vid"], t: Tochka[]): Tochka[] | null {
  if (t.length < 2) return null;
  if (t.length > 2) return t;
  const [a, b] = t as [Tochka, Tochka];
  const dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy);
  if (d < 1e-6) return null;
  const h = POLU[vid] ?? 0.1, nx = (-dy / d) * h, ny = (dx / d) * h;
  return [[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]];
}

const odinakovo = (a: Tochka[], b: Tochka[]): boolean => a.length === b.length && a.every((p, i) => Math.hypot(p[0] - b[i]![0], p[1] - b[i]![1]) < 0.02);

/** Пунктирный контур на месте, где элемента больше нет. Заливки нет — видно, что там пусто. */
function prizrak(i: Izmenenie, t: Tochka[], kakoj: string): string {
  const k = kontur(i.vid, t);
  return k ? `<polygon data-izm="${i.vid}-${kakoj}" points="${tochki(k)}" style="fill:none;stroke:${SERYJ};stroke-width:3;stroke-dasharray:10 8;stroke-linejoin:round"/>` : "";
}

/** Сам новый элемент сплошным цветом выделения. Проём — тонкой линией по оси (не стеной), с мягким ореолом, чтобы заметить. */
function noviy(i: Izmenenie, t: Tochka[], kakoj: string): string {
  if (i.vid === "proem" && t.length === 2) {
    const p = tochki(t);
    return `<polyline data-izm="proem-${kakoj}-oreol" points="${p}" style="fill:none;stroke:${AKCENT};stroke-width:34;stroke-opacity:.18;stroke-linecap:round"/>`
      + `<polyline data-izm="proem-${kakoj}" points="${p}" style="fill:none;stroke:${AKCENT};stroke-width:8;stroke-linecap:round"/>`;
  }
  const k = kontur(i.vid, t);
  if (!k) return "";
  const stena = i.vid === "stena";
  return `<polygon data-izm="${i.vid}-${kakoj}" points="${tochki(k)}" style="fill:${AKCENT};fill-opacity:${stena ? 0.95 : 0.35};stroke:${AKCENT};stroke-width:${stena ? 2 : 5};stroke-linejoin:round"/>`;
}

/** Знак на один элемент списка. Подписи и площади красятся текстом в `podsvetit`, фигуры у них нет. */
function figura(i: Izmenenie): string {
  if (i.vid === "podpis" || i.vid === "ploshchad") return "";
  const bylo = i.bylo ?? [], stalo = i.stalo ?? [];
  if (i.chto === "udaleno") return prizrak(i, bylo, "udaleno");
  if (i.chto === "dobavleno") return noviy(i, stalo, "dobavleno");
  const menyalos = bylo.length >= 2 && stalo.length >= 2 && !odinakovo(bylo, stalo);
  // перенос — та же длина, другое место; иначе — «изменено» (удлинён, другая форма): в обоих случаях прежнее место остаётся пунктиром
  const perenos = menyalos && Math.abs(dlina(bylo) - dlina(stalo)) < 0.02;
  return (menyalos ? prizrak(i, bylo, "bylo") : "") + noviy(i, stalo, perenos ? "pereneseno" : "izmeneno");
}

const dlina = (t: Tochka[]): number => t.reduce((s, p, k) => s + (k ? Math.hypot(p[0] - t[k - 1]![0], p[1] - t[k - 1]![1]) : 0), 0);

/** «Стало» с отметками; подписи и площади, которые поменялись, красятся текстом. */
export function podsvetitSotnyu(svg: string, list: Izmenenie[], uroven: string): string {
  const zdes = list.filter((i) => i.uroven === uroven);
  const podpisi = zdes.filter((i) => (i.vid === "podpis" || i.vid === "ploshchad") && i.chto !== "udaleno" && i.stalo);
  const krashenyj = svg.replace(/<text ([^>]*)>/g, (vsyo, attrs: string) => {
    const m = /(?:^|\s)x="([-\d.]+)" y="([-\d.]+)"/.exec(attrs);
    if (!m) return vsyo;
    const p: Tochka = [Number(m[1]) / SM, Number(m[2]) / SM];
    const ploshchad = attrs.includes("data-area");
    return podpisi.some((i) => (i.vid === "ploshchad") === ploshchad && vnutri(p, i.stalo!)) ? `<text ${attrs} data-izm="tekst" style="fill:${AKCENT}">` : vsyo;
  });
  return krashenyj.replace(/<\/svg>\s*$/, `${zdes.map(figura).join("")}</svg>`);
}

// ── строка «что изменилось» ───────────────────────────────────────────────────────────────────────────────

type Komnata = { name?: unknown; polygon?: unknown };
type Plan = { levels?: { id?: unknown; rooms?: Komnata[] }[]; meta?: { notes?: unknown } };

const chislo = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const tochka = (v: unknown): v is Tochka => Array.isArray(v) && v.length === 2 && v.every(chislo);

function komnatyVTochke(plan: unknown, uroven: string, p: Tochka): string[] {
  const lv = (plan as Plan | null)?.levels?.find((l) => l.id === uroven) ?? (plan as Plan | null)?.levels?.[0];
  const out: string[] = [];
  for (const r of lv?.rooms ?? []) {
    const poly = Array.isArray(r.polygon) ? r.polygon.filter(tochka) : [];
    const imya = typeof r.name === "string" ? r.name.trim() : "";
    if (poly.length >= 3 && imya && vnutri(p, poly) && !out.includes(imya)) out.push(imya);
  }
  return out;
}

/** Комнаты у элемента: у оси — по обе стороны от её середины, у многоугольника — где лежит его центр. */
function gde(plan: unknown, i: Izmenenie, t: Tochka[]): string[] {
  if (t.length < 2) return [];
  if (t.length > 2) return komnatyVTochke(plan, i.uroven, [t.reduce((s, p) => s + p[0], 0) / t.length, t.reduce((s, p) => s + p[1], 0) / t.length]);
  const [a, b] = t as [Tochka, Tochka];
  const dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy) || 1, sx = (-dy / d) * 0.35, sy = (dx / d) * 0.35, mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
  const imena = [...komnatyVTochke(plan, i.uroven, [mx + sx, my + sy]), ...komnatyVTochke(plan, i.uroven, [mx - sx, my - sy])];
  return imena.filter((n, k) => imena.indexOf(n) === k);
}

const SLOVA: Record<Izmenenie["vid"], [string, string, string]> = {   // убрано · добавлено · изменено
  stena: ["Убрана стена", "Добавлена стена", "Стена изменена"],
  proem: ["Убран проём", "Добавлен проём", "Проём изменён"],
  komnata: ["Убрана комната", "Добавлена комната", "Комната изменена"],
  podpis: ["Убрано название комнаты", "Добавлено название комнаты", "Название комнаты изменено"],
  ploshchad: ["Убрана площадь", "Добавлена площадь", "Площадь изменена"],
  mebel: ["Убрана мебель", "Добавлена мебель", "Мебель изменена"],
  lestnica: ["Убрана лестница", "Добавлена лестница", "Лестница изменена"],
};

function fraza(i: Izmenenie, planNovyj: unknown, planStaryj: unknown): string {
  const k = i.chto === "udaleno" ? 0 : i.chto === "dobavleno" ? 1 : 2;
  // убранное искали бы в новом плане уже слитым с соседом — смотрим, где оно было
  const imena = i.chto === "udaleno" ? gde(planStaryj, i, i.bylo ?? []) : gde(planNovyj, i, i.stalo ?? i.bylo ?? []);
  const mesto = imena.length >= 2 ? ` между «${imena[0]}» и «${imena[1]}»` : imena.length === 1 ? ` в «${imena[0]}»` : "";
  return SLOVA[i.vid][k] + mesto;
}

/** Причина отказа человеку — своими словами, без сырых ответов сервера. Неизвестная причина → null (остаётся общий текст «попробуйте ещё раз»). */
export function prichinaOtkaza(prichina: string | null | undefined): string | null {
  const p = prichina ?? "";
  if (/DiskLow|не хватает места|мало места/i.test(p)) return "На сервере сейчас не хватает места — дело не в вашей просьбе, текст сохранён. Подождите немного и нажмите «Ещё раз».";
  if (/не уложил|не дождались|в срок|попытки кончились/i.test(p)) return "Сервер сейчас занят и не успел. Ваш текст сохранён — нажмите «Ещё раз».";
  return null;
}

export const NICHEGO = "Ничего не изменено";

/** В заметке нейросети комнаты названы служебно («r4 (помещение 4)») — человеку нужно название с плана: «Санузел». Номера, которого нет на плане, — просто «комната». */
export function nazvaniyaVmestoNomerov(tekst: string, plan: unknown): string {
  const imena = new Map<string, string>();
  for (const lv of (plan as Plan | null)?.levels ?? []) {
    for (const r of lv.rooms ?? []) {
      const id = (r as { id?: unknown }).id, imya = typeof r.name === "string" ? r.name.trim() : "";
      if (typeof id === "string" && imya) imena.set(id.toLowerCase(), imya);
    }
  }
  return tekst.replace(/\b[rR](\d+)\b(?:\s*\((?:помещени[еяю]|комнат[аыу])\s*\d+\))?/g, (_v, n: string) => (imena.has(`r${n}`) ? `«${imena.get(`r${n}`)!}»` : "комната"));
}

/** До 140 знаков по границе предложения (иначе по слову с «…»): строка под планом одна и короткая. */
function korotko(s: string, max = 140): string {
  if (s.length <= max) return s;
  const frazy = s.match(/[^.!?]+[.!?]+/g) ?? [];
  let out = "";
  for (const f of frazy) { if ((out + f).trim().length > max) break; out = (out + f).trim() + " "; }
  if (out.trim()) return out.trim();
  const rezh = s.slice(0, max - 1), probel = rezh.lastIndexOf(" ");
  return (probel > 60 ? rezh.slice(0, probel) : rezh) + "…";
}

/** Одна короткая строка под планом: до трёх фраз, остальное — «и ещё N». Изменений нет — честно и с причиной (заметка нейросети, если есть). */
export function strokaIzmenenij(list: Izmenenie[] | undefined, planNovyj: unknown, planStaryj: unknown): string {
  const spisok = list ?? [];
  if (!spisok.length) {
    const zametka = (planNovyj as Plan | null)?.meta?.notes;
    const syroe = typeof zametka === "string" ? nazvaniyaVmestoNomerov(zametka.trim().replace(/\s+/g, " ").replace(/^доработка:\s*изменений нет\.?\s*/i, ""), planNovyj) : "";
    return `${NICHEGO}: ${syroe ? korotko(syroe) : "нейросеть оставила план как был"}`;
  }
  const frazy = spisok.map((i) => fraza(i, planNovyj, planStaryj)).filter((f, k, a) => a.indexOf(f) === k);
  return frazy.length > 3 ? `${frazy.slice(0, 3).join("; ")} и ещё ${frazy.length - 3}` : frazy.join("; ");
}
