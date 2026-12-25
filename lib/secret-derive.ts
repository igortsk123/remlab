// Ключи подписей кабинета и «Админ» — производные от ключа владельца `TRIAL_OWN_KEY` (дыра 4 проверки API r11, Z130).
// Раньше этот один секрет напрямую подписывал cookie «Админ», cookie кабинета, постоянные коды партнёров и ещё открывал «наши машины»: смена
// утёкшего ключа слепила у всех партнёров коды входа, поэтому менять ключ было страшно, и утёкший ключ жил дальше.
// Теперь у каждого дела свой ключ: HKDF-SHA256 от `TRIAL_OWN_KEY` с меткой дела (`admin-session`, `lk-session`). Утёкший ключ одного дела
// не подходит к другому, а cookie «Админ» не подписывается тем же ключом, что cookie кабинета.
// Коды входа партнёров — отдельно (`LK_CODE_KEY`, см. `codeKey`): их подпись лежит в базе, поэтому её значение при выкладке не меняется.
// Нет ключа владельца на сервере (< 32 знаков) — null: пропуска нет ни у кого, как было.

import { hkdfSync } from "node:crypto";

const MIN_KEY = 32;
const SALT = "remlab-secret-derive-v1";

/** Метки производных ключей: одна метка — одно дело. */
export type DeriveLabel = "admin-session" | "lk-session";

const raw = (name: string, env: NodeJS.ProcessEnv): string | null => {
  const k = env[name] ?? "";
  return k.length >= MIN_KEY ? k : null;
};

/** Ключ владельца как есть (≥ 32 знаков) — только для сверки «наши машины» и входа владельца (`lib/trial/*`); подписывать им нельзя. */
export const ownerSecret = (env: NodeJS.ProcessEnv = process.env): string | null => raw("TRIAL_OWN_KEY", env);

/** Ключ подписи для дела `label`: HKDF-SHA256(ключ владельца, соль, метка), 32 байта, hex. null — на сервере нет ключа владельца. */
export function derive(label: DeriveLabel, env: NodeJS.ProcessEnv = process.env): string | null {
  const k = ownerSecret(env);
  if (!k) return null;
  return Buffer.from(hkdfSync("sha256", k, SALT, label, 32)).toString("hex");
}

/**
 * Ключ подписи кодов входа партнёров (`lib/lk/login-code.ts`; подпись лежит в `partner_staff.code_hash` и `lk_login_codes.code_hash`).
 * `LK_CODE_KEY` задан (≥ 32 знаков) — берётся он: ключ владельца можно менять, коды партнёров остаются. `LK_CODE_KEY` задан, но короткий —
 * null (закрыто: лучше без входа, чем тихо на другом ключе). Не задан — ключ владельца как есть, ровно как до этой правки (значение подписи
 * не меняется, прежние коды работают при первой выкладке). Как сменить ключ владельца без потери кодов — `.memory_bank/domain/deployment-details.md` § «Ключ владельца».
 */
export function codeKey(env: NodeJS.ProcessEnv = process.env): string | null {
  const set = (env.LK_CODE_KEY ?? "") !== "";
  return set ? raw("LK_CODE_KEY", env) : ownerSecret(env);
}
