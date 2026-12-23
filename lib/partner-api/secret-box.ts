// Шифр секретов, которые сервер должен уметь прочесть (секрет вебхука партнёра — им подписываем; план partner-api-01 § «Ключи»: «не хешем, с версией»).
// AES-256-GCM, ключ сервера — `PARTNER_SECRET_KEY` (32 байта base64) только в env службы, не в базе. Смена ключа: новый — в `PARTNER_SECRET_KEY`,
// прежний — в `PARTNER_SECRET_KEY_PREV` на время перешифровки; каждая запись несёт номер своего ключа (`kid`).
// Вид записи: `v1.<kid>.<iv>.<tag>.<шифр>` (base64url). Нет ключа — `seal` бросает `no_server_key`: секрет без шифра не сохраняем.

import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";

type Env = Record<string, string | undefined>;

const keyOf = (b64: string | undefined): Buffer | null => {
  if (!b64) return null;
  const k = Buffer.from(b64, "base64");
  return k.length === 32 ? k : null;
};
const kidOf = (k: Buffer): string => createHash("sha256").update(k).digest("hex").slice(0, 8);
const b64u = (b: Buffer): string => b.toString("base64url");

export function seal(plain: string, env: Env = process.env): string {
  const key = keyOf(env.PARTNER_SECRET_KEY);
  if (!key) throw new Error("no_server_key");
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key, iv);
  const ct = Buffer.concat([c.update(plain, "utf8"), c.final()]);
  return ["v1", kidOf(key), b64u(iv), b64u(c.getAuthTag()), b64u(ct)].join(".");
}

/** Расшифровать: ключ — тот, чей номер в записи (текущий или прежний). Чужой ключ, подмена, порча — null. */
export function open(box: string, env: Env = process.env): string | null {
  const [v, kid, iv, tag, ct, ...rest] = box.split(".");
  if (v !== "v1" || !kid || !iv || !tag || ct === undefined || rest.length) return null;
  const key = [keyOf(env.PARTNER_SECRET_KEY), keyOf(env.PARTNER_SECRET_KEY_PREV)].find((k) => k && kidOf(k) === kid);
  if (!key) return null;
  try {
    const d = createDecipheriv("aes-256-gcm", key, Buffer.from(iv, "base64url"));
    d.setAuthTag(Buffer.from(tag, "base64url"));
    return Buffer.concat([d.update(Buffer.from(ct, "base64url")), d.final()]).toString("utf8");
  } catch {
    return null;
  }
}
