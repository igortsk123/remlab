// Поля договора, которые предлагает разбор подписанного договора (Z179), и их проверка КОДОМ — модель ничего не решает:
// ИНН (10/12 знаков с контрольными суммами), КПП (9), ОГРН (13/15 с контрольной цифрой), дата, номер. Не прошло — поле красное, галочки нет.
// Чистые функции без базы и сети: их гоняют и тесты, и сервер, и окно владельца.

export const POLYA = ["nomer", "data", "nazvanie", "inn", "kpp", "ogrn", "adres", "podpisant"] as const;
export type Pole = (typeof POLYA)[number];
export const POLE_LABEL: Record<Pole, string> = {
  nomer: "Номер договора", data: "Дата договора", nazvanie: "Юр. название", inn: "ИНН", kpp: "КПП", ogrn: "ОГРН", adres: "Адрес", podpisant: "Подписант",
};
/** Колонка карточки партнёра (`partners`) для каждого поля. Список закрытый: только отсюда пишет «Подставить». */
export const POLE_KOLONKA: Record<Pole, string> = {
  nomer: "contract_no", data: "contract_date", nazvanie: "legal_name", inn: "inn", kpp: "kpp", ogrn: "ogrn", adres: "address", podpisant: "contract_signer",
};

export type Uverennost = "vysokaya" | "srednyaya" | "nizkaya" | "net";
export type Podpisan = "da" | "net" | "ne_vidno";
/** Что нашла модель по одному полю, уже очищенное и проверенное. */
export type Naydeno = { value: string | null; evidence: string | null; stranica: number | null; uverennost: Uverennost; problema: string | null };
export type Predlozhenie = { podpisan: Podpisan; polya: Record<Pole, Naydeno> };

const digits = (s: string): string => s.replace(/[\s -]/g, "");
const NUM = (s: string) => s.split("").map(Number);
const weighted = (d: number[], w: number[]): number => d.reduce((a, x, i) => a + x * (w[i] ?? 0), 0) % 11 % 10;

/** ИНН: 10 знаков (организация) или 12 (ИП/человек), контрольные цифры по алгоритму ФНС. */
export function innOk(v: string): boolean {
  if (!/^\d+$/.test(v)) return false;
  const d = NUM(v);
  if (v.length === 10) return weighted(d.slice(0, 9), [2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[9];
  if (v.length === 12) return weighted(d.slice(0, 10), [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[10] && weighted(d.slice(0, 11), [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[11];
  return false;
}
/** КПП: 9 знаков (у организации; у ИП его нет). Буквы в 5–6-м знаках у иностранных организаций — не наш случай, отказ. */
export const kppOk = (v: string): boolean => /^\d{9}$/.test(v);
/** ОГРН (13) — остаток от деления первых 12 на 11; ОГРНИП (15) — первых 14 на 13; последняя цифра — младший разряд остатка. */
export function ogrnOk(v: string): boolean {
  if (!/^\d+$/.test(v)) return false;
  if (v.length === 13) return Number(BigInt(v.slice(0, 12)) % 11n % 10n) === Number(v[12]);
  if (v.length === 15) return Number(BigInt(v.slice(0, 14)) % 13n % 10n) === Number(v[14]);
  return false;
}
/** Настоящий день ГГГГ-ММ-ДД, не позже `today` и не раньше 2000 года. */
export function dataOk(v: string, today: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return false;
  if (new Date(`${v}T00:00:00Z`).toISOString().slice(0, 10) !== v) return false;
  return v >= "2000-01-01" && v <= today;
}

const clean = (v: unknown, max: number): string | null => {
  if (typeof v !== "string") return null;
  const t = v.replace(/[\u0000-\u001f\u007f<>]/g, " ").replace(/\s+/g, " ").trim();
  return t === "" ? null : t.slice(0, max);
};
const UV = new Set<string>(["vysokaya", "srednyaya", "nizkaya", "net"]);
const asObj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

function naydeno(raw: unknown, norm: (s: string) => string | null, problema: (v: string) => string | null): Naydeno {
  const o = asObj(raw);
  const s = clean(o.value, 400);
  const v = s === null ? null : norm(s);
  const uv = typeof o.uverennost === "string" && UV.has(o.uverennost) ? (o.uverennost as Uverennost) : "net";
  const st = typeof o.stranica === "number" && Number.isInteger(o.stranica) && o.stranica >= 1 && o.stranica <= 999 ? o.stranica : null;
  return { value: v, evidence: clean(o.evidence, 200), stranica: st, uverennost: v === null ? "net" : uv, problema: v === null ? null : problema(v) };
}

/**
 * Ответ модели → предложение. Любой мусор в ответе не роняет разбор: поле просто «не найдено». Перекрёстные проверки: КПП у ИП не бывает,
 * длина ОГРН должна соответствовать ИНН (13 — организация, 15 — ИП).
 */
export function razobrat(raw: unknown, today: string): Predlozhenie {
  const r = asObj(raw);
  const only = (re: RegExp) => (s: string): string | null => (re.test(digits(s)) ? digits(s) : s);
  const nomer = naydeno(r.nomer, (s) => s.replace(/^№\s*/, "").slice(0, 40), (v) => (v.length > 40 ? "Номер длиннее 40 знаков" : null));
  const data = naydeno(r.data, (s) => s, (v) => (dataOk(v, today) ? null : "Дата не похожа на настоящую (ГГГГ-ММ-ДД, не из будущего)"));
  const nazvanie = naydeno(r.nazvanie, (s) => s, (v) => (v.length < 2 ? "Слишком короткое название" : null));
  const inn = naydeno(r.inn, only(/^\d+$/), (v) => (innOk(v) ? null : "ИНН не проходит проверку контрольных цифр"));
  const kpp = naydeno(r.kpp, only(/^\d+$/), (v) => (kppOk(v) ? null : "КПП — ровно 9 цифр"));
  const ogrn = naydeno(r.ogrn, only(/^\d+$/), (v) => (ogrnOk(v) ? null : "ОГРН не проходит проверку контрольной цифры"));
  const adres = naydeno(r.adres, (s) => s, (v) => (v.length < 5 ? "Слишком короткий адрес" : null));
  const dolzh = naydeno(r.podpisant_dolzhnost, (s) => s, () => null);
  const fio = naydeno(r.podpisant_fio, (s) => s, () => null);
  const podpisant: Naydeno = {
    value: fio.value === null ? null : dolzh.value ? `${dolzh.value}, ${fio.value}` : fio.value,
    evidence: fio.evidence ?? dolzh.evidence, stranica: fio.stranica ?? dolzh.stranica,
    uverennost: fio.value === null ? "net" : fio.uverennost, problema: null,
  };
  // перекрёстные проверки
  if (inn.value && !inn.problema) {
    if (kpp.value && inn.value.length === 12) kpp.problema ??= "У ИП КПП не бывает — проверьте, чьи это реквизиты";
    if (ogrn.value && !ogrn.problema) {
      if (inn.value.length === 10 && ogrn.value.length !== 13) ogrn.problema = "У организации ОГРН — 13 цифр, а ИНН — 10";
      if (inn.value.length === 12 && ogrn.value.length !== 15) ogrn.problema = "У ИП ОГРНИП — 15 цифр, а ИНН — 12";
    }
  }
  const p = typeof r.podpisan === "string" && ["da", "net", "ne_vidno"].includes(r.podpisan) ? (r.podpisan as Podpisan) : "ne_vidno";
  return { podpisan: p, polya: { nomer, data, nazvanie, inn, kpp, ogrn, adres, podpisant } };
}

/** Что сейчас в карточке (значения для сравнения): строки, пусто — null. */
export type Tekushchee = Record<Pole, string | null>;
export type Status = "izmenit" | "sovpalo" | "net" | "oshibka";
/** Строка таблицы «было → станет». `galochka` — отмечена ли по умолчанию (только «изменить» без ошибки). */
export type Stroka = { pole: Pole; label: string; bylo: string | null; stanet: string | null; status: Status; problema: string | null; evidence: string | null; stranica: number | null; uverennost: Uverennost; galochka: boolean };

const same = (pole: Pole, a: string | null, b: string | null): boolean => {
  if (a === null || b === null) return a === b;
  const n = (x: string) => (pole === "inn" || pole === "kpp" || pole === "ogrn" ? digits(x) : x.replace(/\s+/g, " ").trim().toLowerCase());
  return n(a) === n(b);
};

export function sravnit(pr: Predlozhenie, now: Tekushchee): Stroka[] {
  return POLYA.map((pole) => {
    const f = pr.polya[pole];
    const bylo = now[pole];
    const status: Status = f.value === null ? "net" : f.problema ? "oshibka" : same(pole, bylo, f.value) ? "sovpalo" : "izmenit";
    return { pole, label: POLE_LABEL[pole], bylo, stanet: f.value, status, problema: f.problema, evidence: f.evidence, stranica: f.stranica, uverennost: f.uverennost, galochka: status === "izmenit" };
  });
}
