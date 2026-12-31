// Контракт «Экзамен планов» (M12a, план Астры О9 №132, Z3045): прогон экзамена РАСПОЗНАВАНИЯ планов — какие некорректные планы система поймала,
// какие пропустила и на каких правильных подняла тревогу зря. Читают `/lab/ekzamen-planov`, `/api/lab/exams`, `/api/lab/exams/[id]` (Б12 «История экзаменов»).
// Ночной экзамен РАССТАНОВКИ — другой экзамен с другими показателями: сюда не смешивается (`vid` закрыт одним значением).
// Хранилище (таблицы `plan_exam_runs`/`plan_exam_items` или файлы-снимки) контракт не задаёт: он описывает только форму, которую видит читатель.

import { z } from "zod";

const id = z.string().regex(/^[A-Za-z0-9_-]{8,64}$/);
const schetchik = z.number().int().nonnegative();

/** Идентификатор прогона экзамена (в адресе `/api/lab/exams/[id]` и в ссылках `предыдущий_прогон`). */
export const planExamRunId = id;
/** Идентификатор плана в экзамене (в карточке плана и в связи с `trial_nekorrektnye`). */
export const planExamPlanId = id;

/** Какой экзамен: только распознавание планов. Экзамен расстановки — отдельный контракт. */
export const planExamVid = z.literal("raspoznavanie");

/** Результат по одному плану. Эталон — «план некорректен» (да/нет), ответ системы — «пометила как некорректный» (да/нет):
 *  `poymali` — некорректный и помечен; `propustili` — некорректный, но не помечен; `zrya` — корректный, но помечен;
 *  `verno` — корректный и не помечен; `bez_rezultata` — прогон по плану не дал ответа (сбой, нет листа) — в показатели ошибок не входит. */
export const planExamVerdikt = z.enum(["poymali", "propustili", "zrya", "verno", "bez_rezultata"]);
export type PlanExamVerdikt = z.infer<typeof planExamVerdikt>;

/** Итоги прогона. `plans` = сумма пяти остальных; «поймали / пропустили / зря» — три показателя владельца, `verno` и `bez_rezultata` — остальное. */
export const planExamItogi = z
  .object({
    plans: schetchik,
    poymali: schetchik,
    propustili: schetchik,
    zrya: schetchik,
    verno: schetchik,
    bez_rezultata: schetchik,
  })
  .strict()
  .refine((t) => t.plans === t.poymali + t.propustili + t.zrya + t.verno + t.bez_rezultata, { message: "plans ≠ сумме показателей", path: ["plans"] });
export type PlanExamItogi = z.infer<typeof planExamItogi>;

/** Карточка плана в прогоне. `prichina` обязательна, когда ошибка (`propustili`, `zrya`) — по ней идёт разбор; в остальных случаях может быть null.
 *  `foto_est: false` — листа-картинки уже нет (экран рисует «без картинки»). `nekorrektna_job_id` — связанное задание /try из `trial_nekorrektnye`, null — связи нет. */
export const planExamItem = z
  .object({
    plan_id: planExamPlanId,
    verdikt: planExamVerdikt,
    prichina: z.string().min(1).max(500).nullable(),
    foto_est: z.boolean(),
    nekorrektna_job_id: z.string().min(1).nullable(),
  })
  .strict()
  .refine((p) => !(p.verdikt === "propustili" || p.verdikt === "zrya") || p.prichina !== null, { message: "у ошибки нужна причина", path: ["prichina"] });
export type PlanExamItem = z.infer<typeof planExamItem>;

/** Строка списка прогонов (`GET /api/lab/exams`): без карточек планов. `predydushchij_id` — прогон, с которым сравниваем, null — первый прогон. */
export const planExamRunKratko = z
  .object({
    id: planExamRunId,
    vid: planExamVid,
    nachat: z.string().datetime({ offset: true }),
    istochnik: z.string().min(1).max(200),
    predydushchij_id: planExamRunId.nullable(),
    itogi: planExamItogi,
  })
  .strict();
export type PlanExamRunKratko = z.infer<typeof planExamRunKratko>;

/** Прогон целиком (`GET /api/lab/exams/[id]`): итоги и карточки планов. Число карточек = `itogi.plans`, `plan_id` не повторяются. */
export const planExamRun = planExamRunKratko
  .extend({ items: z.array(planExamItem) })
  .strict()
  .superRefine((r, ctx) => {
    if (r.items.length !== r.itogi.plans) ctx.addIssue({ code: "custom", message: "карточек не столько, сколько plans", path: ["items"] });
    if (new Set(r.items.map((p) => p.plan_id)).size !== r.items.length) ctx.addIssue({ code: "custom", message: "plan_id повторяется", path: ["items"] });
    for (const v of planExamVerdikt.options) {
      if (r.items.filter((p) => p.verdikt === v).length !== r.itogi[v]) ctx.addIssue({ code: "custom", message: `итог ${v} не совпал с карточками`, path: ["itogi", v] });
    }
    if (r.predydushchij_id === r.id) ctx.addIssue({ code: "custom", message: "прогон сравнивается сам с собой", path: ["predydushchij_id"] });
  });
export type PlanExamRun = z.infer<typeof planExamRun>;

/** Ответ списка `GET /api/lab/exams`: новые первыми. */
export const planExamSpisokOut = z.object({ runs: z.array(planExamRunKratko) }).strict();
export type PlanExamSpisokOut = z.infer<typeof planExamSpisokOut>;

/** История по неделям: неделя ISO `ГГГГ-Wнн`, итоги её последнего прогона; недели без прогона в списке нет. */
export const planExamNedelya = z
  .object({ nedelya: z.string().regex(/^\d{4}-W(0[1-9]|[1-4]\d|5[0-3])$/), run_id: planExamRunId, itogi: planExamItogi })
  .strict();
export type PlanExamNedelya = z.infer<typeof planExamNedelya>;
export const planExamIstoriya = z.object({ nedeli: z.array(planExamNedelya) }).strict();
export type PlanExamIstoriya = z.infer<typeof planExamIstoriya>;

/** Результат по плану в прогоне и в предыдущем (для «сравнения с предыдущим»): `proshlyj` null — плана в предыдущем прогоне не было. */
export const planExamRezultatPlana = z
  .object({ run_id: planExamRunId, item: planExamItem, proshlyj: planExamVerdikt.nullable() })
  .strict();
export type PlanExamRezultatPlana = z.infer<typeof planExamRezultatPlana>;

/** Разность итогов (может быть отрицательной) — отдельный тип, не `PlanExamItogi`: у итогов счётчики не меньше нуля. */
export type PlanExamRaznost = Record<keyof PlanExamItogi, number>;

/** Сравнение итогов с предыдущим прогоном: разность по каждому показателю (текущий − прежний); нет предыдущего — null. */
export function planExamRaznost(tek: PlanExamItogi, proshlyj: PlanExamItogi | null): PlanExamRaznost | null {
  if (!proshlyj) return null;
  return {
    plans: tek.plans - proshlyj.plans,
    poymali: tek.poymali - proshlyj.poymali,
    propustili: tek.propustili - proshlyj.propustili,
    zrya: tek.zrya - proshlyj.zrya,
    verno: tek.verno - proshlyj.verno,
    bez_rezultata: tek.bez_rezultata - proshlyj.bez_rezultata,
  };
}
