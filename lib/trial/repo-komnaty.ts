// /try С1 (план try-skvoznoy-02, Э2): таблица комнат ЖДЁТ «Далее». Воркер присылает документ экрана под арендой → задание встаёт `komnaty_state = wait`
// (снова queued, аренда снята, попытка возвращена; `claimable` его не отдаёт, «зависшим» не считается, в счёт очереди не идёт — ждёт сколько угодно,
// TG 1961). «Далее» человека (ключ правки из ссылки) → `go` + журнал правок; задание снова в очереди, воркер строит план с правками.

import { partnerApiOn } from "@/lib/partner-api/switch";
import { sql } from "drizzle-orm";
import { KOMNATY_POLYA, type TrialKomnatyDoc, type TrialKomnatyGoIn, type TrialKomnatyPravka } from "@/contracts/trial";
import { trialKomnatyShow } from "@/lib/trial/config";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { AUTO_GO_REQUEST, chooseByHuman, komnatyAutoGo } from "@/lib/trial/komnaty-auto";
import { fence, spentSet } from "@/lib/trial/repo-worker";
import { saveZadaniya, splitDoc } from "@/lib/trial/repo-zadaniya";
import { jsonOf, rows } from "@/lib/trial/sql";

export type KomnatyAck = { ok: true } | { ok: false; status: number; error: string };

/** Таблица от воркера: задание ждёт «Далее» человека. 409 — аренда потеряна.
 *  Таблицу человеку НЕ показываем (владелец 30.11, TG 2333, `komnaty-auto.ts`): сразу `go` без правок — как `goKomnaty`, только от системы; показ и «Далее» совпадают
 *  по времени (пауза таймера нулевая), воркер берёт задание заново и строит план с прочитанными значениями. Показываем, как раньше, когда включён `TRIAL_KOMNATY_SHOW=1`
 *  или квартиру выбирает человек (`chooseByHuman`). */
export async function acceptWorkerKomnaty(f: { id: string; attempt: number; leaseToken: string; spentUsd?: number }, whole: TrialKomnatyDoc, show = trialKomnatyShow()): Promise<KomnatyAck> {
  const { doc, zad } = splitDoc(whole);                          // задание Gemini — владельцу отдельно, в публичный документ не попадает
  // задание партнёра API: человека у экрана нет — «Далее» система жмёт всегда, квартира по умолчанию (план partner-api-01 § «Как идёт»).
  // API выключен (`lib/partner-api/switch.ts`) — запроса нет, решение как на origin/main.
  const partner = partnerApiOn()
    && (await rows<{ partner: boolean }>(sql`select partner_id is not null as partner from trial_jobs where id = ${f.id}`))[0]?.partner === true;
  const auto = partner || komnatyAutoGo(doc, show);
  const state = auto
    ? sql`komnaty_state = 'go', komnaty_pravki = ${JSON.stringify({ request_id: AUTO_GO_REQUEST, pravki: [] })}::jsonb, komnaty_go_at = coalesce(komnaty_go_at, now()), next_run_at = now(),`
    : sql`komnaty_state = 'wait', komnaty_pravki = null,`;
  const r = await rows<{ id: string }>(sql`update trial_jobs set status = 'queued', attempt = greatest(0, attempt - 1), lease_token = null,
      lease_until = null, komnaty = ${JSON.stringify(doc)}::jsonb, ${state} komnaty_at = now(),
      komnaty_shown_at = coalesce(komnaty_shown_at, now()), ${spentSet(f.spentUsd)} where ${fence(f)} returning id`);
  if (!r.length) return { ok: false, status: 409, error: "lease_lost" };
  await saveZadaniya(f.id, zad);
  return { ok: true };
}

/** Подсветка фоновой сверки OCR (T-try-bystro-tablica): документ меняется, только пока задание ЖДЁТ «Далее» и номера строк те же (правки человека
 *  живут на странице и ссылаются на них). 425 `not_yet` — воркер ещё не отдал таблицу (сверка повторит); 409 `not_waiting` — «Далее» уже нажато или
 *  задания нет на этом шаге (сверка больше не нужна); 422 `bad_row` — другие строки. */
export async function sverkaKomnaty(id: string, whole: TrialKomnatyDoc): Promise<KomnatyAck> {
  const { doc, zad } = splitDoc(whole);
  const [j] = await rows<{ status: string; komnaty_state: string | null; komnaty: unknown }>(
    sql`select status, komnaty_state, komnaty from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, status: 404, error: "not_found" };
  if (j.komnaty_state == null && (j.status === "queued" || j.status === "running")) return { ok: false, status: 425, error: "not_yet" };
  if (j.komnaty_state !== "wait" || j.komnaty == null) return { ok: false, status: 409, error: "not_waiting" };
  const prev = jsonOf<TrialKomnatyDoc>(j.komnaty);
  if (prev.rows.map((r) => r.n).join(",") !== doc.rows.map((r) => r.n).join(",")) return { ok: false, status: 422, error: "bad_row" };
  // сверка меняет только подсветку: поля, которые кладёт воркер помимо таблицы («Взято с сайта», T-try-imya-fajla), не теряются
  const withSajt: TrialKomnatyDoc = doc.sajt == null && prev.sajt != null ? { ...doc, sajt: prev.sajt } : doc;
  const r = await rows<{ id: string }>(sql`update trial_jobs set komnaty = ${JSON.stringify(withSajt)}::jsonb
      where id = ${id} and komnaty_state = 'wait' and status = 'queued' returning id`);
  if (!r.length) return { ok: false, status: 409, error: "not_waiting" };
  await saveZadaniya(id, zad);
  return { ok: true };
}

/** Правки руками ↔ строки документа: строка есть, у общей — только площадь. Значения не сверяются (журнал человека как есть). */
export function pravkiFit(doc: TrialKomnatyDoc | null, pravki: TrialKomnatyPravka[]): boolean {
  const rows = new Set((doc?.rows ?? []).map((r) => r.n));
  return pravki.every((p) => (p.stroka === "obshchaya" ? p.pole === "ploshchad" : rows.has(p.stroka)) && KOMNATY_POLYA.includes(p.pole));
}

/** Экран, к строкам которого относятся правки «Далее» (совет 106 § 3.4): квартира не выбрана — сам документ; выбрана — экран этой квартиры из
 *  `kvartiry`. Выбрана, а такой нет (переключателя не было, чужой номер) — null: «Далее» отвечает 422, сборка не строит квартиру, которой человек не видел. */
export function fitDocOf(doc: TrialKomnatyDoc | null, kvartira: number | undefined): TrialKomnatyDoc | null {
  if (kvartira === undefined) return doc;
  return doc?.kvartiry?.find((v) => v.apt === kvartira)?.doc ?? null;
}

/** Ни одна квартира не совпала с общей (`doc.vyborNuzhen`, директор 29.11): «Далее» без выбора квартиры не принимается — сборка не строит квартиру
 *  наугад. Переключателя нет — выбор не нужен. */
export function needKvartira(doc: TrialKomnatyDoc | null, kvartira: number | undefined): boolean {
  return kvartira === undefined && chooseByHuman(doc);
}

export type KomnatyGo ={ ok: true; repeated: boolean } | { ok: false; status: number; error: string };

/** «Далее»: 404 нет · 410 снято · 403 ключ не тот · 409 `not_waiting` (таблицы нет / уже строим с другой отправкой) · 422 правка не к строке
 *  (`bad_row`), квартиры нет на экране (`bad_kvartira`), квартира не выбрана, а выбрать нужно (`need_kvartira`). */
export async function goKomnaty(id: string, inp: TrialKomnatyGoIn): Promise<KomnatyGo> {
  const [j] = await rows<{ edit_key_hash: string | null; status: string; komnaty_state: string | null; komnaty: unknown; komnaty_pravki: unknown }>(
    sql`select edit_key_hash, status, komnaty_state, komnaty, komnaty_pravki from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, status: 404, error: "not_found" };
  if (j.status === "expired") return { ok: false, status: 410, error: "expired" };
  if (!editKeyMatches(inp.k, j.edit_key_hash)) return { ok: false, status: 403, error: "forbidden" };
  const prior = j.komnaty_pravki == null ? null : jsonOf<{ request_id?: string }>(j.komnaty_pravki);
  if (j.komnaty_state === "go") return prior?.request_id === inp.request_id ? { ok: true, repeated: true } : { ok: false, status: 409, error: "not_waiting" };
  if (j.komnaty_state !== "wait") return { ok: false, status: 409, error: "not_waiting" };
  const doc = j.komnaty == null ? null : jsonOf<TrialKomnatyDoc>(j.komnaty);
  if (needKvartira(doc, inp.kvartira)) return { ok: false, status: 422, error: "need_kvartira" };
  const fit = fitDocOf(doc, inp.kvartira);
  if (inp.kvartira !== undefined && !fit) return { ok: false, status: 422, error: "bad_kvartira" };
  if (!pravkiFit(fit, inp.pravki)) return { ok: false, status: 422, error: "bad_row" };
  const body = JSON.stringify({ request_id: inp.request_id, pravki: inp.pravki, ...(inp.comment ? { comment: inp.comment } : {}),
    ...(inp.kvartira !== undefined ? { kvartira: inp.kvartira } : {}) });
  const r = await rows<{ id: string }>(sql`update trial_jobs set komnaty_state = 'go', komnaty_pravki = ${body}::jsonb, komnaty_at = now(),
      komnaty_go_at = coalesce(komnaty_go_at, now()), next_run_at = now() where id = ${id} and komnaty_state = 'wait' and status = 'queued' returning id`);
  return r.length ? { ok: true, repeated: false } : { ok: false, status: 409, error: "not_waiting" };
}
