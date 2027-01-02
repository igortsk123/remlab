// «Где используется версия модели» (план Астры №1046, раздел «Связь с конвейером», дополнение 1041–1048; задача Z4134).
// Владелец выбирает товар и версию его модели и видит: в каких ТЕСТОВЫХ квартирах и комнатах эта версия стоит; из квартиры открывает её исходный товар.
// Читает связь «магазин → товар → версия модели → задание → комната → версия квартиры» из контракта `contracts/catalog-plan-binding.ts` (№1041) и не считает её заново:
// ключ товара всегда с магазином, поэтому одноимённые товары разных магазинов не смешиваются, а версии модели одного товара — тоже.
// Кабинет только ПОКАЗЫВАЕТ: подбор и генерацию делают другие направления (№2 3D, №5 /try, №7 товары), второго алгоритма подбора здесь нет.
// Чистые функции: без базы, сети, времени и денег; связи и названия приходят готовыми (где они хранятся и как читаются — другие задачи: таблиц и миграций здесь нет);
// входные данные не меняются.

import { gdeIspolzuetsya, klyuchKvartiry, klyuchTovara, sobratIndeks, type Konflikt, type Svyaz, type SvyazVhod, type TovarRef } from "@/contracts/catalog-plan-binding";
import { productHref } from "@/components/admin/magaziny/model";

/** Квартира из кабинета: `testovaya` — тестовая (настоящие квартиры покупателей сюда не показываем). */
export type KvartiraInfo = { id: number; nazvanie: string; testovaya: boolean };
export type KomnataInfo = { id: number; nazvanie: string };

export type ModelUsageInput = {
  svyazi: readonly SvyazVhod[];
  kvartiry: readonly KvartiraInfo[];
  komnaty: readonly KomnataInfo[];
};

export type KomnataUsage = {
  komnataId: number;
  /** Название комнаты; нет в справочнике — «Комната №N» и `neizvestna`. */
  nazvanie: string;
  neizvestna: boolean;
  /** Задания конвейера, выдавшие эту версию модели для комнаты (по возрастанию, без повторов). */
  zadaniya: number[];
};

/** Квартира в одной её версии: правка или пересборка даёт новую версию, старая остаётся, поэтому версии показываем по отдельности. */
export type KvartiraUsage = {
  kvartiraId: number;
  kvartiraVersiya: number;
  nazvanie: string;
  komnaty: KomnataUsage[];
  /** Исходный товар: открыть его страницу в кабинете магазинов. */
  tovarHref: string;
};

export type ModelUsageView = {
  tovar: TovarRef;
  klyuchTovara: string;
  modelVersiya: number;
  /** Разных квартир (версии одной квартиры — одна квартира). */
  kvartir: number;
  /** Мест «квартира (версия) + комната». */
  komnat: number;
  kvartiry: KvartiraUsage[];
  /** Сколько связей этой версии — в НЕ тестовых квартирах: не показываются, но владелец видит, что они есть. */
  skrytoNeTestovyh: number;
  /** Другие версии модели этого же товара, которые где-то стоят (по возрастанию): «а старая модель ещё в квартирах?». */
  drugieVersii: number[];
  /** Одна комната одной версии квартиры с двумя версиями модели одного товара: так не бывает, показываем как сбой данных. */
  konflikty: Konflikt[];
};

const sravnit = (a: number, b: number): number => a - b;
const unikalnye = (xs: readonly number[]): number[] => [...new Set(xs)].sort(sravnit);

/** Страница исходного товара в кабинете магазинов. */
export function tovarHref(t: TovarRef): string {
  return productHref(t.magazin_mid, String(t.tovar_id));
}

/** Где стоит эта версия модели этого товара. Только тестовые квартиры; квартира без записи в справочнике считается НЕ тестовой (показывать нельзя, проверить нечем). */
export function ispolzovanieModeli(vhod: ModelUsageInput, t: TovarRef, modelVersiya: number): ModelUsageView {
  const ind = sobratIndeks([...vhod.svyazi]);
  const kvartiry = new Map(vhod.kvartiry.map((k) => [k.id, k]));
  const komnaty = new Map(vhod.komnaty.map((k) => [k.id, k]));
  const vse = gdeIspolzuetsya(ind, t);
  const tut = vse.filter((s) => s.model_versiya === modelVersiya);
  const testovye = tut.filter((s) => kvartiry.get(s.kvartira_id)?.testovaya === true);

  const poKvartire = new Map<string, Svyaz[]>();
  for (const s of testovye) {
    const k = klyuchKvartiry(s.kvartira_id, s.kvartira_versiya);
    const a = poKvartire.get(k);
    if (a) a.push(s);
    else poKvartire.set(k, [s]);
  }
  const href = tovarHref(t);
  const vidy: KvartiraUsage[] = [...poKvartire.values()].map((ss) => {
    const f = ss[0]!;
    const info = kvartiry.get(f.kvartira_id)!;
    const poKomnate = new Map<number, number[]>();
    for (const s of ss) poKomnate.set(s.komnata_id, [...(poKomnate.get(s.komnata_id) ?? []), s.zadanie_id]);
    return {
      kvartiraId: f.kvartira_id,
      kvartiraVersiya: f.kvartira_versiya,
      nazvanie: info.nazvanie,
      komnaty: [...poKomnate.entries()]
        .sort(([a], [b]) => a - b)
        .map(([komnataId, zad]) => {
          const kn = komnaty.get(komnataId);
          return { komnataId, nazvanie: kn?.nazvanie ?? `Комната №${komnataId}`, neizvestna: !kn, zadaniya: unikalnye(zad) };
        }),
      tovarHref: href,
    };
  });
  vidy.sort((a, b) => a.kvartiraId - b.kvartiraId || b.kvartiraVersiya - a.kvartiraVersiya);

  const klyuch = klyuchTovara(t);
  return {
    tovar: t,
    klyuchTovara: klyuch,
    modelVersiya,
    kvartir: new Set(vidy.map((v) => v.kvartiraId)).size,
    komnat: vidy.reduce((n, v) => n + v.komnaty.length, 0),
    kvartiry: vidy,
    skrytoNeTestovyh: tut.length - testovye.length,
    drugieVersii: unikalnye(vse.filter((s) => s.model_versiya !== modelVersiya).map((s) => s.model_versiya)),
    konflikty: ind.konflikty.filter((k) => k.klyuch_tovara === klyuch),
  };
}

/** Из квартиры (в одной её версии) — к её исходным товарам, по одному на товар: открыть страницу товара. `nazvaniya` — названия товаров по ключу (нет — ключ). */
export type TovarKvartiry = { klyuchTovara: string; klyuchModeli: string; modelVersiya: number; href: string; nazvanie: string; komnatIds: number[] };

export function tovaryKvartiryView(svyazi: readonly SvyazVhod[], kvartiraId: number, kvartiraVersiya: number, nazvaniya: Readonly<Record<string, string>> = {}): TovarKvartiry[] {
  const ind = sobratIndeks([...svyazi]);
  const poModeli = new Map<string, Svyaz[]>();
  for (const s of ind.poKvartire.get(klyuchKvartiry(kvartiraId, kvartiraVersiya)) ?? []) poModeli.set(s.klyuch_modeli, [...(poModeli.get(s.klyuch_modeli) ?? []), s]);
  return [...poModeli.values()]
    .map((ss) => {
      const f = ss[0]!;
      return {
        klyuchTovara: f.klyuch_tovara,
        klyuchModeli: f.klyuch_modeli,
        modelVersiya: f.model_versiya,
        href: tovarHref({ magazin_mid: f.magazin_mid, tovar_id: f.tovar_id }),
        nazvanie: nazvaniya[f.klyuch_tovara] ?? f.klyuch_tovara,
        komnatIds: unikalnye(ss.map((s) => s.komnata_id)),
      };
    })
    .sort((a, b) => a.klyuchModeli.localeCompare(b.klyuchModeli));
}
