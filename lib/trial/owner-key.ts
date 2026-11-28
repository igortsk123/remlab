// Ключ владельца в АДРЕСЕ (T-try-etazhi-1; правило «без кодов и логинов»: ссылка-вход с ключом в адресе, владелец 05.09–13.11): `?o=<ключ>` —
// тот же `TRIAL_OWN_KEY`, что у заголовка `x-trial-own-key` (`own-key.ts`: «наши машины»), но для БРАУЗЕРА, который заголовок слать не может.
// Открывает ТОЛЬКО страницу проверки `/try/<id>/check` и отметку «можно строить / нужна правка» (`/api/trial/<id>/mark`). Тур, чертёж и данные
// по нему не открываются (их ключ — ключ правки агента `?k=`, `buyer-gate.ts`).
// Ключа на сервере нет или он короче 32 знаков — пропуска нет ни у кого (как в `own-key.ts`). Сравнение — за постоянное время по sha256, сам ключ
// никуда не пишется и в ответах не возвращается; заголовки ответов — `no-store` + `no-referrer` (`config.ts:TRIAL_HEADERS`), в Referer он не уходит.

import { createHash } from "node:crypto";
import { safeEqual } from "@/lib/safe-equal";

export const OWNER_PARAM = "o";
const MIN_KEY = 32;
/** Форма ключа в адресе: те же знаки, что у токенов, но длиннее (ключ владельца ≥ 32 знаков). */
const SHAPE = /^[A-Za-z0-9_-]{32,128}$/;

const digest = (s: string): string => createHash("sha256").update(s, "utf8").digest("hex");

/** Ключ из адреса (`?o=`); null — нет или не той формы. */
export function ownerKeyParam(url: string): string | null {
  const o = new URL(url).searchParams.get(OWNER_PARAM);
  return o !== null && SHAPE.test(o) ? o : null;
}

/** Ключ подходит к `TRIAL_OWN_KEY`. Нет настроенного ключа (< 32 знаков) — false для всех. */
export function ownerKeyMatches(key: string | null | undefined, env: NodeJS.ProcessEnv = process.env): boolean {
  const want = env.TRIAL_OWN_KEY ?? "";
  if (want.length < MIN_KEY || !key || !SHAPE.test(key)) return false;
  return safeEqual(digest(key), digest(want));
}

/** Запрос по ссылке владельца: верный `?o=` в адресе. */
export const isOwnerRequest = (req: Request, env: NodeJS.ProcessEnv = process.env): boolean => ownerKeyMatches(ownerKeyParam(req.url), env);
