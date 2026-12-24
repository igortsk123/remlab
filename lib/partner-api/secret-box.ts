// Шифр секретов, которые сервер должен уметь прочесть (секрет вебхука партнёра — им подписываем; план partner-api-01 § «Ключи»: «не хешем, с версией»).
// AES-256-GCM, ключ сервера — `PARTNER_SECRET_KEY` (32 байта base64) только в env службы, не в базе. Смена ключа: новый — в `PARTNER_SECRET_KEY`,
// прежний — в `PARTNER_SECRET_KEY_PREV` на время перешифровки; каждая запись несёт номер своего ключа (`kid`).
// Вид записи: `v2.<kid>.<iv>.<tag>.<шифр>` (base64url). Нет ключа — `seal` бросает `no_server_key`: секрет без шифра не сохраняем.
// Запись привязана к владельцу (AAD = `owner`, для вебхука — номер партнёра): шифр партнёра A, перенесённый в карточку B, не открывается
// (приёмка r5 Н2, 24.12). Тег — ровно 16 байт: усечённый тег GCM принимался бы с подлинностью в 32 бита (Н1). Записи `v1` (без привязки) не читаются:
// API партнёров было выключено, записей нет; если где-то есть — перезадать адрес вебхука (новый секрет).

import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";

type Env = Record<string, string | undefined>;

const VER = "v2";
const TAG_LEN = 16;

const keyOf = (b64: string | undefined): Buffer | null => {
  if (!b64) return null;
  const k = Buffer.from(b64, "base64");
  return k.length === 32 ? k : null;
};
const kidOf = (k: Buffer): string => createHash("sha256").update(k).digest("hex").slice(0, 8);
const b64u = (b: Buffer): string => b.toString("base64url");
const aadOf = (owner: string): Buffer => Buffer.from(`partner-secret:${owner}`, "utf8");

/** Зашифровать секрет владельца `owner` (номер партнёра). Пустой владелец — ошибка: запись без привязки не делаем. */
export function seal(plain: string, owner: string, env: Env = process.env): string {
  if (!owner) throw new Error("no_owner");
  const key = keyOf(env.PARTNER_SECRET_KEY);
  if (!key) throw new Error("no_server_key");
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key, iv, { authTagLength: TAG_LEN });
  c.setAAD(aadOf(owner));
  const ct = Buffer.concat([c.update(plain, "utf8"), c.final()]);
  return [VER, kidOf(key), b64u(iv), b64u(c.getAuthTag()), b64u(ct)].join(".");
}

/** Расшифровать секрет владельца `owner`: ключ — тот, чей номер в записи (текущий или прежний). Чужой ключ, чужой владелец, подмена, усечённый тег, порча — null. */
export function open(box: string, owner: string, env: Env = process.env): string | null {
  const [v, kid, iv, tag, ct, ...rest] = box.split(".");
  if (v !== VER || !owner || !kid || !iv || !tag || ct === undefined || rest.length) return null;
  const key = [keyOf(env.PARTNER_SECRET_KEY), keyOf(env.PARTNER_SECRET_KEY_PREV)].find((k) => k && kidOf(k) === kid);
  if (!key) return null;
  const t = Buffer.from(tag, "base64url");
  if (t.length !== TAG_LEN) return null;
  try {
    const d = createDecipheriv("aes-256-gcm", key, Buffer.from(iv, "base64url"), { authTagLength: TAG_LEN });
    d.setAAD(aadOf(owner));
    d.setAuthTag(t);
    return Buffer.concat([d.update(Buffer.from(ct, "base64url")), d.final()]).toString("utf8");
  } catch {
    return null;
  }
}
