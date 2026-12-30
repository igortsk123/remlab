// Z177 · зона Г (K02): какой экран /try видит человек — без БД, чтобы проверялось таблицей. Вход выключен — прежний экран; не вошёл — «Войдите»;
// бухгалтер и агент без флага «/try» (Z456: раньше агент видел форму и отказ — только после выбора файла) — «нет права», раньше остатка; остаток компании 0 —
// форма недоступна и сказано, что делать (админ пополняет, агент просит админа); иначе форма. `canTry` смотрим только у агента (у админа в базе он всегда false).
export type TryScreen = "form" | "login" | "noright" | "limit-admin" | "limit-other";

export function tryScreen(login: boolean, actor: { role: "admin" | "agent" | "accountant"; canTry?: boolean } | null, remaining: number | null): TryScreen {
  if (!login) return "form";
  if (!actor) return "login";
  if (actor.role === "accountant" || (actor.role === "agent" && actor.canTry === false)) return "noright";
  if (remaining !== null && remaining <= 0) return actor.role === "admin" ? "limit-admin" : "limit-other";
  return "form";
}
