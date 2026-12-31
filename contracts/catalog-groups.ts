// Контракт «группа товаров» (Z3043, план Астры 31.12 № 130, экран M8 «Группы товаров и правила», ADR-0587).
// Группа = класс материала модели (корпусная / дерево / мягкая) + откуда класс взят (категории фида, слова названия) + какие товары в неё попали
// + в каком состоянии их модели + какие правила на неё действуют. Только описание данных: ручек, чтения файлов и экранов здесь нет.
// Состояние модели и итог проверки владельцем — те же слова, что у экрана «Магазины» (`contracts/magaziny.ts`), не новые.
// Статус правил («согласовано» / «ещё не реализовано») — задача 131 (`catalog-group-rules.ts`); здесь у группы только ссылки на правила.
// Источник данных — версионированный снимок паспортов групп (читаем, из кабинета правила не меняем: план Астры § 1.4, экран 17).

import { z } from "zod";
import { itog, sostoyanie, svezhest } from "@/contracts/magaziny";

/** Четыре состояния модели по товарам группы — счётчики, поэтому не меньше нуля (у `sostoyaniya` экрана «Магазины» запрета на минус нет, его не берём: Z3224). Ключи те же. */
export const sostoyaniyaGruppy = z.object({
  model_est: z.number().int().min(0),
  goden: z.number().int().min(0),
  ne_goden: z.number().int().min(0),
  ne_nuzhna: z.number().int().min(0),
});
export type SostoyaniyaGruppy = z.infer<typeof sostoyaniyaGruppy>;

/** Класс товара по материалу модели (ADR-0587): корпусная — цвет панелей, дерево — текстура библиотеки, мягкая — ткань с фото. */
export const KLASSY_GRUPP = ["korpusnaya", "derevo", "myagkaya"] as const;
/** Класс группы. `spornyj` — по названию, категории и подкатегории класс определить нельзя: товар остаётся с тегом и причиной (ADR-0587), в 3D по классу его не ведут. */
export const klassGruppy = z.enum([...KLASSY_GRUPP, "spornyj"]);
export type KlassGruppy = z.infer<typeof klassGruppy>;

/** Сколько ссылок на товары кладём в карточку группы (остальные — через список товаров магазина с фильтром по группе). */
export const PRIMEROV_TOVAROV = 20;

/** Устойчивый номер группы: латиница, цифры и дефис (ключ в адресе `/admin/gruppy-tovarov/<id>`). */
export const idGruppy = z.string().regex(/^[a-z0-9]+(-[a-z0-9]+)*$/, "id группы — латиница, цифры, дефис").max(64);
export type IdGruppy = z.infer<typeof idGruppy>;

/** Откуда класс группы: по чему именно товар попал в группу. Класс берём только по названию, категории и подкатегории из фида, не по форме модели (ADR-0587). */
export const tipIstochnika = z.enum(["kategoriya", "podkategoriya", "slovo_v_nazvanii"]);
export type TipIstochnika = z.infer<typeof tipIstochnika>;

export const istochnikGruppy = z.object({
  tip: tipIstochnika,
  /** Как записано в фиде / в паспорте: «Диваны», «пуф»… Пустое значение не допускается. */
  znachenie: z.string().trim().min(1),
  /** `null` — правило общее для всех магазинов; число — mid магазина, чей фид так называет товар. */
  magazin: z.number().int().nullable(),
  /** Сколько товаров в группе попало именно по этому источнику (один товар может попасть по нескольким); `null` — снимок не считал. */
  tovarov: z.number().int().min(0).nullable(),
});
export type IstochnikGruppy = z.infer<typeof istochnikGruppy>;

/** Итог проверки владельцем по группе: сколько моделей в каждом из пяти итогов (`itog` экрана «Магазины»). */
export const proverkaGruppy = z.object({
  ozhidaet: z.number().int().min(0),
  proveren: z.number().int().min(0),
  brak: z.number().int().min(0),
  ne_brak: z.number().int().min(0),
  zamena: z.number().int().min(0),
});
export type ProverkaGruppy = z.infer<typeof proverkaGruppy>;

/** Откуда правило: решение владельца или Астры (ADR), паспорт типа, план. */
export const tipIstochnikaPravila = z.enum(["adr", "pasport", "plan", "urok"]);
export type TipIstochnikaPravila = z.infer<typeof tipIstochnikaPravila>;

/** Ссылка группы на правило. Текст и статус («согласовано» / «ещё не реализовано») живут в контракте правил (131), здесь только указатель. */
export const pravilo = z.object({
  /** Номер правила в реестре (`P-034`, `ADR-0587`…); не пустой. */
  id: z.string().trim().min(1),
  nazvanie: z.string().trim().min(1),
  istochnik: z.object({ tip: tipIstochnikaPravila, ssylka: z.string().trim().min(1) }),
});
export type Pravilo = z.infer<typeof pravilo>;

/** Состояние моделей группы: те же четыре состояния, что у товаров магазина, плюс сколько принято владельцем. */
export const modelGruppy = z.object({
  sostoyaniya: sostoyaniyaGruppy,
  /** «Из них принято» (владелец проверил модель); `null` — хранилище приёмки не отвечает: экран пишет «нет данных», не 0. */
  prinyato: z.number().int().min(0).nullable(),
  /** Итог проверки по пяти значениям; `null` — хранилище приёмки не отвечает. */
  proverka: proverkaGruppy.nullable(),
  /** Моделей, сделанных по классу группы без переделок на всех этапах; `null` — снимок не считает. Не путать с `prinyato`: это доля прошедших этапы (P-062), не слово владельца. */
  proshli_vse_etapy: z.number().int().min(0).nullable(),
});
export type ModelGruppy = z.infer<typeof modelGruppy>;

/** Один товар в списке примеров группы. Полные данные товара — в контракте магазинов (`tovar`); здесь только то, что нужно для перехода и подписи. */
export const tovarGruppy = z.object({
  /** `<mid>_<external_id>` — как `tovar.id` экрана «Магазины». */
  id: z.string().regex(/^\d+_.+$/, "id товара — <mid>_<id>"),
  magazin: z.number().int(),
  nazvanie: z.string(),
  sostoyanie,
  /** Итог владельца; `null` — не «Модель есть» или хранилище приёмки не отвечает. */
  itog: itog.nullable(),
});
export type TovarGruppy = z.infer<typeof tovarGruppy>;

/** Счётчик товаров группы по магазину — для перехода «к магазину». */
export const magazinGruppy = z.object({ id: z.number().int(), domain: z.string(), tovarov: z.number().int().min(0) });
export type MagazinGruppy = z.infer<typeof magazinGruppy>;

/** Общая часть карточки и строки списка. */
const gruppaOsnova = z.object({
  id: idGruppy,
  /** Название для людей: «Диваны», «Корпусная мебель: комоды»… */
  nazvanie: z.string().trim().min(1),
  klass: klassGruppy,
  /** Только у `spornyj`: что мешает определить класс («в названии нет слов класса, подкатегория пустая»). У остальных классов — `null`. */
  prichina_spornogo: z.string().trim().min(1).nullable(),
  /** Откуда взят класс. Не пусто: группа без источника не должна существовать. */
  istochniki: z.array(istochnikGruppy).min(1),
  /** Сколько товаров в группе (активных и нет — все, кто попал по источникам); равно сумме четырёх состояний модели. */
  tovarov: z.number().int().min(0),
  model: modelGruppy,
  /** Правила, действующие на группу (ссылки); пусто допустимо — «правил нет» экран пишет прямо. */
  pravila: z.array(pravilo),
});

/** Правила целостности группы: проверяются и в строке списка, и в карточке. */
function proveritGruppu(g: z.infer<typeof gruppaOsnova>, ctx: z.RefinementCtx): void {
  const s = g.model.sostoyaniya;
  const summa = s.model_est + s.goden + s.ne_goden + s.ne_nuzhna;
  if (summa !== g.tovarov) {
    ctx.addIssue({ code: "custom", path: ["model", "sostoyaniya"], message: `сумма состояний ${summa} ≠ товаров ${g.tovarov}` });
  }
  if (g.model.prinyato !== null && g.model.prinyato > s.model_est) {
    ctx.addIssue({ code: "custom", path: ["model", "prinyato"], message: "принятых моделей больше, чем «модель есть»" });
  }
  if (g.model.proverka) {
    const p = g.model.proverka;
    const vsego = p.ozhidaet + p.proveren + p.brak + p.ne_brak + p.zamena;
    if (vsego > s.model_est) {
      ctx.addIssue({ code: "custom", path: ["model", "proverka"], message: "итогов проверки больше, чем моделей" });
    }
    if (g.model.prinyato !== null && g.model.prinyato !== p.proveren) {
      ctx.addIssue({ code: "custom", path: ["model", "prinyato"], message: "принято не совпадает с итогом «проверен»" });
    }
  }
  if (g.model.proshli_vse_etapy !== null && g.model.proshli_vse_etapy > s.model_est) {
    ctx.addIssue({ code: "custom", path: ["model", "proshli_vse_etapy"], message: "прошедших этапы больше, чем «модель есть»" });
  }
  if (g.klass === "spornyj" && g.prichina_spornogo === null) {
    ctx.addIssue({ code: "custom", path: ["prichina_spornogo"], message: "у спорной группы нужна причина" });
  }
  if (g.klass !== "spornyj" && g.prichina_spornogo !== null) {
    ctx.addIssue({ code: "custom", path: ["prichina_spornogo"], message: "причина спорного — только у класса spornyj" });
  }
  const id = new Set<string>();
  for (const [i, p] of g.pravila.entries()) {
    if (id.has(p.id)) ctx.addIssue({ code: "custom", path: ["pravila", i, "id"], message: `правило ${p.id} указано дважды` });
    id.add(p.id);
  }
}

/** Строка списка групп. */
export const gruppaStroka = gruppaOsnova.superRefine(proveritGruppu);
export type GruppaStroka = z.infer<typeof gruppaStroka>;

/** Карточка группы: строка + магазины и примеры товаров для переходов. */
export const gruppaKarta = gruppaOsnova
  .extend({
    magaziny: z.array(magazinGruppy),
    /** Примеры товаров, не больше `PRIMEROV_TOVAROV`; вся выборка — список товаров магазина с фильтром. */
    primery: z.array(tovarGruppy).max(PRIMEROV_TOVAROV),
  })
  .superRefine((g, ctx) => {
    proveritGruppu(g, ctx);
    const vMagazinah = g.magaziny.reduce((a, m) => a + m.tovarov, 0);
    if (vMagazinah !== g.tovarov) {
      ctx.addIssue({ code: "custom", path: ["magaziny"], message: `сумма по магазинам ${vMagazinah} ≠ товаров ${g.tovarov}` });
    }
  });
export type GruppaKarta = z.infer<typeof gruppaKarta>;

/** Версия снимка паспортов групп и правил (читаем; менять из кабинета нельзя). */
export const snimokGrupp = z.object({
  /** Версия набора паспортов (например, дата + короткий хеш); не пустая. */
  versiya: z.string().trim().min(1),
  /** Когда снимок собран (ISO UTC); `null` — неизвестно. */
  sobran: z.string().nullable(),
});
export type SnimokGrupp = z.infer<typeof snimokGrupp>;

/** Ответ `/api/admin/product-groups`. */
export const gruppyOtvet = z
  .object({
    svezhest,
    snimok: snimokGrupp,
    /** Сколько товаров каталога не попало ни в одну группу — их надо видеть, а не терять. */
    bez_gruppy: z.number().int().min(0),
    gruppy: z.array(gruppaStroka),
  })
  .superRefine((o, ctx) => {
    const id = new Set<string>();
    for (const [i, g] of o.gruppy.entries()) {
      if (id.has(g.id)) ctx.addIssue({ code: "custom", path: ["gruppy", i, "id"], message: `группа ${g.id} указана дважды` });
      id.add(g.id);
    }
  });
export type GruppyOtvet = z.infer<typeof gruppyOtvet>;

/** Ответ `/api/admin/product-groups/[id]`. */
export const gruppaOtvet = z.object({ svezhest, snimok: snimokGrupp, gruppa: gruppaKarta });
export type GruppaOtvet = z.infer<typeof gruppaOtvet>;
