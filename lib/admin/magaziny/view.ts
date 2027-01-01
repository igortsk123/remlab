// Из снимка c3 — в ответы ручек «Каталог → Магазины» (Z177-n59a). Чистые функции без чтения файлов и базы: тесты кормят их примерами из `tests/fixtures/magaziny/`.
// Правила показа — решения c2 по сверке c3 (29.12 17:35): «в наличии» ≠ «активных» (фид не отдаёт наличие — null, не 0); «В 3D» — одно число `model_est`;
// у «Модель есть» — замечание, не причина; статусы Успех / Карантин / Давно не обновлялся / Не запускался; баллов стилей нет.

import {
  ISTORIYA_DNEJ,
  POROG_KARANTINA_PCT,
  STIL_POROG,
  STILI,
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
  type StatusProverki,
  type Stil,
  type Svezhest,
  type Tovar,
  type TovarKarta,
} from "@/contracts/magaziny";
import { frazaVedomosti, kodyDopuska, prichinyPoryadkom } from "@/lib/admin/magaziny/prichiny";
import { toIso } from "@/lib/admin/magaziny/snimok";
import { itogProverki, statusProverki, type ProverkaZapis } from "@/lib/admin/magaziny/proverka";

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
    model_prinyato: m.model_prinyato,
    sostoyaniya: { model_est: m.sostoyaniya.model_est, goden: m.sostoyaniya.goden_net_modeli, ne_goden: m.sostoyaniya.ne_goden, ne_nuzhna: m.sostoyaniya.ne_nuzhna },
    ne_godny: m.sostoyaniya.ne_goden,
    obnovlen: toIso(m.obnovlen),
    status: m.status === "ok" && m.pusto ? "Пусто" : STATUS_OF[m.status],
    pusto: m.pusto,
    fidov: m.fidov,
    vtoroj_fid_ne_podklyuchen: m.fidov < 2,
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
      model_prinyato: magaziny.some((m) => m.model_prinyato !== null) ? magaziny.reduce((a, m) => a + (m.model_prinyato ?? 0), 0) : null,
      trebuyut_vnimaniya: magaziny.filter((m) => m.status !== "Успех").length,
    },
    magaziny,
    // пустой `fajly_fidov` у c3 значит «файла свежести фидов нет» — это «не знаю», не «ни одного потерянного» (Z4216)
    fidy_bez_magazina: s && s.fajly_fidov.length > 0 ? s.fajly_fidov.filter((f) => f.bez_magazina).map((f) => ({ fid: f.fid, offerov: f.offerov, data_fajla: f.data_fajla })) : null,
  };
}

// ── Фиды ────────────────────────────────────────────────────────────────────

/** Расписание словами: «каждый день в 10:40 по Лондону; загрузка: …» (из крона снимка); крон не вида «M H * * *» показываем как есть. */
export function raspisanieText(r: SnimokMagaziny["raspisanie"]): string | null {
  if (!r) return null;
  const c = /^(\d{1,2}) (\d{1,2}) \* \* \*$/.exec(r.cron.trim());
  const kogda = c ? `каждый день в ${c[2]!.padStart(2, "0")}:${c[1]!.padStart(2, "0")} по Лондону` : `по расписанию ${r.cron}`;
  return r.zagruzka_okolo ? `${kogda}; загрузка: ${r.zagruzka_okolo}` : kogda;
}

function itogOf(m: SnimokMagazin, z: SnimokZapusk | undefined): ItogFida {
  if (m.status === "ustarel") return "stale";
  if (!z) return "net_zapuskov";
  if (z.karantin || z.itog === "shrunk") return "shrunk";
  if (z.prinyato === 0) return "empty";
  return "ok";
}

const itogZapuska = (z: SnimokZapusk): ItogFida => (z.karantin || z.itog === "shrunk" ? "shrunk" : "ok");

/** Фид магазина по запускам (новые первыми). Снимок описывает один фид на магазин (`fidov` = 1); адрес файла фида он не отдаёт. */
export function buildFid(m: SnimokMagazin, runs: SnimokZapusk[], shapka?: Pick<SnimokMagaziny, "raspisanie" | "fajly_fidov">): Fid {
  const fajl = shapka?.fajly_fidov.find((f) => f.mids.includes(m.mid));
  const last = runs[0] ?? m.posledniy_zapusk ?? undefined;
  const obn = toIso(m.obnovlen);
  const uspeshnyj = obn ? runs.find((r) => toIso(r.vremya) === obn) : undefined;
  return {
    id: fidIdOf(m.mid),
    istochnik: (m.fidy_spisok[0]?.istochnik as string | null | undefined) ?? null,
    url: null,
    zagruzhen: toIso(last?.vremya),
    poslednij_uspeshnyj: { kogda: obn, prinyato: uspeshnyj ? uspeshnyj.prinyato : null },
    itog: itogOf(m, last),
    karantin: !!last && (last.karantin || last.itog === "shrunk"),
    prinuditelno: last?.prinuditelno ?? false,
    raspisanie: raspisanieText(shapka?.raspisanie ?? null),
    sleduyushchij_start: toIso(shapka?.raspisanie?.sleduyushchij_start),
    fajl: fajl ? { data_fajla: fajl.data_fajla, offerov: fajl.offerov, sostoyanie: fajl.sostoyanie } : null,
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

/** Копия фото на тест-стенде (Z177-n88м/p3-s1, `stend_lab_dannye.py` шаг foto): путь на самом стенде, имя — 40 hex (sha1 адреса) и расширение. Другого относительного пути не принимаем. */
export const FOTO_STENDA_RE = /^\/test\/mesh-audit\/foto\/[0-9a-f]{40}\.(?:jpg|png|webp|gif)$/;

/** Адрес картинки: протокол-относительный `//cdn…` → https; копия фото на стенде (`FOTO_STENDA_RE`) — как есть (CSP стенда `img-src 'self'` чужой CDN режет); иное — без картинки (экран рисует заглушку). */
export function previewOf(t: SnimokTovar): string | null {
  const u = (t.foto ?? "").trim();
  if (!u) return null;
  if (FOTO_STENDA_RE.test(u)) return u;
  const abs = u.startsWith("//") ? `https:${u}` : u;
  return /^https?:\/\//i.test(abs) ? abs : null;
}

/** Сколько дней назад менялась исходная метка текущей стадии (первая не пройденная, иначе «модель»). Это «по последней проверке», не «с какого часа в стадии» (c3 § 4); нет метки или времени «сейчас» — null. */
export function vozrastDnej(t: SnimokTovar, now: number | undefined): number | null {
  if (now === undefined) return null;
  const st = STADII.find((s) => t.stadii[s].znak !== "ok") ?? "model";
  const iso = toIso(t.stadii[st].s);
  return iso ? Math.max(0, Math.floor((now - Date.parse(iso)) / 86_400_000)) : null;
}

export function mapTovar(t: SnimokTovar, now?: number, zapisi: Map<string, ProverkaZapis> | null = null): Tovar {
  const sost = SOSTOYANIE[t.sostoyanie];
  const tekst = t.prichina.trim() || null;
  const zam = t.zamechanie.trim() || tekst;
  return {
    id: t.model_id,
    nazvanie: t.name,
    artikul: t.article || null,
    cena: t.price,
    preview: previewOf(t),
    vozrast_v_etape_dnej: vozrastDnej(t, now),
    fid: fidIdOf(t.mid),
    nalichie: NALICHIE[t.nalichie],
    put3d: STADII.map((stadiya) => ({ stadiya, status: STADIYA[t.stadii[stadiya].znak], tekst: t.stadii[stadiya].prichina.trim() || null, kogda: toIso(t.stadii[stadiya].s) })),
    sostoyanie: sost,
    // у «Модель есть» то, что снимок называет причиной, — замечание (c2 п.3)
    prichina: sost === "model_est" ? null : tekst,
    zamechanie: sost === "model_est" ? zam : null,
    status_proverki: statusProverki(sost, zapisi, t.model_id),
    itog: itogProverki(sost, zapisi, t.model_id),
    gk: zapisi?.get(t.model_id)?.gk ?? null,
    ssylka_sait: t.ssylka,
  };
}

export type Filtr = { q?: string; fid?: string; nalichie?: Nalichie; sostoyanie?: Sostoyanie; status?: StatusProverki };

/** Товары магазина (файл уже его), подходящие под фильтры; порядок — как в снимке. */
export function filtrTovarov(rows: SnimokTovar[], mid: number, f: Filtr, zapisi: Map<string, ProverkaZapis> | null = null): SnimokTovar[] {
  const q = f.q?.trim().toLocaleLowerCase("ru") ?? "";
  if (f.fid && f.fid !== fidIdOf(mid)) return [];
  return rows.filter((t) => {
    if (f.nalichie && NALICHIE[t.nalichie] !== f.nalichie) return false;
    if (f.sostoyanie && SOSTOYANIE[t.sostoyanie] !== f.sostoyanie) return false;
    if (f.status && statusProverki(SOSTOYANIE[t.sostoyanie], zapisi, t.model_id) !== f.status) return false;
    if (q && !t.name.toLocaleLowerCase("ru").includes(q) && !(t.article ?? "").toLocaleLowerCase("ru").includes(q)) return false;
    return true;
  });
}

// ── Карточка ────────────────────────────────────────────────────────────────

const STATUS_KATALOGA = new Set(["active", "missing", "archived"]);

/** Баллы по шести стилям (сырые) и порог; пустой словарь — «ждёт оценки», то есть null: экран пишет «нет данных», не нули. */
export function stiliOf(t: SnimokTovar, porog: number): TovarKarta["stili"] {
  const ocenki = (Object.keys(STIL_KEY) as string[]).map((ru) => {
    const v = t.stili[ru];
    return { stil: STIL_KEY[ru]!, ocenka: v ?? null, proshel: v === undefined ? null : v >= porog };
  });
  if (ocenki.every((o) => o.ocenka === null)) return null;
  const order = STILI.map((k) => ocenki.find((o) => o.stil === k)!);
  return { porog, ocenki: order, ocenen_kogda: null };
}

export function mapKarta(t: SnimokTovar, fidDomain: string, now?: number, porog: number = STIL_POROG, zapisi: Map<string, ProverkaZapis> | null = null): TovarKarta {
  const base = mapTovar(t, now, zapisi);
  const zap = zapisi?.get(t.model_id);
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
    stili: stiliOf(t, porog),
    stil: STIL_KEY[(t.stil ?? "").toLocaleLowerCase("ru")] ?? null,
    proverka: zap && zap.status !== "ozhidaet" ? { kto: zap.kto, kogda: zap.kogda, brak_comment: zap.status === "brak" ? zap.comment ?? null : null } : null,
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
