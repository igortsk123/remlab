// Из снимка — в ответы ручек «Каталог → Магазины» (Z177-n59a). Чистые функции без чтения файлов и базы: тесты кормят их примерами из `tests/fixtures/magaziny/`.

import {
  STADII,
  STIL_POROG,
  STILI,
  ISTORIYA_DNEJ,
  type Fid,
  type Magazin,
  type MagaziniOtvet,
  type Nalichie,
  type SnimokFidyFid,
  type SnimokTovar,
  type Sostoyanie,
  type StatusMagazina,
  type Stil,
  type Svezhest,
  type Tovar,
  type TovarKarta,
} from "@/contracts/magaziny";
import { prichinaKratko, prichinyPoryadkom } from "@/lib/admin/magaziny/prichiny";
import { idTovara, type Snimki } from "@/lib/admin/magaziny/snimok";

/** Порог карантина feed_guard (`tools/scout/load3.py`): принято меньше 70 % от прошлого успешного. */
export const POROG_KARANTINA_PCT = 70;
/** Через сколько часов снимок считается устаревшим: фиды раз в час (+2 ч запаса), товары раз в сутки (+6 ч). */
export const FIDY_STALE_H = 3;
export const TOVARY_STALE_H = 30;
/** Верхняя граница CSV (чтобы один запрос не отдавал весь каталог). */
export const CSV_MAX = 50_000;

const H = 3_600_000;

export function svezhestOf(s: Snimki, now: number): Svezhest {
  const old = (iso: string | undefined, h: number): boolean => {
    const t = iso ? Date.parse(iso) : NaN;
    return !Number.isFinite(t) || now - t > h * H;
  };
  const f = s.fidy?.snyat ?? null;
  const t = s.tovary?.snyat ?? null;
  return { fidy: f, tovary: t, fidy_stale_after_h: FIDY_STALE_H, tovary_stale_after_h: TOVARY_STALE_H, ustarel: old(f ?? undefined, FIDY_STALE_H) || old(t ?? undefined, TOVARY_STALE_H) };
}

export const fidIdOf = (mid: number, i: number): string => `${mid}-${i + 1}`;

/** Фиды снимка по магазинам, порядок как в файле. */
function poMagazinam(fidy: SnimokFidyFid[]): Map<number, SnimokFidyFid[]> {
  const m = new Map<number, SnimokFidyFid[]>();
  for (const f of fidy) m.set(f.mid, [...(m.get(f.mid) ?? []), f]);
  return m;
}

const STATUS_OF: Record<SnimokFidyFid["itog"], StatusMagazina> = { ok: "Успех", shrunk: "Карантин", stale: "Устарел", empty: "Пусто" };
/** Чем хуже статус, тем выше в сортировке и тем «главнее» при нескольких фидах одного магазина. */
const WORSE: StatusMagazina[] = ["Успех", "Пусто", "Устарел", "Карантин"];

function statusOf(fs: SnimokFidyFid[]): StatusMagazina {
  let worst: StatusMagazina = "Успех";
  for (const f of fs) {
    // принят ноль товаров при «ok» — магазин пуст, а не «успех»
    const s: StatusMagazina = f.itog === "ok" && f.prinyato === 0 ? "Пусто" : STATUS_OF[f.itog];
    if (WORSE.indexOf(s) > WORSE.indexOf(worst)) worst = s;
  }
  return worst;
}

const maxIso = (a: (string | null)[]): string | null => a.filter((x): x is string => !!x).sort().at(-1) ?? null;

export function buildFidy(fs: SnimokFidyFid[], mid: number): Fid[] {
  return fs.map((f, i) => ({
    id: fidIdOf(mid, i),
    url: f.fid_url,
    zagruzhen: f.zagruzhen_utc,
    poslednij_uspeshnyj: { kogda: f.uspeshnyj_utc, prinyato: f.uspeshnyj_prinyato },
    itog: f.itog,
    karantin: f.itog === "shrunk",
    magazin: mid,
    vzyato: f.vzyato,
    prinyato: f.prinyato,
    dolya_pct: f.dolya_pct,
    porog_pct: POROG_KARANTINA_PCT,
    tovarov: f.tovarov,
    istoriya: f.istoriya.slice(-ISTORIYA_DNEJ),
  }));
}

export function buildMagaziny(s: Snimki, now: number): MagaziniOtvet {
  const groups = poMagazinam(s.fidy?.fidy ?? []);
  const neGodny = new Map<number, number>();
  for (const t of s.tovary?.tovary ?? []) if (t.sostoyanie === "ne_goden") neGodny.set(t.shop_mid, (neGodny.get(t.shop_mid) ?? 0) + 1);
  const magaziny: Magazin[] = [...groups].map(([mid, fs]) => {
    const domain = fs[0]!.magazin;
    return {
      id: mid,
      domain,
      tovarov: fs.reduce((a, f) => a + f.tovarov, 0),
      v3d: fs.reduce((a, f) => a + f.modelej_dopusheno, 0),
      nalichie: fs.reduce((a, f) => a + f.v_nalichii, 0),
      ne_godny: neGodny.get(mid) ?? 0,
      obnovlen: maxIso(fs.map((f) => f.uspeshnyj_utc)),
      status: statusOf(fs),
      fidov: fs.length,
      ssylka_sait: `https://${domain}`,
    };
  });
  // сверху — требующие внимания, дальше по числу товаров
  magaziny.sort((a, b) => WORSE.indexOf(b.status) - WORSE.indexOf(a.status) || b.tovarov - a.tovarov || a.domain.localeCompare(b.domain));
  return {
    svezhest: svezhestOf(s, now),
    itogo: {
      tovarov: magaziny.reduce((a, m) => a + m.tovarov, 0),
      v3d: magaziny.reduce((a, m) => a + m.v3d, 0),
      trebuyut_vnimaniya: magaziny.filter((m) => m.status !== "Успех").length,
    },
    magaziny,
  };
}

// ── Товары ──────────────────────────────────────────────────────────────────

const NALICHIE: Record<SnimokTovar["availability_state"], Nalichie> = { in_stock: "есть", out_of_stock: "нет", unknown: "?" };

/** Адрес картинки: протокол-относительный `//cdn…` → https; мёртвое фото — без картинки (экран рисует заглушку). */
export function previewOf(t: SnimokTovar): string | null {
  if (t.photo_alive === false) return null;
  const u = (t.image_url_hd || t.image_url || "").trim();
  if (!u) return null;
  const abs = u.startsWith("//") ? `https:${u}` : u;
  return /^https?:\/\//i.test(abs) ? abs : null;
}

/** Причина первой непройденной стадии: у стадии «модель» — по кодам причин (первая + «+N»), у остальных — текст стадии. */
export function prichinaOf(t: SnimokTovar): string | null {
  const i = t.stadii.findIndex((s) => s === "net");
  if (i < 0) return null;
  if (STADII[i] === "model") return prichinaKratko(t.model_reasons) ?? t.stadii_tekst[i] ?? null;
  return t.stadii_tekst[i] ?? null;
}

export function mapTovar(t: SnimokTovar, fidId: string): Tovar {
  return {
    id: idTovara(t),
    nazvanie: t.name,
    artikul: t.article,
    cena: t.price_rub,
    preview: previewOf(t),
    fid: fidId,
    nalichie: NALICHIE[t.availability_state],
    put3d: STADII.map((stadiya, i) => ({ stadiya, status: t.stadii[i]!, tekst: t.stadii_tekst[i] ?? null })),
    sostoyanie: t.sostoyanie,
    prichina: prichinaOf(t),
    ssylka_sait: t.direct_url,
  };
}

export type Filtr = { q?: string; fid?: string; nalichie?: Nalichie; sostoyanie?: Sostoyanie };

/** Товары одного магазина, подходящие под фильтры; порядок — как в снимке. */
export function filtrTovarov(rows: SnimokTovar[], mid: number, f: Filtr, fidOfMid: (mid: number) => string): SnimokTovar[] {
  const q = f.q?.trim().toLocaleLowerCase("ru") ?? "";
  if (f.fid && f.fid !== fidOfMid(mid)) return [];
  return rows.filter((t) => {
    if (t.shop_mid !== mid) return false;
    if (f.nalichie && NALICHIE[t.availability_state] !== f.nalichie) return false;
    if (f.sostoyanie && t.sostoyanie !== f.sostoyanie) return false;
    if (q && !t.name.toLocaleLowerCase("ru").includes(q) && !(t.article ?? "").toLocaleLowerCase("ru").includes(q)) return false;
    return true;
  });
}

// ── Карточка ────────────────────────────────────────────────────────────────

/** Названия стилей в снимке: русские (как в базе) или уже латиницей контракта. */
const STIL_RU: Record<string, Stil> = {
  современный: "sovremennyj",
  минимализм: "minimalizm",
  неоклассика: "neoklassika",
  сканди: "skandi",
  джапанди: "dzhapandi",
  лофт: "loft",
};
const stilOf = (k: string): Stil | null => (STIL_RU[k.toLocaleLowerCase("ru")] ?? ((STILI as readonly string[]).includes(k) ? (k as Stil) : null));

export function mapKarta(t: SnimokTovar, fidId: string, fidDomain: string): TovarKarta {
  const base = mapTovar(t, fidId);
  const sc = new Map<Stil, number>();
  for (const [k, v] of Object.entries(t.scores ?? {})) {
    const st = stilOf(k);
    if (st && Number.isFinite(v)) sc.set(st, v);
  }
  const stili =
    t.scores && sc.size > 0
      ? {
          porog: STIL_POROG,
          ocenki: STILI.map((stil) => {
            const o = sc.get(stil) ?? null;
            return { stil, ocenka: o, proshel: o === null ? null : o >= STIL_POROG };
          }),
          ocenen_kogda: t.scored_at,
        }
      : null;
  const gabarity = t.w_cm !== null && t.d_cm !== null && t.h_cm !== null ? { w: t.w_cm, d: t.d_cm, h: t.h_cm } : null;
  return {
    ...base,
    tip: t.cat_role,
    gabarity,
    stili,
    nalichie_svedeniya: {
      osnovanie: t.stock_probe_at ? "kartochka" : t.availability_state === "unknown" ? "net" : "fid",
      provereno_kogda: t.stock_probe_at,
      fid_videl_kogda: t.last_seen,
    },
    status_kataloga: t.status,
    fid_domain: fidDomain,
    ssylka_3d: t.published_3d ? `/rt/${idTovara(t)}.glb` : null,
    prichiny: prichinyPoryadkom(t.model_reasons),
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
  const head = ["Название", "Артикул", "Цена, ₽", "Наличие", "Состояние", "Причина", "Ссылка в магазине", "Код"];
  const lines = [head.join(";")];
  for (const t of items) {
    lines.push([t.nazvanie, t.artikul, t.cena, t.nalichie, SOST_RU[t.sostoyanie], t.prichina, t.ssylka_sait, t.id].map(csvCell).join(";"));
  }
  return `﻿${lines.join("\r\n")}\r\n`;
}
