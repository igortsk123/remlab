// Контракт экрана «Каталог → Разметка стилей» (/lab/razmetka-stilej; план Астры, задача 133, М12b).
// Человек отвечает первым, машина — после ответа: до отметки «мнение машины» в данных шага НЕТ вообще (не просто скрыто на экране),
// иначе оценка подсказывала бы ответ и разметка перестала бы быть независимой. Ключи — латиницей, надписи — по-русски там, где их видит владелец.
// Отметки совпадают с белым списком `app/api/lab/review/route.ts` (kind `style`: yes / no / clear); баллы — из `product_style_scores` (scores jsonb).

import { z } from "zod";
import { STIL_POROG, stil } from "./magaziny";

/** Отметка владельца: подходит / не подходит / снять отметку (kind `style` в `owner_reviews`). */
export const OTMETKI = ["yes", "no", "clear"] as const;
export const otmetka = z.enum(OTMETKI);
export type Otmetka = z.infer<typeof otmetka>;

/** Шаги экрана. Мнение машины выдаётся только на шаге `otvet`. */
export const SHAGI = ["vopros", "otvet", "itogi"] as const;
export const shag = z.enum(SHAGI);
export type Shag = z.infer<typeof shag>;

/** Мнение машины по товару: балл по каждому из шести стилей (null — не оценён), лучший стиль и «универсальный» (стиля не создаёт). */
export const mnenieMashiny = z.object({
  porog: z.number().default(STIL_POROG),
  ocenki: z.array(z.object({ stil, ocenka: z.number().nullable() })),
  luchshij: stil.nullable(),
  universalnyj: z.boolean().nullable(),
  /** Чем считали: `llm+rules`, `llm+rules+clip`, `rules+clip` (колонка `src`). */
  istochnik: z.string().nullable(),
  model: z.string().nullable(),
});
export type MnenieMashiny = z.infer<typeof mnenieMashiny>;

/** Товар в очереди разметки: только то, что нужно показать до ответа. `strict` — мнению машины сюда попасть нельзя. */
export const tovarRazmetki = z
  .object({
    shop_mid: z.number().int(),
    external_id: z.string().min(1),
    nazvanie: z.string(),
    foto: z.string().nullable(),
  })
  .strict();
export type TovarRazmetki = z.infer<typeof tovarRazmetki>;

/** Прогресс разметки: сколько товаров уже отмечено из очереди. */
export const progress = z.object({ otmecheno: z.number().int().nonnegative(), vsego: z.number().int().nonnegative() });
export type Progress = z.infer<typeof progress>;

/** Шаг 1 — вопрос: товар и прогресс, мнения машины нет. */
export const shagVopros = z.object({ shag: z.literal("vopros"), tovar: tovarRazmetki, stil, progress }).strict();
/** Шаг 2 — ответ: отметка человека (кроме «снять») и только теперь — мнение машины и расхождение с ним. */
export const shagOtvet = z.object({
  shag: z.literal("otvet"),
  tovar: tovarRazmetki,
  stil,
  otmetka: z.enum(["yes", "no"]),
  mnenie_mashiny: mnenieMashiny,
  rashozhdenie: z.enum(["sovpalo", "mashina_za", "mashina_protiv", "net_ocenki"]),
  progress,
});
/** Шаг 3 — итоги: сколько отмечено и сколько раз человек и машина разошлись. */
export const shagItogi = z.object({
  shag: z.literal("itogi"),
  progress,
  rashozhdenij: z.number().int().nonnegative(),
});

export const razmetkaShag = z.discriminatedUnion("shag", [shagVopros, shagOtvet, shagItogi]);
export type RazmetkaShag = z.infer<typeof razmetkaShag>;
export type Rashozhdenie = z.infer<typeof shagOtvet>["rashozhdenie"];

/** Оценка машины для стиля или null (стиля нет в оценках / балл не посчитан). */
export function ocenkaStilya(m: MnenieMashiny, s: z.infer<typeof stil>): number | null {
  return m.ocenki.find((o) => o.stil === s)?.ocenka ?? null;
}

/** Расхождение человека с машиной по одному стилю. Машина «за», если балл не ниже порога. Нет балла — «net_ocenki», а не молчаливое «не подходит». */
export function rashozhdenie(otm: "yes" | "no", m: MnenieMashiny, s: z.infer<typeof stil>): Rashozhdenie {
  const o = ocenkaStilya(m, s);
  if (o === null) return "net_ocenki";
  const mashinaZa = o >= m.porog;
  if (mashinaZa === (otm === "yes")) return "sovpalo";
  return mashinaZa ? "mashina_za" : "mashina_protiv";
}

/**
 * Единственное место, где решается, выдавать ли мнение машины. Выдаём только на шаге `otvet` и только когда человек уже ответил
 * (yes/no): на вопросе, на итогах и после «снять отметку» — null. Вызывающий код кладёт результат в ответ API как есть.
 */
export function mnenieNaShage(sh: Shag, otm: Otmetka | null, m: MnenieMashiny | null): MnenieMashiny | null {
  if (sh !== "otvet") return null;
  if (otm !== "yes" && otm !== "no") return null;
  return m;
}
