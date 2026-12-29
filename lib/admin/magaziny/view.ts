// Из снимка c3 — в ответы ручек «Каталог → Магазины» (Z177-n59a). Чистые функции без чтения файлов и базы: тесты кормят их примерами из `tests/fixtures/magaziny/`.
// Правила показа — решения c2 по сверке c3 (29.12 17:35): «в наличии» ≠ «активных» (фид не отдаёт наличие — null, не 0); «В 3D» — одно число `model_est`;
// у «Модель есть» — замечание, не причина; статусы Успех / Карантин / Давно не обновлялся / Не запускался; баллов стилей нет.

import {
  ISTORIYA_DNEJ,
  POROG_KARANTINA_PCT,
  STADII,
  type Fid,
  type ItogFida,
  type Magazin,
  type MagaziniOtvet,
  type Nalichie,
  type SnimokMagazin,
  type SnimokMagaziny,
  type SnimokTovar,
  type SnimokZapusk,
  type Sostoyanie,
  type StadiyaStatus,
  type StatusMagazina,
  type Stil,
  type Svezhest,
  type Tovar,
  type TovarKarta,
} from "@/contracts/magaziny";
import { frazaVedomosti, kodyDopuska, prichinyPoryadkom } from "@/lib/admin/magaziny/prichiny";
import { toIso } from "@/lib/admin/magaziny/snimok";

/** Через сколько часов снимок считается устаревшим (c3 § 3): магазины и фиды раз в час — 3 ч; товары раз в сутки — 26 ч. */
export const FIDY_STALE_H = 3;
export const TOVARY_STALE_H = 26;
/** Верхняя граница CSV (чтобы один запрос не отдавал весь каталог). */
export const CSV_MAX = 50_000;

const H = 3_600_000;

/** `fidy` — `sdelano` магазинов; `tovary` — `sdelano` файла товаров, `undefined` — ручка товаров не читала (список магазинов: тогда в «устарел» они не входят). */
export function svezhestOf(fidy: string | null, tovary: string | null | undefined, now: number): Svezhest {
  const old = (iso: string | null, h: number): boolean => {
    const t = iso ? Date.parse(iso) : NaN;
    return !Number.isFinite(t) || now - t > h * H;
  };
  const f = toIso(fidy);
  const t = tovary === undefined ? null : toIso(tovary);
  return {
    fidy: f,
    tovary: t,
    fidy_stale_after_h: FIDY_STALE_H,
    tovary_stale_after_h: TOVARY_STALE_H,
    ustarel: old(f, FIDY_STALE_H) || (tovary !== undefined && old(t, TOVARY_STALE_H)),
  };
}

/** Главный стиль снимка (по-русски) → ключ из STILI. Неизвестное слово — null. */
const STIL_KEY: Record<string, Stil> = { "современный": "sovremennyj", "минимализм": "minimalizm", "неоклассика": "neoklassika", "сканди": "skandi", "джапанди": "dzhapandi", "лофт": "loft" };

export const fidIdOf =(mid: number): string => `${mid}-1`;

const STATUS_OF: Record<SnimokMagazin["status"], StatusMagazina> = { ok: "Успех", karantin: "Карантин", ustarel: "Давно не обновлялся", net_zapuskov: "Не запускался" };
/** Чем хуже статус, тем выше в списке. */
const WORSE: StatusMagazina[] = ["Успех", "Пусто", "Не запускался", "Давно не обновлялся", "Карантин"];

export function mapMagazin(m: SnimokMagazin): Magazin {
  return {
    id: m.mid,
    domain: m.magazin,
    tovarov: m.tovarov,
    aktivnyh: m.aktivnyh,
    // фид наличие не отдаёт (hoff.ru, mdm-complect.ru, ormatek.com): активные есть, подтверждённых в наличии 0 — «нет данных», а не 0
    v_nalichii: m.v_nalichii === 0 && m.aktivnyh > 0 ? null : m.v_nalichii,
    model_est: m.sostoyaniya.model_est,
    sostoyaniya: { model_est: m.sostoyaniya.model_est, goden: m.sostoyaniya.goden_net_modeli, ne_goden: m.sostoyaniya.ne_goden, ne_nuzhna: m.sostoyaniya.ne_nuzhna },
    ne_godny: m.sostoyaniya.ne_goden,
    obnovlen: toIso(m.obnovlen),
    status: m.status === "ok" && m.aktivnyh === 0 && m.zapuskov > 0 ? "Пусто" : STATUS_OF[m.status],
    fidov: m.fidov,
    ssylka_sait: `https://${m.magazin}`,
  };
}

export function buildMagaziny(s: SnimokMagaziny | null, now: number): MagaziniOtvet {
  const magaziny = (s?.magaziny ?? []).map(mapMagazin);
  // сверху — требующие внимания, дальше по числу товаров
  magaziny.sort((a, b) => WORSE.indexOf(b.status) - WORSE.indexOf(a.status) || b.tovarov - a.tovarov || a.domain.localeCompare(b.domain));
  return {
    svezhest: svezhestOf(s?.sdelano ?? null, undefined, now),
    itogo: {
      tovarov: magaziny.reduce((a, m) => a + m.tovarov, 0),
      model_est: magaziny.reduce((a, m) => a + m.model_est, 0),
      trebuyut_vnimaniya: magaziny.filter((m) => m.status !== "Успех").length,
    },
    magaziny,
  };
}

// ── Фиды ────────────────────────────────────────────────────────────────────

function itogOf(m: SnimokMagazin, z: SnimokZapusk | undefined): ItogFida {
  if (m.status === "ustarel") return "stale";
  if (!z) return "net_zapuskov";
  if (z.karantin || z.itog === "shrunk") return "shrunk";
  if (z.prinyato === 0) return "empty";
  return "ok";
}

const itogZapuska = (z: SnimokZapusk): ItogFida => (z.karantin || z.itog === "shrunk" ? "shrunk" : "ok");

/** Фид магазина по запускам (новые первыми). Снимок описывает один фид на магазин (`fidov` = 1); адрес файла фида он не отдаёт. */
export function buildFid(m: SnimokMagazin, runs: SnimokZapusk[]): Fid {
  const last = runs[0] ?? m.posledniy_zapusk ?? undefined;
  const obn = toIso(m.obnovlen);
  const uspeshnyj = obn ? runs.find((r) => toIso(r.vremya) === obn) : undefined;
  return {
    id: fidIdOf(m.mid),
    url: null,
    zagruzhen: toIso(last?.vremya),
    poslednij_uspeshnyj: { kogda: obn, prinyato: uspeshnyj ? uspeshnyj.prinyato : null },
    itog: itogOf(m, last),
    karantin: !!last && (last.karantin || last.itog === "shrunk"),
    prinuditelno: last?.prinuditelno ?? false,
    raspisanie: null,   // снимок расписание не отдаёт — экран «нет данных»
    prinyat_dostupno: false,   // приёмки «принять всё равно» в конвейере пока нет
    magazin: m.mid,
    vzyato: last?.vzyato ?? 0,
    prinyato: last?.prinyato ?? 0,
    bylo: last?.bylo ?? 0,
    dolya_pct: last?.procent ?? null,
    porog_pct: POROG_KARANTINA_PCT,
    tovarov: m.tovarov,
    // от старых к новым, не больше 30
    istoriya: runs.slice(0, ISTORIYA_DNEJ).reverse().map((r) => ({ data: r.data, prinyato: r.prinyato, itog: itogZapuska(r) })),
  };
}

// ── Товары ──────────────────────────────────────────────────────────────────

const NALICHIE: Record<SnimokTovar["nalichie"], Nalichie> = { in_stock: "есть", out_of_stock: "нет", unknown: "?" };
const STADIYA: Record<SnimokTovar["stadii"]["vybor"]["znak"], StadiyaStatus> = { ok: "ok", fail: "net", wip: "zhdet", wait: "ne_doshel", na: "ne_nuzhno" };
const SOSTOYANIE: Record<SnimokTovar["sostoyanie"], Sostoyanie> = { model_est: "model_est", goden_net_modeli: "goden", ne_goden: "ne_goden", ne_nuzhna: "ne_nuzhna" };

/** Адрес картинки: протокол-относительный `//cdn…` → https; не адрес — без картинки (экран рисует заглушку). */
export function previewOf(t: SnimokTovar): string | null {
  const u = (t.foto ?? "").trim();
  if (!u) return null;
  const abs = u.startsWith("//") ? `https:${u}` : u;
  return /^https?:\/\//i.test(abs) ? abs : null;
}

export function mapTovar(t: SnimokTovar): Tovar {
  const sost = SOSTOYANIE[t.sostoyanie];
  const tekst = t.prichina.trim() || null;
  return {
    id: t.model_id,
    nazvanie: t.name,
    artikul: t.article,
    cena: t.price,
    preview: previewOf(t),
    vozrast_v_etape_dnej: null,   // снимок возраст в этапе пока не отдаёт
    fid: fidIdOf(t.mid),
    nalichie: NALICHIE[t.nalichie],
    put3d: STADII.map((stadiya) => ({ stadiya, status: STADIYA[t.stadii[stadiya].znak], tekst: t.stadii[stadiya].prichina.trim() || null })),
    sostoyanie: sost,
    // у «Модель есть» то, что снимок называет причиной, — замечание (c2 п.3)
    prichina: sost === "model_est" ? null : tekst,
    zamechanie: sost === "model_est" ? tekst : null,
    ssylka_sait: t.ssylka,
  };
}

export type Filtr = { q?: string; fid?: string; nalichie?: Nalichie; sostoyanie?: Sostoyanie };

/** Товары магазина (файл уже его), подходящие под фильтры; порядок — как в снимке. */
export function filtrTovarov(rows: SnimokTovar[], mid: number, f: Filtr): SnimokTovar[] {
  const q = f.q?.trim().toLocaleLowerCase("ru") ?? "";
  if (f.fid && f.fid !== fidIdOf(mid)) return [];
  return rows.filter((t) => {
    if (f.nalichie && NALICHIE[t.nalichie] !== f.nalichie) return false;
    if (f.sostoyanie && SOSTOYANIE[t.sostoyanie] !== f.sostoyanie) return false;
    if (q && !t.name.toLocaleLowerCase("ru").includes(q) && !(t.article ?? "").toLocaleLowerCase("ru").includes(q)) return false;
    return true;
  });
}

// ── Карточка ────────────────────────────────────────────────────────────────

const STATUS_KATALOGA = new Set(["active", "missing", "archived"]);

export function mapKarta(t: SnimokTovar, fidDomain: string): TovarKarta {
  const base = mapTovar(t);
  const kod = t.vedomost.kod || null;
  // не годен / ждёт модели — причины из кода этапа; «модель не допущена» — все коды допуска по порядку справочника
  let prichiny: { kod: string; fraza: string }[] = [];
  if (base.sostoyanie === "ne_goden" || base.sostoyanie === "goden") {
    const dopusk = kod ? kodyDopuska(kod) : null;
    prichiny = dopusk ? prichinyPoryadkom(dopusk) : kod ? [{ kod, fraza: frazaVedomosti(kod) }] : [];
  }
  return {
    ...base,
    tip: t.rol,
    gabarity: null,   // снимок размеров не отдаёт (c3 § 5.3)
    stili: null,   // и баллов по шести стилям не отдаёт
    stil: STIL_KEY[(t.stil ?? "").toLocaleLowerCase("ru")] ?? null,
    nalichie_svedeniya: { osnovanie: t.proverka ? "kartochka" : t.nalichie === "unknown" ? "net" : "fid", provereno_kogda: toIso(t.proverka), fid_videl_kogda: toIso(t.videli) },
    status_kataloga: STATUS_KATALOGA.has(t.status) ? (t.status as TovarKarta["status_kataloga"]) : "active",
    fid_domain: fidDomain,
    etap: t.vedomost.etap,
    kod,
    ssylka_3d: base.sostoyanie === "model_est" && t.v_3d ? `/test/mesh-pilot10/${t.model_id}/model.glb` : null,
    prichiny,
    zamechaniya: t.vedomost.ogrehi.map(frazaVedomosti),
  };
}

// ── CSV ─────────────────────────────────────────────────────────────────────

const SOST_RU: Record<Sostoyanie, string> = { model_est: "Модель есть", goden: "Годен", ne_goden: "Не годен", ne_nuzhna: "Не нужна" };

/** Ячейка CSV: кавычки удваиваем; строку, начинающуюся с = + - @, защищаем апострофом (Excel иначе исполнит её как формулу). */
export function csvCell(v: string | number | null): string {
  if (v === null) return "";
  let s = String(v);
  if (/^[=+\-@\t\r]/.test(s) && typeof v === "string") s = `'${s}`;
  return /[;"\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(items: Tovar[]): string {
  const head = ["Название", "Артикул", "Цена, ₽", "Наличие", "Состояние", "Причина или замечание", "Ссылка в магазине", "Код"];
  const lines = [head.join(";")];
  for (const t of items) {
    lines.push([t.nazvanie, t.artikul, t.cena, t.nalichie, SOST_RU[t.sostoyanie], t.prichina ?? t.zamechanie, t.ssylka_sait, t.id].map(csvCell).join(";"));
  }
  return `﻿${lines.join("\r\n")}\r\n`;
}
