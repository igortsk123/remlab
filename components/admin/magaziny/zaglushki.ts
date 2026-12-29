// Заглушка ручек a14 по макету «Каталог → Магазины» (числа и товары — как на кадрах v2/v3). Нужна для кадров и тестов, на сайте не подключается:
// страницы берут `realApi`. Те же типы `contracts/magaziny.ts`, поэтому подмена одной строкой.

import type { Fid, Magazin, StadiyaStatus, Sostoyanie, Tovar, TovarKarta } from "@/contracts/magaziny";
import { STADII, TOVARY_PER_PAGE } from "@/contracts/magaziny";
import { ApiError, type Api } from "@/components/admin/magaziny/api";
import type { ListQuery } from "@/components/admin/magaziny/model";
import { itogOfStatus, type Deystvie, type Itog, type StatusProverki } from "@/components/admin/magaziny/proverka";

const NOW = new Date("2026-12-29T09:00:00Z");
const iso = (hoursAgo: number): string => new Date(NOW.getTime() - hoursAgo * 3_600_000).toISOString();
const svezhest = { fidy: iso(0.3), tovary: iso(3), fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false };

// Числа — из сверки c3 (раздел 2, снимок 16:07): 10 магазинов, 50 253 товара, «Модель есть» 2 663. v_nalichii = null — фид наличие не отдаёт.
const RAW_SHOPS: Omit<Magazin, "sostoyaniya" | "pusto" | "model_prinyato" | "vtoroj_fid_ne_podklyuchen">[] = [
  { id: 101, domain: "hoff.ru", tovarov: 23009, aktivnyh: 16774, v_nalichii: null, model_est: 0, ne_godny: 7356, obnovlen: iso(3), status: "Карантин", fidov: 1, ssylka_sait: "https://hoff.ru" },
  { id: 102, domain: "tvoydom.ru", tovarov: 11750, aktivnyh: 11727, v_nalichii: 6852, model_est: 740, ne_godny: 4010, obnovlen: iso(3), status: "Успех", fidov: 1, ssylka_sait: "https://tvoydom.ru" },
  { id: 103, domain: "divan.ru", tovarov: 9975, aktivnyh: 6629, v_nalichii: 6583, model_est: 1805, ne_godny: 6346, obnovlen: iso(2.5), status: "Успех", fidov: 2, ssylka_sait: "https://divan.ru" },
  { id: 104, domain: "sanok.ru", tovarov: 1887, aktivnyh: 1887, v_nalichii: 804, model_est: 0, ne_godny: 0, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://sanok.ru" },
  { id: 107, domain: "mdm-complect.ru", tovarov: 1166, aktivnyh: 823, v_nalichii: null, model_est: 0, ne_godny: 1166, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://mdm-complect.ru" },
  { id: 105, domain: "mnogomebeli.com", tovarov: 1092, aktivnyh: 1092, v_nalichii: 628, model_est: 48, ne_godny: 524, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://mnogomebeli.com" },
  { id: 108, domain: "divanboss.ru", tovarov: 1011, aktivnyh: 1011, v_nalichii: 567, model_est: 41, ne_godny: 466, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://divanboss.ru" },
  { id: 109, domain: "ormatek.com", tovarov: 264, aktivnyh: 244, v_nalichii: null, model_est: 29, ne_godny: 198, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://ormatek.com" },
  { id: 110, domain: "gipfel.ru", tovarov: 96, aktivnyh: 69, v_nalichii: 69, model_est: 0, ne_godny: 88, obnovlen: iso(2.4), status: "Успех", fidov: 1, ssylka_sait: "https://gipfel.ru" },
  { id: 106, domain: "h-f-l.ru", tovarov: 3, aktivnyh: 0, v_nalichii: 0, model_est: 0, ne_godny: 3, obnovlen: iso(24 * 56), status: "Давно не обновлялся", fidov: 1, ssylka_sait: null },
];
export const SHOPS: Magazin[] = RAW_SHOPS.map((m) => ({ ...m, model_prinyato: null, vtoroj_fid_ne_podklyuchen: m.fidov < 2, pusto: m.aktivnyh === 0, sostoyaniya: { model_est: m.model_est, goden: Math.max(0, m.tovarov - m.model_est - m.ne_godny), ne_goden: m.ne_godny, ne_nuzhna: 0 } }));

type Tpl = { name: string; art: string; price: number; nal: Tovar["nalichie"]; st: StadiyaStatus[]; sost: Sostoyanie; why: string | null; note?: string; color: string };
// Строки макета: модель есть · очередь · поворот · нет габаритов · ковёр · нет в наличии · нет фото; восьмая — «Модель есть» с замечанием (сверка c3, п. 3).
const TPL: Tpl[] = [
  { name: "Диван угловой «Монреаль»", art: "80412311", price: 64990, nal: "есть", st: ["ok", "ok", "ok", "ok", "ok"], sost: "model_est", why: null, color: "#8c9b8e" },
  { name: "Кресло «Отто»", art: "80412377", price: 18999, nal: "есть", st: ["ok", "ok", "ok", "ok", "zhdet"], sost: "goden", why: "очередь", color: "#b8805a" },
  { name: "Шкаф-купе «Прайм» 180", art: "80455120", price: 32490, nal: "есть", st: ["ok", "ok", "ok", "ok", "net"], sost: "ne_goden", why: "ждёт поворота +1", color: "#c8b79b" },
  { name: "Стол обеденный «Берген»", art: "80422231", price: 12400, nal: "есть", st: ["ok", "ok", "net", "ne_doshel", "ne_doshel"], sost: "ne_goden", why: "нет габаритов", color: "#8a5a3c" },
  { name: "Ковёр «Сахара» 160×230", art: "80233019", price: 9299, nal: "есть", st: ["ok", "ok", "ok", "ok", "ne_nuzhno"], sost: "ne_nuzhna", why: "ковёр", color: "#d9a971" },
  { name: "Тумба «Лайн»", art: "80410912", price: 4150, nal: "нет", st: ["net", "ne_doshel", "ne_doshel", "ne_doshel", "ne_doshel"], sost: "ne_goden", why: "нет в наличии", color: "#a3a38a" },
  { name: "Люстра «Орбита»", art: "80422104", price: 7990, nal: "?", st: ["ok", "net", "ne_doshel", "ne_doshel", "ne_doshel"], sost: "ne_goden", why: "нет фото", color: "#7d7d6a" },
  { name: "Пуф «Сити»", art: "93965118", price: 8490, nal: "нет", st: ["ok", "ok", "ok", "ok", "ok"], sost: "model_est", why: null, note: "сейчас нет в наличии", color: "#9aa7b4" },
];
const TEXT: Record<number, string> = { 0: "активен, в наличии", 1: "фото живое", 2: "280 × 175 × 86", 3: "3 из 6", 4: "допущена" };
const SCORES = [8.2, 6.9, 4.1, 7.4, 5.8, 3];
const pic = (c: string): string => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect x="10" y="20" width="44" height="26" rx="6" fill="${c}"/></svg>`)}`;

function product(mid: number, i: number, feedCount: number, pool: Tpl[]): Tovar {
  const t = pool[i % pool.length] as Tpl;
  const ext = String(80_000_000 + i);
  return {
    vozrast_v_etape_dnej: null, status_proverki: null, itog: null, gk: null, id: `${mid}_${ext}`, nazvanie: i < pool.length ? t.name : `${t.name} № ${i}`, artikul: i < pool.length ? t.art : ext, cena: t.price + (i < pool.length ? 0 : (i % 40) * 10),
    preview: t.st[1] === "net" ? null : pic(t.color), fid: `${mid}-${(i % feedCount) + 1}`, nalichie: t.nal,
    put3d: STADII.map((stadiya, k) => ({ stadiya, status: t.st[k] ?? "ne_doshel", tekst: null, kogda: null })), sostoyanie: t.sost, prichina: t.why, zamechanie: t.note ?? null, ssylka_sait: `https://example.test/p/${ext}`,
  };
}

const cache = new Map<number, Tovar[]>();
// Статус проверки (ручка a14 его пока не отдаёт): у «Модель есть» — по чётности номера, отметки владельца хранятся в памяти заглушки; у остальных статуса нет.
const otmetki = new Map<string, StatusProverki>();
const itogi = new Map<string, Itog>();
const braki = new Map<string, number>();
const statusZ = (t: Tovar): StatusProverki | null => (t.sostoyanie !== "model_est" ? null : (otmetki.get(t.id) ?? (Number(t.id.split("_")[1]) % 2 === 0 ? "ozhidaet_proverki" : "proveren")));
const gkZ = (id: string): string => `gk-${id}`;
const withStatus = <T extends Tovar>(t: T): T => {
  const status = statusZ(t);
  return { ...t, status_proverki: status, itog: itogi.get(t.id) ?? itogOfStatus(status), gk: t.sostoyanie === "model_est" ? gkZ(t.id) : null };
};

const all = (mid: number): Tovar[] => {
  const hit = cache.get(mid);
  if (hit) return hit;
  const shop = SHOPS.find((s) => s.id === mid);
  // Магазин без готовых моделей (model_est = 0) — без шаблонов «Модель есть»: цифры шапки и список сходятся
  const pool = shop?.model_est === 0 ? TPL.filter((x) => x.sost !== "model_est") : TPL;
  const list = Array.from({ length: shop?.tovarov ?? 0 }, (_, i) => product(mid, i, shop?.fidov ?? 1, pool));
  cache.set(mid, list);
  return list;
};

export function fidy(mid: number): Fid[] {
  const shop = SHOPS.find((s) => s.id === mid);
  if (!shop) return [];
  const quarantine = shop.status === "Карантин";
  return Array.from({ length: shop.fidov }, (_, i) => {
    const base = Math.round(shop.tovarov / shop.fidov);
    const prinyato = quarantine ? 11131 : base;
    return {
      id: `${mid}-${i + 1}`, url: null, istochnik: i === 0 ? "Гдеслон" : null, zagruzhen: shop.obnovlen, poslednij_uspeshnyj: { kogda: iso(27), prinyato: quarantine ? 16774 : base },
      raspisanie: "каждый день в 10:40 по Лондону; загрузка: через ≈1 ч после старта", sleduyushchij_start: new Date(NOW.getTime() + 25_700_000).toISOString(), fajl: { data_fajla: "2026-12-29T13:12:00Z", offerov: base, sostoyanie: "fresh" }, prinuditelno: false, prinyat_dostupno: false, bylo: quarantine ? 16774 : base, itog: shop.status === "Карантин" ? "shrunk" : shop.status === "Давно не обновлялся" ? "stale" : "ok", karantin: quarantine, magazin: mid, vzyato: base, prinyato,
      dolya_pct: quarantine ? 66 : 100, porog_pct: 70, tovarov: base,
      istoriya: Array.from({ length: 30 }, (_, d) => ({
        data: new Date(NOW.getTime() - (29 - d) * 86_400_000).toISOString().slice(0, 10), prinyato: d === 29 ? prinyato : 16774 - (d % 3) * 120,
        itog: d === 29 && quarantine ? ("shrunk" as const) : ("ok" as const),
      })),
    };
  });
}

export function karta(mid: number, id: string): TovarKarta | null {
  const t = all(mid).find((x) => x.id === id);
  if (!t) return null;
  const bad = t.sostoyanie === "ne_goden";
  return {
    ...withStatus(t), proverka: otmetki.has(t.id) ? { kto: "+7 ••• 12-34", kogda: iso(0.5) } : null, put3d: t.put3d.map((s, k) => ({ ...s, tekst: s.status === "ok" ? (TEXT[k] ?? null) : k === 4 ? t.prichina : null })),
    tip: "диван", gabarity: { w: 280, d: 175, h: 86 }, zamechaniya: t.sostoyanie === "model_est" && t.zamechanie ? [t.zamechanie] : [], etap: bad ? 4 : null, kod: bad ? "orientation_review_pending" : null,
    stil: t.sostoyanie === "ne_nuzhna" ? null : "sovremennyj",
    // Баллы — как в макете, только у «годен»/«модель есть» с «нет данных» у остальных: конвейер баллов пока не отдаёт (честная пометка)
    stili: t.sostoyanie === "ne_nuzhna" ? null : { porog: 6.6, ocenen_kogda: iso(24 * 8), ocenki: (["sovremennyj", "minimalizm", "neoklassika", "skandi", "dzhapandi", "loft"] as const).map((stil, k) => ({ stil, ocenka: t.sostoyanie === "ne_goden" ? null : (SCORES[k] ?? null), proshel: t.sostoyanie === "ne_goden" ? null : (SCORES[k] ?? 0) >= 6.6 })) },
    nalichie_svedeniya: { osnovanie: "kartochka", provereno_kogda: iso(17), fid_videl_kogda: iso(1) }, status_kataloga: "active", fid_domain: SHOPS.find((s) => s.id === mid)?.domain ?? "",
    ssylka_3d: t.sostoyanie === "model_est" ? `/rt/${t.id}.glb` : null,
    prichiny: bad ? [{ kod: "orientation_review_pending", fraza: "ждёт поворота" }, { kod: "family_colour_mismatch:дуб→белый", fraza: "цвет не совпал: дуб → белый" }] : [],
  };
}

export function queryTovary(mid: number, q: ListQuery) {
  const needle = q.q.trim().toLowerCase();
  const found = all(mid).filter((t) => (!needle || t.nazvanie.toLowerCase().includes(needle) || (t.artikul ?? "").includes(needle))
    && (q.fid === "all" || t.fid === q.fid) && (q.nalichie === "all" || t.nalichie === q.nalichie) && (q.sostoyanie === "all" || t.sostoyanie === q.sostoyanie)
    && (q.proverka === "all" || statusZ(t) === q.proverka));
  const pages = Math.max(1, Math.ceil(found.length / TOVARY_PER_PAGE));
  return {
    svezhest, magazin: { id: mid, domain: SHOPS.find((s) => s.id === mid)?.domain ?? "" }, naideno: found.length, vsego: all(mid).length, page: q.page,
    per_page: TOVARY_PER_PAGE, stranic: pages, items: found.slice((q.page - 1) * TOVARY_PER_PAGE, q.page * TOVARY_PER_PAGE).map(withStatus),
  };
}

export const zaglushkiApi: Api = {
  magaziny: async () => ({
    svezhest, itogo: { tovarov: 50253, model_est: 2663, model_prinyato: null, trebuyut_vnimaniya: SHOPS.filter((s) => s.status === "Карантин" || s.status === "Давно не обновлялся").length }, magaziny: SHOPS, fidy_bez_magazina: [{ fid: "e2fccbea46", offerov: 0, data_fajla: null }],
  }),
  tovary: async (mid, q) => queryTovary(mid, q),
  fidy: async (mid) => ({ svezhest, fidov: SHOPS.find((s) => s.id === mid)?.fidov ?? 0, vtoroj_fid_ne_podklyuchen: (SHOPS.find((s) => s.id === mid)?.fidov ?? 0) < 2, fidy: fidy(mid) }),
  otmetka: async (_mid: number, id: string, d: Deystvie, gk: string, _comment?: string) => {
    const t = Object.values(Object.fromEntries(SHOPS.flatMap((m) => all(m.id).map((x) => [x.id, x] as const)))).find((x) => x.id === id);
    if (!t || t.sostoyanie !== "model_est") throw new ApiError(404, "not_found");
    if (gk !== gkZ(id)) throw new ApiError(409, "stale");
    // как ручка a11: «Проверен» — проверен; «Брак» — ждёт переделки, третий брак подряд — ждёт замены; «Не брак» — снят брак (в трёх статусах — проверен), у не-брака ничего не меняет
    const it = itogi.get(id);
    if (d === "proveren") { itogi.set(id, "proveren"); otmetki.set(id, "proveren"); }
    else if (d === "brak") { const n = (braki.get(id) ?? 0) + 1; braki.set(id, n); itogi.set(id, n >= 3 ? "zamena" : "brak"); otmetki.set(id, "ozhidaet_peredelki"); }
    else if (it === "brak") { itogi.set(id, "ne_brak"); otmetki.set(id, "proveren"); }
    const otvet = { ok: true as const, id, status_proverki: statusZ(t) ?? ("ozhidaet_proverki" as const), itog: itogi.get(id) ?? (statusZ(t) === "proveren" ? "proveren" : "ozhidaet"), kto: "+7 ••• 12-34", kogda: "2026-12-29T20:00:00.000Z", gk };
    return otvet;
  },
  tovar: async (mid, id) => {
    const k = karta(mid, id);
    if (!k) throw new ApiError(404);
    return { svezhest, tovar: k };
  },
};
