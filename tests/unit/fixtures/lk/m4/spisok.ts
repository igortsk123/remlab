// Фикстура M4 «Магазины», состояние `spisok` (план Астры №151, Z3089): входной снимок + ожидаемый вид списка.
// Источник строк — макет vozdukh/m4 (SHOPS, STATS, FRESH) и sverka-en-dannye/izvlecheno.json (ключ m4, состояние spisok).
// Данные условные, как и в макете («Макет · данные условные»): ни секретов, ни настоящих людей, ни выдуманных данных стенда.
// Чего макет не показывает (годен/не годен/не нужна), добавлено минимально: «годен без модели» = товаров − модель есть, остальные 0 — только чтобы сумма сходилась с «товаров».
import { STIL_POROG, type Magazin, type MagaziniOtvet, type SnimokMagazin, type SnimokMagaziny } from "@/contracts/magaziny";
import { buildMagaziny } from "@/lib/admin/magaziny/view";
import { fmtDay } from "@/lib/admin/dates";

/** Момент «сейчас» в состоянии: макет пишет «Данные на 30.12 06:00» и «вчера» = 29 дек. Лондон зимой = UTC. */
export const NOW = Date.parse("2026-12-30T07:00:00Z");

type Stroka = {
  mid: number;
  magazin: string;
  tovarov: number;
  aktivnyh: number;
  v_nalichii: number;
  model_est: number;
  prinyato: number;
  obnovlen: string | null;
  status: SnimokMagazin["status"];
  pusto?: boolean;
};

// Порядок и числа — как в макете (SHOPS); mid условные, `novyj.example` — зарезервированный домен для примеров.
const STROKI: Stroka[] = [
  { mid: 1, magazin: "hoff.ru", tovarov: 23009, aktivnyh: 16774, v_nalichii: 0, model_est: 740, prinyato: 12, obnovlen: "2026-12-28T10:40:00Z", status: "karantin" },
  { mid: 2, magazin: "divan.ru", tovarov: 9975, aktivnyh: 6629, v_nalichii: 6583, model_est: 1805, prinyato: 38, obnovlen: "2026-12-29T10:40:00Z", status: "ok" },
  { mid: 3, magazin: "tvoydom.ru", tovarov: 11750, aktivnyh: 11727, v_nalichii: 6852, model_est: 740, prinyato: 5, obnovlen: "2026-12-29T10:40:00Z", status: "ok" },
  { mid: 4, magazin: "mdm-complect.ru", tovarov: 1166, aktivnyh: 823, v_nalichii: 0, model_est: 0, prinyato: 0, obnovlen: "2026-12-29T10:40:00Z", status: "ok" },
  { mid: 5, magazin: "h-f-l.ru", tovarov: 3, aktivnyh: 0, v_nalichii: 0, model_est: 0, prinyato: 0, obnovlen: null, status: "ustarel", pusto: true },
  { mid: 6, magazin: "novyj.example", tovarov: 0, aktivnyh: 0, v_nalichii: 0, model_est: 0, prinyato: 0, obnovlen: null, status: "net_zapuskov" },
];

const toSnimok = (s: Stroka): SnimokMagazin => ({
  mid: s.mid,
  magazin: s.magazin,
  tovarov: s.tovarov,
  aktivnyh: s.aktivnyh,
  v_nalichii: s.v_nalichii,
  v_3d: 0,
  sostoyaniya: { model_est: s.model_est, goden_net_modeli: s.tovarov - s.model_est, ne_goden: 0, ne_nuzhna: 0 },
  obnovlen: s.obnovlen,
  status: s.status,
  model_prinyato: s.prinyato,
  pusto: s.pusto ?? false,
  fidov: 1,
  fidy_spisok: [],
  zapuskov: 0,
  posledniy_zapusk: null,
});

/** Входные данные состояния: снимок `magaziny.json` из шести магазинов, сделан 30.12 06:00. */
export const SNIMOK: SnimokMagaziny = {
  sdelano: "2026-12-30T06:00:00Z",
  raspisanie: null,
  fajly_fidov: [],
  stili_porog: STIL_POROG,
  magaziny: STROKI.map(toSnimok),
  fidy: {},
};

// ── Вид, как на экране ──────────────────────────────────────────────────────

/** 23009 → «23 009» (обычный пробел, как в макете). */
export const chislo = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

const DAY = 86_400_000;
/** Подпись «Запуск»: сегодня / вчера / «28 дек»; успеха не было — «нет успеха». */
export function zapuskPodpis(iso: string | null, now: number): string {
  if (!iso) return "нет успеха";
  const d = (t: number): string => new Date(t).toISOString().slice(0, 10);
  if (d(Date.parse(iso)) === d(now)) return "сегодня";
  if (d(Date.parse(iso)) === d(now - DAY)) return "вчера";
  return fmtDay(iso);
}

export type StrokaVida = { magazin: string; tovarov: string; aktivnyh: string; vNalichii: string; modelEst: string; prinyato: string; zapusk: string; statusy: string[] };

/** Одна строка таблицы по готовому ответу ручки. «Статус»: статус магазина + «Пусто», если фид пустой, а статус другой (h-f-l.ru: оба). */
export function strokaVida(m: Magazin, now: number): StrokaVida {
  return {
    magazin: m.domain,
    tovarov: chislo(m.tovarov),
    aktivnyh: chislo(m.aktivnyh),
    vNalichii: m.v_nalichii === null ? "нет данных" : chislo(m.v_nalichii),
    modelEst: chislo(m.model_est),
    prinyato: m.model_prinyato === null ? "нет данных" : `из них принято ${chislo(m.model_prinyato)}`,
    zapusk: zapuskPodpis(m.obnovlen, now),
    statusy: m.pusto && m.status !== "Пусто" ? [m.status, "Пусто"] : [m.status],
  };
}

export type VidSpiska = {
  /** «Данные на 30.12 06:00» (Лондон). */
  dannyeNa: string;
  plitki: { tovarov: string; modelEst: string; prinyato: string; trebuyutVnimaniya: string };
  stroki: StrokaVida[];
};

/** Весь вид состояния `spisok` из входного снимка — чистая функция: тот же снимок и «сейчас» → тот же вид. */
export function vidSpiska(snimok: SnimokMagaziny = SNIMOK, now: number = NOW): { otvet: MagaziniOtvet; vid: VidSpiska } {
  const otvet = buildMagaziny(snimok, now);
  const t = new Date(snimok.sdelano);
  const p = (n: number): string => String(n).padStart(2, "0");
  return {
    otvet,
    vid: {
      dannyeNa: `Данные на ${p(t.getUTCDate())}.${p(t.getUTCMonth() + 1)} ${p(t.getUTCHours())}:${p(t.getUTCMinutes())}`,
      plitki: {
        tovarov: chislo(otvet.itogo.tovarov),
        modelEst: chislo(otvet.itogo.model_est),
        prinyato: otvet.itogo.model_prinyato === null ? "нет данных" : `из них принято ${otvet.itogo.model_prinyato}`,
        trebuyutVnimaniya: String(otvet.itogo.trebuyut_vnimaniya),
      },
      stroki: otvet.magaziny.map((m) => strokaVida(m, now)),
    },
  };
}

// ── Ожидаемое: числа макета, выписанные руками ──────────────────────────────

/** Строки таблицы ровно как в макете (SHOPS), по доменам; порядок на экране задаёт `buildMagaziny` (см. ПОРЯДОК_СПИСКА). */
export const OZHIDAEMYE_STROKI: Record<string, StrokaVida> = {
  "hoff.ru": { magazin: "hoff.ru", tovarov: "23 009", aktivnyh: "16 774", vNalichii: "нет данных", modelEst: "740", prinyato: "из них принято 12", zapusk: "28 дек", statusy: ["Карантин"] },
  "divan.ru": { magazin: "divan.ru", tovarov: "9 975", aktivnyh: "6 629", vNalichii: "6 583", modelEst: "1 805", prinyato: "из них принято 38", zapusk: "вчера", statusy: ["Успех"] },
  "tvoydom.ru": { magazin: "tvoydom.ru", tovarov: "11 750", aktivnyh: "11 727", vNalichii: "6 852", modelEst: "740", prinyato: "из них принято 5", zapusk: "вчера", statusy: ["Успех"] },
  "mdm-complect.ru": { magazin: "mdm-complect.ru", tovarov: "1 166", aktivnyh: "823", vNalichii: "нет данных", modelEst: "0", prinyato: "из них принято 0", zapusk: "вчера", statusy: ["Успех"] },
  "h-f-l.ru": { magazin: "h-f-l.ru", tovarov: "3", aktivnyh: "0", vNalichii: "0", modelEst: "0", prinyato: "из них принято 0", zapusk: "нет успеха", statusy: ["Давно не обновлялся", "Пусто"] },
  "novyj.example": { magazin: "novyj.example", tovarov: "0", aktivnyh: "0", vNalichii: "0", modelEst: "0", prinyato: "из них принято 0", zapusk: "нет успеха", statusy: ["Не запускался"] },
};

/** Порядок на экране: чем хуже статус, тем выше, дальше по числу товаров (правило `buildMagaziny`). В макете порядок другой — проблемные внизу. */
export const PORYADOK_SPISKA = ["hoff.ru", "h-f-l.ru", "novyj.example", "tvoydom.ru", "divan.ru", "mdm-complect.ru"];

/** Плитки по строкам снимка: 23 009 + 9 975 + 11 750 + 1 166 + 3 + 0; 740 + 1 805 + 740; 12 + 38 + 5; не «Успех» — три магазина. */
export const OZHIDAEMYE_PLITKI: VidSpiska["plitki"] = { tovarov: "45 903", modelEst: "3 285", prinyato: "из них принято 55", trebuyutVnimaniya: "3" };

/** Плитки, как написаны в макете. Расходятся с суммой его же строк: «Модель есть» 2 545 при сумме 3 285, «Требуют внимания» 4 при трёх магазинах не «Успех». */
export const PLITKI_V_MAKETE: VidSpiska["plitki"] = { tovarov: "45 903", modelEst: "2 545", prinyato: "из них принято 55", trebuyutVnimaniya: "4" };
