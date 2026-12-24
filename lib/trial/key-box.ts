// Ключ правки агента — зашифрованным в базе (T-20261223-admin-klyuchi, план п. 1; владелец TG 4953 «ключи храни для админа»).
// AES-256-GCM, секрет — `TRIAL_KEY_SECRET` (32 байта base64) только в env службы, не в базе: утечка одной базы ключей не даёт.
// Нет секрета (или он не 32 байта) — `sealEditKey` возвращает null: ключ не сохраняется, всё как было. Это и есть выключатель (по умолчанию выкл.).
// Смена секрета: новый — в `TRIAL_KEY_SECRET`, прежний — в `TRIAL_KEY_SECRET_PREV`; каждая запись несёт номер своего секрета (`kid`).
// Запись привязана к номеру задания (доп. данные GCM): шифр одного задания, переставленный в другое, не откроется.
// Вид: `v1.<kid>.<iv>.<tag>.<шифр>` (base64url) — как у секретов вебхуков партнёров (`lib/partner-api/secret-box.ts`).
// Тег — ровно 16 байт (приёмка r5 Н1, 24.12): иначе GCM принял бы усечённый тег, и подлинность записи была бы 32 бита. Прежние записи — с тегом 16, читаются.

import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";

type Env = Record<string, string | undefined>;

const TAG_LEN = 16;

const keyOf = (b64: string | undefined): Buffer | null => {
  if (!b64) return null;
  const k = Buffer.from(b64, "base64");
  return k.length === 32 ? k : null;
};
const kidOf = (k: Buffer): string => createHash("sha256").update(k).digest("hex").slice(0, 8);
const aad = (jobId: string): Buffer => Buffer.from(`trial-edit-key|${jobId}`, "utf8");
const b64u = (b: Buffer): string => b.toString("base64url");

/** Секрет шифра задан и годен — ключи сохраняются и читаются. */
export const keyBoxOn = (env: Env = process.env): boolean => keyOf(env.TRIAL_KEY_SECRET) !== null;

/** Зашифровать ключ правки задания; null — секрета нет (ключ не сохраняем, как было). */
export function sealEditKey(jobId: string, key: string, env: Env = process.env): string | null {
  const k = keyOf(env.TRIAL_KEY_SECRET);
  if (!k) return null;
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", k, iv, { authTagLength: TAG_LEN });
  c.setAAD(aad(jobId));
  const ct = Buffer.concat([c.update(key, "utf8"), c.final()]);
  return ["v1", kidOf(k), b64u(iv), b64u(c.getAuthTag()), b64u(ct)].join(".");
}

/** Расшифровать: секрет — тот, чей номер в записи (текущий или прежний). Чужое задание, чужой секрет, подмена, порча — null. */
export function openEditKey(jobId: string, box: string, env: Env = process.env): string | null {
  const [v, kid, iv, tag, ct, ...rest] = box.split(".");
  if (v !== "v1" || !kid || !iv || !tag || ct === undefined || rest.length) return null;
  const k = [keyOf(env.TRIAL_KEY_SECRET), keyOf(env.TRIAL_KEY_SECRET_PREV)].find((x) => x && kidOf(x) === kid);
  if (!k) return null;
  const t = Buffer.from(tag, "base64url");
  if (t.length !== TAG_LEN) return null;
  try {
    const d = createDecipheriv("aes-256-gcm", k, Buffer.from(iv, "base64url"), { authTagLength: TAG_LEN });
    d.setAAD(aad(jobId));
    d.setAuthTag(t);
    return Buffer.concat([d.update(Buffer.from(ct, "base64url")), d.final()]).toString("utf8");
  } catch {
    return null;
  }
}
