// Данные состояния «p-forma» экрана «Подписка» кабинета (M7, план Астры №616, Z3126): форма «Оформить подписку» заполнена, но число для счёта (31) вне 1–28 —
// у поля красная подпись «Число от 1 до 28.», кнопка «Оформить подписку» неактивна, рядом причина «Не хватает: число месяца от 1 до 28.».
// Источник — макет `maket-vse/vozdukh/m7/maket.html` (блок `P_FORMA`, меню кабинета из `Ramka`) и строки из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m7, состояние p-forma);
// «Макет · данные условные»: имя, компания, ИНН и почта условные (почта — в зарезервированной зоне `.example`), настоящих людей, адресов и ключей здесь нет.
// Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид», на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид выводится только из входных данных. «p-forma» — это когда всё остальное в форме верно, а число для счёта вне 1–28. Если число для счёта годится — форма готова
// (кнопка активна), это другое состояние; если неверно что-то ещё (число планировок, ИНН, месяц…) — такого состояния в макете нет. В обоих случаях функция бросает ошибку, а не рисует «p-forma».

export type MenyuGruppa = { nazvanie: string; punkty: string[] };

export type PFormaVhod = {
  kompaniya: string;
  akkaunt: { imya: string; rol: string };
  menyu: MenyuGruppa[];
  tekushchij: string;
  forma: {
    /** Планировок в месяц — как набрано. */
    kolvo: string;
    /** Число для счёта — как набрано. */
    den: string;
    pervyj_schet: { mesyac: number; god: number };
    pochta: string;
    organizaciya: string;
    inn: string;
    kpp: string;
  };
  /** Цена одной планировки в рублях при таком пакете (из тарифа; тариф сюда не копируем). */
  tsena_za_plan: number;
};

export const MENYU_KABINETA: MenyuGruppa[] = [
  { nazvanie: "Работа", punkty: ["Задания", "Подключение сайта", "Компания"] },
  { nazvanie: "Деньги", punkty: ["Лимит", "История", "Отчёт", "Возврат остатка", "Отчёт для акта", "Месячный акт", "Подписка", "Доход по ссылкам"] },
  { nazvanie: "Справка", punkty: ["Инструкция для программиста", "Проверка подключения"] },
];

/** Вход состояния из макета: 200 планировок по 150 ₽, число для счёта «31», первый счёт январь 2027, условные почта, организация, ИНН и КПП. */
export const P_FORMA_VHOD: PFormaVhod = {
  kompaniya: "ООО «Мебель-Юг» (условно)",
  akkaunt: { imya: "Анна К.", rol: "администратор" },
  menyu: MENYU_KABINETA,
  tekushchij: "Подписка",
  forma: { kolvo: "200", den: "31", pervyj_schet: { mesyac: 1, god: 2027 }, pochta: "anna@romashka.example", organizaciya: "ООО «Ромашка»", inn: "7700000000", kpp: "770001001" },
  tsena_za_plan: 150,
};

export const MESYACY = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"] as const;

export type PolePFormy = { podpis: string; znachenie: string; oshibka?: string; podskazka?: string; vo_vsyu_shirinu: boolean };
export type PFormaVid = {
  sostoyanie: "p-forma";
  shapka: { logo: string; kompaniya: string; akkaunt: string; vyhod: string };
  menyu: { gruppy: { nazvanie: string; punkty: { nazvanie: string; tekushchij: boolean }[] }[] };
  zagolovok: string;
  podpis: string;
  karta: { zagolovok: string; polya: PolePFormy[]; itog: string };
  knopki: { otmena: string; oformit: { podpis: string; dostupna: boolean }; pochemu: string };
  /** Подсказки «?» — всплывают, на экране не видны: текст и к чему относятся. */
  podskazki: { k: string; tekst: string }[];
  /** Видимый текст ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): меню, потом страница; значения из одних цифр и подсказки «?» извлечение не берёт; без «Макет · данные условные» и «Меню». */
  tekst: string[];
};

/** «30000» → «30 000» (обычный пробел, как в макете). */
export const rubli = (n: number): string => String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

const CELOE = /^[1-9]\d*$/;

/** Ожидаемый вид экрана «Подписка» в состоянии «число для счёта вне 1–28». Бросает `RangeError`, если это не оно. */
export function pForma(vhod: PFormaVhod = P_FORMA_VHOD): PFormaVid {
  const f = vhod.forma;
  if (!CELOE.test(f.kolvo)) throw new RangeError(`Число планировок «${f.kolvo}» — не положительное целое: такого состояния в макете нет`);
  if (!Number.isInteger(vhod.tsena_za_plan) || vhod.tsena_za_plan < 1) throw new RangeError(`Цена планировки ${vhod.tsena_za_plan} — не положительное целое`);
  if (!/^\d{1,3}$/.test(f.den)) throw new RangeError(`Число для счёта «${f.den}» — не число из 1–3 цифр: такого состояния в макете нет`);
  const den = Number(f.den);
  if (den >= 1 && den <= 28) throw new RangeError(`Число для счёта ${den} годится — форма готова, это не «p-forma»`);
  const { mesyac, god } = f.pervyj_schet;
  if (!Number.isInteger(mesyac) || mesyac < 1 || mesyac > 12 || !Number.isInteger(god) || god < 2000 || god > 2100) throw new RangeError(`Первый счёт ${mesyac}.${god} — не месяц и год`);
  if (!/^[^@\s]+@[^@\s]+\.(example|test|invalid)$/i.test(f.pochta)) throw new RangeError("Почта не из зарезервированной зоны .example/.test/.invalid — в данных не должно быть настоящих адресов");
  if (f.organizaciya.trim() === "") throw new RangeError("Организация пуста: такого состояния в макете нет");
  if (!/^(\d{10}|\d{12})$/.test(f.inn)) throw new RangeError(`ИНН «${f.inn}» — не 10 и не 12 цифр`);
  if (f.kpp !== "" && !/^\d{9}$/.test(f.kpp)) throw new RangeError(`КПП «${f.kpp}» — не 9 цифр`);
  const punkty = vhod.menyu.flatMap((g) => g.punkty);
  if (!punkty.includes(vhod.tekushchij)) throw new RangeError(`Нет пункта меню «${vhod.tekushchij}»`);

  const shapka = { logo: "RemLab Кабинет", kompaniya: vhod.kompaniya, akkaunt: `${vhod.akkaunt.imya} · ${vhod.akkaunt.rol} ·`, vyhod: "Выйти" };
  const menyu = { gruppy: vhod.menyu.map((g) => ({ nazvanie: g.nazvanie, punkty: g.punkty.map((p) => ({ nazvanie: p, tekushchij: p === vhod.tekushchij })) })) };
  const kolvo = Number(f.kolvo);
  const itog = `${kolvo} × ${vhod.tsena_za_plan} ₽ = ${rubli(kolvo * vhod.tsena_za_plan)} ₽ в месяц`;
  const TIP_DEN = "От 1 до 28. Если выпало на выходной — счёт в ближайший рабочий день.";
  const polya: PolePFormy[] = [
    { podpis: "Планировок в месяц", znachenie: f.kolvo, podskazka: "Чем больше в месяц, тем дешевле каждая.", vo_vsyu_shirinu: false },
    { podpis: "Число для счёта", znachenie: f.den, oshibka: "Число от 1 до 28.", podskazka: TIP_DEN, vo_vsyu_shirinu: false },
    { podpis: "Первый счёт", znachenie: `${MESYACY[mesyac - 1]} ${god}`, vo_vsyu_shirinu: false },
    { podpis: "Почта для счетов", znachenie: f.pochta, vo_vsyu_shirinu: true },
    { podpis: "Организация или ИП", znachenie: f.organizaciya, vo_vsyu_shirinu: true },
    { podpis: "ИНН", znachenie: f.inn, podskazka: "10 или 12 цифр.", vo_vsyu_shirinu: false },
    { podpis: "КПП", znachenie: f.kpp, podskazka: "Не обязательно.", vo_vsyu_shirinu: false },
  ];
  const karta = { zagolovok: "Оформить подписку", polya, itog };
  const knopki = { otmena: "Отмена", oformit: { podpis: "Оформить подписку", dostupna: false }, pochemu: "Не хватает: число месяца от 1 до 28." };
  const podskazki = [
    { k: "Оформить подписку", tekst: "Оплачивать не обязательно: пока счёт не оплачен, ничего не меняется. Отменить можно в любой момент." },
    ...polya.filter((p) => p.podskazka).map((p) => ({ k: p.podpis, tekst: p.podskazka! })),
  ];
  const voVsehStrokah = (p: PolePFormy) => [p.podpis, ...(p.oshibka ? [p.oshibka] : []), ...(/^\d+$/.test(p.znachenie) || p.znachenie === "" ? [] : [p.znachenie])];
  const tekst = [
    shapka.logo,
    ...menyu.gruppy.flatMap((g) => [g.nazvanie, ...g.punkty.map((p) => p.nazvanie)]),
    shapka.kompaniya, shapka.akkaunt, shapka.vyhod,
    "Подписка", "Счёт каждый месяц — без повторного оформления.",
    karta.zagolovok,
    polya[0]!.podpis, itog,
    ...polya.slice(1).flatMap(voVsehStrokah),
    knopki.otmena, knopki.oformit.podpis, knopki.pochemu,
  ];
  return { sostoyanie: "p-forma", shapka, menyu, zagolovok: "Подписка", podpis: "Счёт каждый месяц — без повторного оформления.", karta, knopki, podskazki, tekst };
}
