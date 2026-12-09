// Ориентация плоских предметов (зеркало, картина): ширина и высота из карточки меняются местами, если карточка и фото товара спорят
// о ориентации (T-20261209-a1-noch, владелец TG 4348/4447, директор 09.12).
//
// ОДИН ИСТОЧНИК. Порог, роли и выключатель — `tools/scout/rules/flat-orient.json`, тот же файл читает `tools/scout/flat_orient.py`
// (код плоских моделей, сборщик витрины). Здесь только та же формула; расхождение ловит общий список случаев
// (`tools/scout/tests/flat_orient_cases.json`, его читают и питон-самопроверка, и vitest).
// Пропорцию фото (Ш/В, `sku.img_aspect`) пишет сборщик витрины (`flat215_demo.annotate_flat_aspect`): сцена картинку не разбирает.
import RULES from "@/tools/scout/rules/flat-orient.json";

export type FlatOrientRules = { enabled: boolean; porog: number; roles: readonly string[] };

const baseRole = (role?: string): string => String(role ?? "").replace(/\s+\d+$/, "").trim().toLowerCase();

/** Правило включено и действует на роль товара. */
export const flatOrientApplies = (role: string | undefined, rules: FlatOrientRules = RULES): boolean =>
  rules.enabled && rules.roles.some((r) => r.toLowerCase() === baseRole(role));

/** (Ш, В, менял): карточка и фото спорят — верим фото; почти квадрат, нет фото, выключено — как в карточке. */
export function orientFlat(w: number, h: number, aspectPhoto?: number | null, rules: FlatOrientRules = RULES): { w: number; h: number; swapped: boolean } {
  if (!rules.enabled || !aspectPhoto || !(aspectPhoto > 0) || !(w > 0) || !(h > 0)) return { w, h, swapped: false };
  const p = rules.porog;
  const ac = w / h;
  if ((ac > p && aspectPhoto < 1 / p) || (ac < 1 / p && aspectPhoto > p)) return { w: h, h: w, swapped: true };
  return { w, h, swapped: false };
}

/** Плоский предмет сцены с учётом фото: роль не та или фото нет — как пришло. */
export function orientedFlat(role: string | undefined, w: number, h: number, aspectPhoto?: number | null, rules: FlatOrientRules = RULES): { w: number; h: number; swapped: boolean } {
  return flatOrientApplies(role, rules) ? orientFlat(w, h, aspectPhoto, rules) : { w, h, swapped: false };
}
