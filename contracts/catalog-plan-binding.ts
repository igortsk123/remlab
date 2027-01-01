// Контракт «связь товара с квартирой» (план Астры № 1041, раздел «Связь с конвейером», `T-20261228-z177/astra-konveyer-2-0101/otvet.md` § 3).
// Одна цепочка: магазин → товар → версия модели → задание → комната → версия квартиры. Владелец из квартиры открывает товар и обратно — по этому ключу.
// Одноимённые товары разных магазинов различаются: ключ товара ВСЕГДА с номером магазина, по названию товары не сводим.
// Замена товара (поправка владельца TG 2000, 01.01): связь исходного товара с заменой не теряется; замена ничего не списывает (`spisano: 0`);
// повтор старого события не отменяет новое (события применяются по времени, а не по порядку прихода, повтор по номеру события — пропуск).
// Кабинет только показывает связь и принимает события. Подбор и генерацию делают другие направления (№2 3D, №5 /try, №7 товары) — второго подбора здесь нет.
// Только описание и чистые функции: чтение базы и экраны подключают другие задачи плана (№1043, №1044, №1046).

import { z } from "zod";

const id = z.number().int().positive();

/** Товар: номер магазина (`products.shop_mid`) и номер товара (`products.id`). Название в ключ не входит. */
export const tovarRef = z.object({ magazin_mid: id, tovar_id: id });
export type TovarRef = z.infer<typeof tovarRef>;

/** Ключ товара. Всегда с магазином: «Диван Тест» из двух магазинов — два разных ключа. */
export function klyuchTovara(t: TovarRef): string {
  const r = tovarRef.parse(t);
  return `m${r.magazin_mid}:t${r.tovar_id}`;
}

/** Обратно: ключ → товар; не по форме — `null`. */
export function razobratKlyuch(k: string): TovarRef | null {
  const m = /^m([1-9]\d*):t([1-9]\d*)$/.exec(k);
  return m ? { magazin_mid: Number(m[1]), tovar_id: Number(m[2]) } : null;
}

/** Ключ версии модели товара: версия входит в ключ, старая и новая модели одного товара не смешиваются. */
export function klyuchModeli(t: TovarRef, versiya: number): string {
  return `${klyuchTovara(t)}/v${z.number().int().min(1).parse(versiya)}`;
}

// ── Связь «товар → модель → задание → комната → версия квартиры» ───────────────

export const svyazVhod = z.object({
  magazin_mid: id,
  tovar_id: id,
  /** Версия модели этого товара (с 1). */
  model_versiya: z.number().int().min(1),
  /** Задание конвейера, которое выдало эту версию модели. */
  zadanie_id: id,
  /** Комната, где товар стоит. */
  komnata_id: id,
  kvartira_id: id,
  /** Версия квартиры (с 1): правка или пересборка квартиры даёт новую версию, старая остаётся. */
  kvartira_versiya: z.number().int().min(1),
});
export type SvyazVhod = z.infer<typeof svyazVhod>;

export const svyaz = svyazVhod.extend({ klyuch_tovara: z.string(), klyuch_modeli: z.string() });
export type Svyaz = z.infer<typeof svyaz>;

/** Разобрать вход и дополнить ключами. Нарушение формы — исключение zod. */
export function sobratSvyaz(vhod: SvyazVhod): Svyaz {
  const v = svyazVhod.parse(vhod);
  const t = { magazin_mid: v.magazin_mid, tovar_id: v.tovar_id };
  return { ...v, klyuch_tovara: klyuchTovara(t), klyuch_modeli: klyuchModeli(t, v.model_versiya) };
}

export type Konflikt = { klyuch_tovara: string; kvartira_id: number; kvartira_versiya: number; komnata_id: number; versii_modeli: number[] };

export type IndeksSvyazej = {
  /** Связи по ключу товара — без товаров других магазинов. */
  poTovaru: Map<string, Svyaz[]>;
  /** Связи по версии квартиры `kvartira_id/vN`. */
  poKvartire: Map<string, Svyaz[]>;
  /** Один товар в одной комнате одной версии квартиры с двумя версиями модели — так не бывает; здесь такие места. */
  konflikty: Konflikt[];
};

export function klyuchKvartiry(kvartira_id: number, kvartira_versiya: number): string {
  return `${kvartira_id}/v${kvartira_versiya}`;
}

/** Собрать указатель по списку связей. Точные повторы одной связи схлопываются, разные версии модели в одном месте — в `konflikty`. */
export function sobratIndeks(vhod: SvyazVhod[]): IndeksSvyazej {
  const poTovaru = new Map<string, Svyaz[]>();
  const poKvartire = new Map<string, Svyaz[]>();
  const videli = new Set<string>();
  const mesta = new Map<string, Set<number>>();
  const mestoInfo = new Map<string, Omit<Konflikt, "versii_modeli">>();
  for (const x of vhod) {
    const s = sobratSvyaz(x);
    const polnyj = `${s.klyuch_modeli}|${s.zadanie_id}|${s.komnata_id}|${klyuchKvartiry(s.kvartira_id, s.kvartira_versiya)}`;
    if (videli.has(polnyj)) continue;
    videli.add(polnyj);
    for (const [m, k] of [[poTovaru, s.klyuch_tovara], [poKvartire, klyuchKvartiry(s.kvartira_id, s.kvartira_versiya)]] as const) {
      const a = m.get(k);
      if (a) a.push(s);
      else m.set(k, [s]);
    }
    const mesto = `${s.klyuch_tovara}|${s.komnata_id}|${klyuchKvartiry(s.kvartira_id, s.kvartira_versiya)}`;
    const vs = mesta.get(mesto) ?? new Set<number>();
    vs.add(s.model_versiya);
    mesta.set(mesto, vs);
    mestoInfo.set(mesto, { klyuch_tovara: s.klyuch_tovara, kvartira_id: s.kvartira_id, kvartira_versiya: s.kvartira_versiya, komnata_id: s.komnata_id });
  }
  const konflikty: Konflikt[] = [];
  for (const [mesto, vs] of mesta) if (vs.size > 1) konflikty.push({ ...mestoInfo.get(mesto)!, versii_modeli: [...vs].sort((a, b) => a - b) });
  return { poTovaru, poKvartire, konflikty };
}

/** Где товар стоит: только связи ЭТОГО товара этого магазина; `modelVersiya` — только эта версия модели. */
export function gdeIspolzuetsya(ind: IndeksSvyazej, t: TovarRef, modelVersiya?: number): Svyaz[] {
  const vse = ind.poTovaru.get(klyuchTovara(t)) ?? [];
  return modelVersiya === undefined ? vse : vse.filter((s) => s.model_versiya === modelVersiya);
}

/** Из квартиры — к её товарам (для открытия исходного товара). */
export function tovaryKvartiry(ind: IndeksSvyazej, kvartira_id: number, kvartira_versiya: number): Svyaz[] {
  return ind.poKvartire.get(klyuchKvartiry(kvartira_id, kvartira_versiya)) ?? [];
}

// ── Замена товара ───────────────────────────────────────────────────────────

export const PRICHINY_ZAMENY = ["snyat_s_prodazhi", "net_v_nalichii", "model_ne_dopushchena", "pravka_agenta"] as const;
export const prichinaZameny = z.enum(PRICHINY_ZAMENY);
export const INICIATORY_ZAMENY = ["sistema", "agent", "vladelec"] as const;
export const iniciatorZameny = z.enum(INICIATORY_ZAMENY);

/** Событие замены. `spisano` — всегда 0: замена товара входит в уже оплаченную законченную планировку (TG 2000). */
export const zamenaSobytie = z
  .object({
    sobytie_id: z.string().min(1),
    iskhodnyj: tovarRef,
    novyj: tovarRef,
    prichina: prichinaZameny,
    iniciator: iniciatorZameny,
    proizoshlo: z.string().datetime({ offset: true }),
    spisano: z.literal(0),
  })
  .refine((e) => klyuchTovara(e.iskhodnyj) !== klyuchTovara(e.novyj), { message: "замена на тот же товар — не замена" });
export type ZamenaSobytie = z.infer<typeof zamenaSobytie>;

export type PrichinaPropuska = "ustarelo_ne_ot_tekushego";
export type ZamenaZapis = { sobytie: ZamenaSobytie; primeneno: boolean; propusk: PrichinaPropuska | null };
export type SostoyanieZameny = {
  /** Товар, с которого началось; не теряется никогда. */
  nachalnyj: TovarRef;
  /** Товар сейчас. */
  tekushij: TovarRef;
  /** Цепочка применённых замен: ключи от начального до текущего. */
  cepochka: string[];
  /** Все принятые события (без повторов по номеру), по времени. */
  istoriya: ZamenaZapis[];
};

/** Свернуть события замены в состояние. Порядок прихода не важен: повтор по номеру пропускается, события идут по времени (при равенстве — по номеру события).
 *  Событие, чей исходный товар — не текущий (старое, повторённое позже), в историю попадает, но товар не меняет. */
export function sostoyanieZameny(nachalnyj: TovarRef, sobytiya: ZamenaSobytie[]): SostoyanieZameny {
  const videli = new Set<string>();
  const uniq: ZamenaSobytie[] = [];
  for (const raw of sobytiya) {
    const e = zamenaSobytie.parse(raw);
    if (videli.has(e.sobytie_id)) continue;
    videli.add(e.sobytie_id);
    uniq.push(e);
  }
  uniq.sort((a, b) => Date.parse(a.proizoshlo) - Date.parse(b.proizoshlo) || (a.sobytie_id < b.sobytie_id ? -1 : a.sobytie_id > b.sobytie_id ? 1 : 0));
  let tekushij = tovarRef.parse(nachalnyj);
  const cepochka = [klyuchTovara(tekushij)];
  const istoriya: ZamenaZapis[] = [];
  for (const e of uniq) {
    if (klyuchTovara(e.iskhodnyj) === klyuchTovara(tekushij)) {
      tekushij = e.novyj;
      cepochka.push(klyuchTovara(tekushij));
      istoriya.push({ sobytie: e, primeneno: true, propusk: null });
    } else {
      istoriya.push({ sobytie: e, primeneno: false, propusk: "ustarelo_ne_ot_tekushego" });
    }
  }
  return { nachalnyj: tovarRef.parse(nachalnyj), tekushij, cepochka, istoriya };
}

/** Принять новое событие к уже известным: то же, что свёртка по всем событиям, поэтому порядок прихода не влияет. */
export function primenitZamenu(nachalnyj: TovarRef, prezhnie: ZamenaSobytie[], novoe: ZamenaSobytie): SostoyanieZameny {
  return sostoyanieZameny(nachalnyj, [...prezhnie, novoe]);
}
