// Z3137 (план Астры, задача 649, тип А): данные состояния «Владелец: компания не выбрана» экрана «Проверка подключения» (макет m7, состояние v-vladelec).
// Чистая функция: из известных входных данных (какая компания выбрана, есть ли файл, загружена ли планировка, готов ли статус) получается вид экрана —
// поле выбора компании, подсказка, четыре шага с кнопками (какая активна, какая серая). Пока компания не выбрана, все кнопки серые.
// Без секретов и настоящих людей: «ООО «Ромашка»» — условная компания из макета («Макет · данные условные»).
// Источник строк: maket-vse/sverka-en-dannye/izvlecheno.json (m7 → v-vladelec) и vozdukh/m7/maket.src.html (V_VLAD, V, STEP, GO).
// Страницу и чужие фикстуры не трогает; ничего не импортирует — годится и для теста, и для будущей заливки в экран (задачи Б/В).

export interface M7VkhodVladelec {
  /** Название выбранной компании; `null` — не выбрана (состояние макета). */
  kompaniya: string | null;
  /** Имя выбранного файла планировки; `null` — файла нет. */
  fajl: string | null;
  /** Номер последней загруженной планировки; `null` — ещё ничего не загружали. */
  zagruzhennyjNomer: string | null;
  /** Статус загруженной планировки «Готово» — можно открыть тур. */
  statusGotov: boolean;
}

export interface M7Knopka {
  podpis: string;
  aktivna: boolean;
}

export interface M7Vladelec {
  zagolovok: string;
  podzagolovok: string;
  vybor: { podpis: string; znachenie: string; vybrana: boolean; podskazka: string };
  shagi: {
    ostatok: { nomer: 1; zagolovok: string; knopka: M7Knopka };
    zagruzka: {
      nomer: 2;
      zagolovok: string;
      fajl: { podpis: string; knopka: M7Knopka; podskazka: string };
      nomerPole: { podpis: string; placeholder: string };
      knopka: M7Knopka;
    };
    status: { nomer: 3; zagolovok: string; tekst: string; knopka: M7Knopka };
    tur: { nomer: 4; zagolovok: string; knopka: M7Knopka; podskazka: string };
  };
  primechanie: string;
}

/** Входные данные состояния в макете m7: владелец открыл проверку, компанию ещё не выбрал, ничего не загружал. */
export const VKHOD_VLADELEC: M7VkhodVladelec = Object.freeze({
  kompaniya: null,
  fajl: null,
  zagruzhennyjNomer: null,
  statusGotov: false,
});

export class M7VkhodError extends Error {}

function proverit(v: M7VkhodVladelec): void {
  if (v.kompaniya !== null && !v.kompaniya.trim()) throw new M7VkhodError("название компании пусто (не выбрана — null)");
  if (v.kompaniya === null && (v.fajl !== null || v.zagruzhennyjNomer !== null || v.statusGotov)) {
    throw new M7VkhodError("без выбранной компании нельзя выбрать файл, загрузить планировку или получить статус");
  }
  if (v.fajl !== null && !v.fajl.trim()) throw new M7VkhodError("имя файла пусто (нет файла — null)");
  if (v.zagruzhennyjNomer !== null && !v.zagruzhennyjNomer.trim()) throw new M7VkhodError("номер планировки пуст (не загружали — null)");
  if (v.statusGotov && v.zagruzhennyjNomer === null) throw new M7VkhodError("статус «Готово» бывает только у загруженной планировки");
}

/** Вид состояния по входным данным. Чистая: тот же вход → тот же результат, вход не меняется. */
export function sostoyanieVladelec(vkhod: M7VkhodVladelec = VKHOD_VLADELEC): M7Vladelec {
  proverit(vkhod);
  const vybrana = vkhod.kompaniya !== null;
  const est = (b: boolean): boolean => vybrana && b;
  return {
    zagolovok: "Проверка подключения",
    podzagolovok: "Только на тест-сайте. Запросы идут через настоящий API.",
    vybor: {
      podpis: "Проверять от имени компании",
      znachenie: vkhod.kompaniya ?? "— выберите —",
      vybrana,
      podskazka: vybrana ? "" : "Выберите компанию — кнопки станут активными.",
    },
    shagi: {
      ostatok: { nomer: 1, zagolovok: "Остаток", knopka: { podpis: "Остаток", aktivna: est(true) } },
      zagruzka: {
        nomer: 2,
        zagolovok: "Загрузить планировку",
        fajl: {
          podpis: "Файл",
          knopka: { podpis: "Выбрать файл или фото", aktivna: est(true) },
          podskazka: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).",
        },
        nomerPole: { podpis: "Номер · необязательно", placeholder: "проверка-<время>" },
        knopka: { podpis: "Загрузить планировку", aktivna: est(vkhod.fajl !== null) },
      },
      status: {
        nomer: 3,
        zagolovok: "Статус",
        tekst: vkhod.zagruzhennyjNomer === null ? "Сначала загрузите планировку." : `Планировка ${vkhod.zagruzhennyjNomer}`,
        knopka: { podpis: "Статус", aktivna: est(vkhod.zagruzhennyjNomer !== null) },
      },
      tur: {
        nomer: 4,
        zagolovok: "Открыть тур",
        knopka: { podpis: "Открыть тур", aktivna: est(vkhod.statusGotov) },
        podskazka: vkhod.statusGotov ? "Откроется в новой вкладке." : "Станет активной, когда статус — «Готово».",
      },
    },
    primechanie: "Макет · данные условные",
  };
}

/**
 * Все надписи состояния (кроме левого меню) в том порядке, как их выдаёт izvlecheno.json для m7/v-vladelec:
 * сперва видимый текст сверху вниз, затем атрибуты (подсказка «?» у файла, aria-label «Подсказка»).
 */
export function vseStroki(s: M7Vladelec): string[] {
  const z = s.shagi.zagruzka;
  const vidimye = [
    s.zagolovok,
    s.podzagolovok,
    s.vybor.podpis,
    s.vybor.znachenie,
    s.vybor.podskazka,
    s.shagi.ostatok.zagolovok,
    s.shagi.ostatok.knopka.podpis,
    z.zagolovok,
    z.fajl.podpis,
    z.fajl.knopka.podpis,
    z.nomerPole.podpis,
    z.nomerPole.placeholder,
    z.knopka.podpis,
    s.shagi.status.zagolovok,
    s.shagi.status.tekst,
    s.shagi.status.knopka.podpis,
    s.shagi.tur.zagolovok,
    s.shagi.tur.knopka.podpis,
    s.shagi.tur.podskazka,
    s.primechanie,
  ];
  return [...vidimye, z.fajl.podskazka, "Подсказка"];
}
