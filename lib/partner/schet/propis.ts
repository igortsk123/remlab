// Сумма прописью для счёта (Z120): «Сто двадцать три тысячи четыреста пятьдесят шесть рублей 78 копеек» — как пишут 1С и банки.
// Деньги — целые копейки (без дробей с плавающей точкой). До 999 999 999 999 руб. 99 коп.

const EDINICY_M = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"];
const EDINICY_Z = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"];
const DESYAT_DVADCAT = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"];
const DESYATKI = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"];
const SOTNI = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"];

type Rod = "m" | "z";
/** Разряды: [один, два–четыре, пять и больше], род числительного. */
const RAZRYADY: { formy: [string, string, string]; rod: Rod }[] = [
  { formy: ["рубль", "рубля", "рублей"], rod: "m" },
  { formy: ["тысяча", "тысячи", "тысяч"], rod: "z" },
  { formy: ["миллион", "миллиона", "миллионов"], rod: "m" },
  { formy: ["миллиард", "миллиарда", "миллиардов"], rod: "m" },
];

/** Форма слова по числу: 1 рубль, 2 рубля, 5 рублей, 11 рублей, 21 рубль. */
export function forma(n: number, formy: readonly [string, string, string]): string {
  const d = n % 100;
  if (d >= 11 && d <= 19) return formy[2];
  const e = n % 10;
  if (e === 1) return formy[0];
  if (e >= 2 && e <= 4) return formy[1];
  return formy[2];
}

/** Трёхзначная группа словами (0 → пусто). */
function troyka(n: number, rod: Rod): string[] {
  const s = Math.floor(n / 100);
  const d = Math.floor((n % 100) / 10);
  const e = n % 10;
  const out: string[] = [];
  if (s) out.push(SOTNI[s]!);
  if (d === 1) out.push(DESYAT_DVADCAT[e]!);
  else {
    if (d) out.push(DESYATKI[d]!);
    if (e) out.push((rod === "z" ? EDINICY_Z : EDINICY_M)[e]!);
  }
  return out;
}

/** Целые рубли словами со словом «рубль» в нужной форме: 0 → «ноль рублей». */
export function rubliSlovami(rub: number): string {
  if (!Number.isSafeInteger(rub) || rub < 0 || rub > 999_999_999_999) throw new Error(`сумма прописью: рубли вне 0…999 999 999 999 (${rub})`);
  if (rub === 0) return "ноль рублей";
  const slova: string[] = [];
  let ost = rub;
  const gruppy: number[] = [];
  while (ost > 0) {
    gruppy.push(ost % 1000);
    ost = Math.floor(ost / 1000);
  }
  for (let i = gruppy.length - 1; i >= 0; i--) {
    const g = gruppy[i]!;
    const r = RAZRYADY[i]!;
    if (g === 0 && i > 0) continue;
    slova.push(...troyka(g, r.rod));
    if (i > 0) slova.push(forma(g, r.formy));
  }
  slova.push(forma(gruppy[0]!, RAZRYADY[0]!.formy));
  return slova.join(" ");
}

/** Сумма в копейках → «Сто двадцать три рубля 45 копеек» (рубли словами с большой буквы, копейки цифрами — как в счетах 1С). */
export function summaPropisyu(kop: number): string {
  if (!Number.isSafeInteger(kop) || kop < 0) throw new Error(`сумма прописью: нужны целые копейки ≥ 0 (${kop})`);
  const rub = Math.floor(kop / 100);
  const k = kop % 100;
  const s = `${rubliSlovami(rub)} ${String(k).padStart(2, "0")} ${forma(k, ["копейка", "копейки", "копеек"])}`;
  return s.charAt(0).toUpperCase() + s.slice(1);
}
