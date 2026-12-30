// Z177 · зона Г (K02): какой экран /try видит человек — без БД, чтобы проверялось таблицей. Вход выключен — прежний экран; не вошёл — «Войдите»;
// бухгалтер — «нет права»; остаток компании 0 — форма недоступна и сказано, что делать (админ пополняет, агент просит админа); иначе форма.
export type TryScreen = "form" | "login" | "noright" | "limit-admin" | "limit-other";

export function tryScreen(login: boolean, actor: { role: "admin" | "agent" | "accountant" } | null, remaining: number | null): TryScreen {
  if (!login) return "form";
  if (!actor) return "login";
  if (actor.role === "accountant") return "noright";
  if (remaining !== null && remaining <= 0) return actor.role === "admin" ? "limit-admin" : "limit-other";
  return "form";
}
