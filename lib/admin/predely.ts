// «Пределы API» партнёра в «Админ» (Z139, владелец TG 5708): одновременных запросов, действующих ключей, порог «за 10 минут».
// Меняет только админ (ручка за `isAdminRequest`); партнёр свои пределы видит в «Ключи API», но не меняет. Пусто (null) — «по умолчанию»
// (`lib/partner-api/predely.json`); порог «за 10 минут» пусто — выключен. Каждое изменение — в журнал админа «было → стало».

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { API_SCOPE } from "@/lib/partner-api/keys";
import { PREDELY_DEFAULT, cleanPredel, predelyOf, type PredelyRow } from "@/lib/partner-api/predely";
import { auditInsert } from "@/lib/admin/audit";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

export const RATE10_MAX = 1_000_000;

/** Что хранится у партнёра: `null` — «по умолчанию» (порог «за 10 минут»: выключен). */
export type PredelyOwn = { concurrent: number | null; keys: number | null; rate10: number | null };
export type PredelyInfo = { ok: true; own: PredelyOwn; now: { concurrent: number; keys: number; rate10: number | null }; defaults: typeof PREDELY_DEFAULT; activeKeys: number; /** Действующих ключей, выданных как тестовые, у партнёра в боевом режиме: они работают как боевые (Z130 №8). */ testKeysInLive: number };
export type PredelyError = "not_found" | "bad_value";
export type PredelyFail = { ok: false; error: PredelyError };

const audit = (partnerId: string, detail: Record<string, unknown>, actor: string) => auditInsert("partner.predely", partnerId, detail, actor);

const ownOf = (r: PredelyRow): PredelyOwn => ({ concurrent: r.api_concurrent, keys: r.api_keys_max, rate10: r.api_rate10 });

export async function predelyInfo(partnerId: string): Promise<PredelyInfo | PredelyFail> {
  const [p] = await q<PredelyRow & { active_keys: number; test_in_live: number }>(db(), sql`
    select api_concurrent, api_keys_max, api_rate10,
      (select count(*)::int from partner_keys k where k.partner_id = p.id and k.active and ${API_SCOPE} = any(k.scopes)) as active_keys,
      (select count(*)::int from partner_keys k where k.partner_id = p.id and p.mode = 'live' and k.active and ${API_SCOPE} = any(k.scopes) and left(k.hint, 8) = 'rl_test_') as test_in_live
    from partners p where p.id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  return { ok: true, own: ownOf(p), now: predelyOf(p), defaults: PREDELY_DEFAULT, activeKeys: p.active_keys, testKeysInLive: p.test_in_live };
}

/** Сохранить пределы целиком: каждое поле — число или `null` («по умолчанию»); не число/дробь/ноль/больше потолка — `bad_value`, ничего не меняется. */
export async function setPredely(partnerId: string, input: { concurrent: unknown; keys: unknown; rate10: unknown }, actor: string): Promise<PredelyInfo | PredelyFail> {
  if (!actor) throw new Error("setPredely: нужен actor — кто сделал");
  const concurrent = cleanPredel(input.concurrent);
  const keys = cleanPredel(input.keys);
  const rate10 = cleanPredel(input.rate10, RATE10_MAX);
  if (concurrent === undefined || keys === undefined || rate10 === undefined) return { ok: false, error: "bad_value" };
  const done = await db().transaction(async (tx): Promise<{ before: PredelyOwn } | null> => {
    const [p] = await q<PredelyRow>(tx, sql`select api_concurrent, api_keys_max, api_rate10 from partners where id = ${partnerId} for update`);
    if (!p) return null;
    const before = ownOf(p);
    const after: PredelyOwn = { concurrent, keys, rate10 };
    if (JSON.stringify(before) !== JSON.stringify(after)) {
      await tx.execute(sql`update partners set api_concurrent = ${concurrent}::int, api_keys_max = ${keys}::int, api_rate10 = ${rate10}::int where id = ${partnerId}`);
      await tx.execute(audit(partnerId, { before, after }, actor));
    }
    return { before };
  });
  if (!done) return { ok: false, error: "not_found" };
  return predelyInfo(partnerId);
}
