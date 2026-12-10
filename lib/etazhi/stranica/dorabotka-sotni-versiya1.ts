// «Доработать» на листе сотни (T-20261210-p-dorabotka; решение директора 10.12: план версии 1 рисовать из plan.json через `narisovat()`).
// У сотни нет готовых SVG-файлов листа (у этажей их кладёт сборщик страницы, `versii.pervaya`). Вместо них — план и сборка листа версии 1
// (`plan`, `result.panels`), и рисует их тот же код, что версии 2 и дальше: «Прежний план», рамка в режиме выбора и «Стало» совпадают по виду.
// Откуда брать план — снаружи (`zagruzit`): ручку сервера для версии 1 ещё надо добавить (см. отчёт p6); здесь только проверка формы и рисование.

import type { Itog } from "@/lib/etazhi/stranica/api";
import { narisovat } from "@/lib/etazhi/stranica/risunok";
import type { Versiya } from "@/lib/etazhi/stranica/versii";

export type PlanVersii = Pick<Itog, "plan" | "result">;

const slovar = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/** Ответ сервера → план версии 1; негодная форма (нет этажей или панелей) — null, чтобы не рисовать пустоту. */
export function planVersiiIz(j: unknown): PlanVersii | null {
  if (!slovar(j) || !slovar(j.plan) || !slovar(j.result)) return null;
  if (!Array.isArray(j.plan.levels) || !j.plan.levels.length || !Array.isArray(j.result.panels) || !j.result.panels.length) return null;
  return { plan: j.plan, result: j.result as PlanVersii["result"] };
}

/** `css` — правила рисунка (`plan-edit.module.css`, как у остальных версий). Нельзя нарисовать — ошибка, как у `izItoga`. */
export function narisovatPervuyu(p: PlanVersii | null, css: string): Versiya {
  const urovni = p ? narisovat(p, css) : [];
  if (!p || !urovni.length) throw new Error("нет плана версии 1");
  return { urovni, itog: null, walk3d: null };
}

/** С запоминанием по листу; неудача не запоминается — в следующий раз загрузим заново (как `versii.odin`). */
export function sdelatPervuyuSotni(zagruzit: (list: string) => Promise<unknown>, css: string) {
  const kesh = new Map<string, Promise<Versiya>>();
  return (list: string): Promise<Versiya> => {
    const bylo = kesh.get(list);
    if (bylo) return bylo;
    const p = zagruzit(list).then((j) => narisovatPervuyu(planVersiiIz(j), css));
    kesh.set(list, p);
    p.catch(() => kesh.delete(list));
    return p;
  };
}
