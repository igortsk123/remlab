// Подписанный договор партнёра: файл, разбор, «было → станет», «Подставить» (Z179). Таблица `partner_contract_files` (миграция 099).
// ГЛАВНОЕ: до «Подставить» в `partners` не пишется ничего — предложение лежит отдельной строкой. Файл и текст договора видит только админ;
// в логи, трейс и журнал идут только метаданные (имя, размер, хэш, цена), не содержимое.

import { createHash } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { auditInsert } from "@/lib/admin/audit";
import { POLYA, POLE_KOLONKA, razobrat, sravnit, type Pole, type Predlozhenie, type Stroka, type Tekushchee } from "@/lib/partner/dogovor-polya";
import { RazborError, razbornikPoUmolchaniyu, type Fajl, type Razbornik } from "@/lib/partner/dogovor-razbor";

export const MAX_BAJT = 10 * 1024 * 1024;
export const RAZBOROV_PARTNERU_V_SUTKI = 5;
export const RAZBOROV_VSEGO_V_SUTKI = 30;
/** Разбор «идёт» дольше этого — считаем оборванным (сервер перезапустился посреди вызова): строку можно загрузить заново. */
const ZAVIS_MIN = 3;

export type DogovorError =
  | "not_found" | "bad_file" | "too_big" | "bad_type" | "rate_partner" | "rate_all"
  | "scan_not_found" | "not_proposed" | "bad_pole" | "pole_problema" | "nuzhno_podtverzhdenie" | "no_file";

type Fail = { ok: false; error: DogovorError };
type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(tx: Pick<Tx, "execute">, s: ReturnType<typeof sql>): Promise<T[]> => (await tx.execute(s)) as unknown as T[];

/** Тип файла — по первым байтам, а не по заголовку запроса (его подделать проще). */
export function tipFajla(b: Buffer): Fajl["mime"] | null {
  if (b.length >= 5 && b.subarray(0, 5).toString("latin1") === "%PDF-") return "application/pdf";
  if (b.length >= 8 && b.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))) return "image/png";
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "image/jpeg";
  return null;
}
const imyaFajla = (s: unknown): string => {
  const t = typeof s === "string" ? s.replace(/[\u0000-\u001f\u007f<>"\\/]/g, " ").replace(/\s+/g, " ").trim().slice(0, 200) : "";
  return t || "dogovor";
};
const segodnya = (now: Date): string => now.toISOString().slice(0, 10);

type KartochkaRow = { name: string; legal_name: string | null; inn: string | null; kpp: string | null; ogrn: string | null; address: string | null; contract_no: string | null; contract_date: string | null; contract_signer: string | null };
const KARTOCHKA = sql`select name, legal_name, inn, kpp, ogrn, address, contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date, contract_signer from partners`;
const tekushchee = (p: KartochkaRow): Tekushchee => ({
  nomer: p.contract_no, data: p.contract_date, nazvanie: p.legal_name, inn: p.inn, kpp: p.kpp, ogrn: p.ogrn, adres: p.address, podpisant: p.contract_signer,
});

export type Zagruzka = { ok: true; id: number; povtor: boolean; status: "razbor" | "predlozheno" | "primeneno" | "oshibka"; error?: string } | Fail;

/**
 * Загрузить файл и разобрать. Тот же файл у партнёра (по хэшу), пока он «предложен» или «подставлен», второй раз не разбирается — вернётся прежняя строка.
 * Потолки: 5 разборов на партнёра и 30 всего за 24 часа (считаются и неудачные). Сбой модели — строка «ошибка», карточка не меняется.
 */
export async function zagruzit(partnerId: string, f: { name?: unknown; body: Buffer }, o: { actor: string; razbornik?: Razbornik; now?: Date }): Promise<Zagruzka> {
  if (f.body.length === 0) return { ok: false, error: "bad_file" };
  if (f.body.length > MAX_BAJT) return { ok: false, error: "too_big" };
  const mime = tipFajla(f.body);
  if (!mime) return { ok: false, error: "bad_type" };
  const now = o.now ?? new Date();
  const name = imyaFajla(f.name);
  const sha = createHash("sha256").update(f.body).digest("hex");

  const start = await db().transaction(async (tx) => {
    const own = await q<{ id: string }>(tx, sql`select id from partners where id = ${partnerId} for update`);   // замок партнёра: два загрузчика подряд
    if (!own[0]) return { ok: false as const, error: "not_found" as const };
    const old = await q<{ id: string; status: string; fresh: boolean }>(tx, sql`
      select id, status, (uploaded_at > now() - ${ZAVIS_MIN + " minutes"}::interval) as fresh from partner_contract_files
      where partner_id = ${partnerId} and sha256 = ${sha} and removed_at is null`);
    const prev = old[0];
    if (prev && (prev.status === "predlozheno" || prev.status === "primeneno" || (prev.status === "razbor" && prev.fresh))) {
      return { ok: true as const, id: Number(prev.id), povtor: true as const, status: prev.status as "razbor" | "predlozheno" | "primeneno" };
    }
    const [n] = await q<{ mine: number; total: number }>(tx, sql`
      select count(*) filter (where partner_id = ${partnerId})::int as mine, count(*)::int as total
      from partner_contract_files where uploaded_at > now() - interval '24 hours'`);
    if (n!.mine >= RAZBOROV_PARTNERU_V_SUTKI) return { ok: false as const, error: "rate_partner" as const };
    if (n!.total >= RAZBOROV_VSEGO_V_SUTKI) return { ok: false as const, error: "rate_all" as const };
    // прежняя неудачная/отклонённая/оборванная попытка с тем же файлом уходит «в убранные» (строка и журнал остаются), чтобы файл можно было загрузить снова
    if (prev) await tx.execute(sql`update partner_contract_files set body = null, removed_at = now() where id = ${prev.id}::bigint`);
    const [row] = await q<{ id: string }>(tx, sql`
      insert into partner_contract_files (partner_id, file_name, mime, size_bytes, sha256, body)
      values (${partnerId}, ${name}, ${mime}, ${f.body.length}, ${sha}, ${f.body}) returning id`);
    await tx.execute(auditInsert("partner.dogovor_zagruzka", partnerId, { scanId: Number(row!.id), file: name, mime, size: f.body.length, sha256: sha }, o.actor));
    return { ok: true as const, id: Number(row!.id), povtor: false as const, status: "razbor" as const };
  });
  if (!start.ok || start.povtor) return start;

  // Вызов модели — вне транзакции (до минуты). Содержимое договора дальше строки таблицы не идёт.
  try {
    const otvet = await (o.razbornik ?? razbornikPoUmolchaniyu())({ name, mime, body: f.body });
    const pr = razobrat(otvet.raw, segodnya(now));
    await db().execute(sql`
      update partner_contract_files set status = 'predlozheno', fields = ${JSON.stringify(pr)}::jsonb, model = ${otvet.model},
        tokens_in = ${otvet.tokensIn}, tokens_out = ${otvet.tokensOut}, cost_usd = ${otvet.costUsd.toFixed(5)}::numeric where id = ${start.id}::bigint`);
    return { ok: true, id: start.id, povtor: false, status: "predlozheno" };
  } catch (e) {
    const text = e instanceof RazborError ? e.message : "Разбор не удался. Впишите договор руками или попробуйте ещё раз.";
    await db().execute(sql`update partner_contract_files set status = 'oshibka', error = ${text} where id = ${start.id}::bigint`);
    return { ok: true, id: start.id, povtor: false, status: "oshibka", error: text };
  }
}

export type Predupr = { podpis: boolean; oplachennye: boolean };
export type FajlItem = {
  id: number; name: string; mime: string; size: number; uploadedAt: string; status: "razbor" | "predlozheno" | "primeneno" | "otkloneno" | "oshibka"; fileRemoved: boolean;
  error: string | null; costUsd: number | null; podpisan: Predlozhenie["podpisan"] | null; stroki: Stroka[] | null; predupr: Predupr | null;
  appliedAt: string | null; appliedFields: Record<string, { bylo: string | null; stalo: string | null }> | null;
};
export type Spisok = { ok: true; partner: { id: string; name: string }; tekushchee: Tekushchee; faily: FajlItem[] } | Fail;

/** Экран «Договор»: что сейчас в карточке и последние загрузки (без самих файлов). */
export async function spisok(partnerId: string): Promise<Spisok> {
  const [p] = await q<KartochkaRow>(db(), sql`${KARTOCHKA} where id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  const now = tekushchee(p);
  const [pay] = await q<{ n: number }>(db(), sql`select count(*)::int as n from partner_topup_requests where partner_id = ${partnerId} and status = 'done'`);
  const rows = await q<{
    id: string; file_name: string; mime: string; size_bytes: number; uploaded_at: string; status: FajlItem["status"]; has_body: boolean; fields: Predlozhenie | null;
    error: string | null; cost_usd: string | null; applied_at: string | null; applied_fields: FajlItem["appliedFields"]; stale: boolean;
  }>(db(), sql`
    select id, file_name, mime, size_bytes, to_char(uploaded_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as uploaded_at, status, (body is not null) as has_body, fields, error, cost_usd::text,
      to_char(applied_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as applied_at, applied_fields, (status = 'razbor' and uploaded_at < now() - ${ZAVIS_MIN + " minutes"}::interval) as stale
    from partner_contract_files where partner_id = ${partnerId} order by id desc limit 20`);
  const faily = rows.map((r): FajlItem => {
    const pr = r.status === "predlozheno" && r.fields ? r.fields : null;
    const stroki = pr ? sravnit(pr, now) : null;
    const menyaetUpd = !!stroki?.some((s) => s.status === "izmenit" && ["nazvanie", "inn", "kpp", "ogrn", "adres"].includes(s.pole));
    return {
      id: Number(r.id), name: r.file_name, mime: r.mime, size: r.size_bytes, uploadedAt: r.uploaded_at, fileRemoved: !r.has_body,
      status: r.stale ? "oshibka" : r.status, error: r.stale ? "Разбор прервался. Загрузите файл ещё раз." : r.error,
      costUsd: r.cost_usd === null ? null : Number(r.cost_usd), podpisan: r.fields?.podpisan ?? null, stroki,
      predupr: pr ? { podpis: pr.podpisan !== "da", oplachennye: menyaetUpd && pay!.n > 0 } : null, appliedAt: r.applied_at, appliedFields: r.applied_fields,
    };
  });
  return { ok: true, partner: { id: partnerId, name: p.name }, tekushchee: now, faily };
}

/** Сам файл для скачивания админом; убранный или чужой — `null`. */
export async function fayl(partnerId: string, id: number): Promise<{ name: string; mime: string; body: Buffer } | null> {
  const [r] = await q<{ file_name: string; mime: string; body: Buffer | null }>(db(), sql`select file_name, mime, body from partner_contract_files where id = ${id}::bigint and partner_id = ${partnerId}`);
  return r && r.body ? { name: r.file_name, mime: r.mime, body: Buffer.from(r.body) } : null;
}

export type Podstavleno = { ok: true; polya: Pole[] } | Fail;

/**
 * «Подставить отмеченное»: одна транзакция, пишутся только выбранные поля и только те, что в предложении «изменить» (не «совпало», не «нет», не красные).
 * Подписи не видно / не подтверждена — только с явным `podtverdil`. Повторное нажатие и чужой разбор — отказ, ничего не пишется.
 */
export async function podstavit(partnerId: string, scanId: number, polyaRaw: unknown, o: { actor: string; podtverdil?: boolean }): Promise<Podstavleno> {
  if (!Array.isArray(polyaRaw) || polyaRaw.length === 0 || polyaRaw.length > POLYA.length) return { ok: false, error: "bad_pole" };
  const polya = [...new Set(polyaRaw)];
  if (polya.length !== polyaRaw.length || !polya.every((x): x is Pole => typeof x === "string" && (POLYA as readonly string[]).includes(x))) return { ok: false, error: "bad_pole" };
  return db().transaction(async (tx): Promise<Podstavleno> => {
    const [s] = await q<{ status: string; fields: Predlozhenie | null }>(tx, sql`select status, fields from partner_contract_files where id = ${scanId}::bigint and partner_id = ${partnerId} for update`);
    if (!s) return { ok: false, error: "scan_not_found" };
    if (s.status !== "predlozheno" || !s.fields) return { ok: false, error: "not_proposed" };
    const [p] = await q<KartochkaRow>(tx, sql`${KARTOCHKA} where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const stroki = new Map(sravnit(s.fields, tekushchee(p)).map((x) => [x.pole, x]));
    if (s.fields.podpisan !== "da" && !o.podtverdil) return { ok: false, error: "nuzhno_podtverzhdenie" };
    for (const pole of polya) {
      const st = stroki.get(pole)!;
      if (st.status === "oshibka") return { ok: false, error: "pole_problema" };
      if (st.status !== "izmenit") return { ok: false, error: "bad_pole" };
    }
    const izmeneniya: Record<string, { bylo: string | null; stalo: string | null }> = {};
    for (const pole of polya) {
      const st = stroki.get(pole)!;
      const kol = sql.raw(POLE_KOLONKA[pole]);   // имя колонки — только из закрытой таблицы POLE_KOLONKA
      await tx.execute(pole === "data" ? sql`update partners set ${kol} = ${st.stanet}::date where id = ${partnerId}` : sql`update partners set ${kol} = ${st.stanet} where id = ${partnerId}`);
      izmeneniya[pole] = { bylo: st.bylo, stalo: st.stanet };
    }
    await tx.execute(sql`update partner_contract_files set status = 'primeneno', applied_at = now(), applied_fields = ${JSON.stringify(izmeneniya)}::jsonb where id = ${scanId}::bigint`);
    await tx.execute(auditInsert("partner.dogovor_podstavit", partnerId, { scanId, podpisan: s.fields.podpisan, polya: izmeneniya }, o.actor));
    return { ok: true, polya };
  });
}

/** «Отклонить»: предложение не нужно (или разбор с ошибкой убран с экрана); карточка не меняется. */
export async function otklonit(partnerId: string, scanId: number, actor: string): Promise<{ ok: true } | Fail> {
  const r = await q<{ id: string }>(db(), sql`
    update partner_contract_files set status = 'otkloneno' where id = ${scanId}::bigint and partner_id = ${partnerId} and status in ('predlozheno', 'oshibka') returning id`);
  if (r.length === 0) {
    const [e] = await q<{ id: string }>(db(), sql`select id from partner_contract_files where id = ${scanId}::bigint and partner_id = ${partnerId}`);
    return { ok: false, error: e ? "not_proposed" : "scan_not_found" };
  }
  await db().execute(auditInsert("partner.dogovor_otklonen", partnerId, { scanId }, actor));
  return { ok: true };
}

/** «Убрать файл»: тело обнуляется, строка и журнал остаются; то же предложение можно ещё подставить, пока оно не отклонено. */
export async function ubratFajl(partnerId: string, scanId: number, actor: string): Promise<{ ok: true } | Fail> {
  const r = await q<{ id: string }>(db(), sql`
    update partner_contract_files set body = null, removed_at = now() where id = ${scanId}::bigint and partner_id = ${partnerId} and body is not null returning id`);
  if (r.length === 0) {
    const [e] = await q<{ id: string }>(db(), sql`select id from partner_contract_files where id = ${scanId}::bigint and partner_id = ${partnerId}`);
    return { ok: false, error: e ? "no_file" : "scan_not_found" };
  }
  await db().execute(auditInsert("partner.dogovor_ubran", partnerId, { scanId }, actor));
  return { ok: true };
}
