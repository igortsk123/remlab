// Z195-Э4 (план vyzyvalshchik-01 п. 8, задание c2 15:50): тревоги по общему учёту вызовов чтения (`read_calls`) и по живости воркеров — НА СЕРВЕРЕ, без дома:
//   dom_molchit        — ни один домашний воркер не опрашивает сайт и не держит аренду дольше N минут (запасной вне дома — не дом);
//   zhdet_bez_chteniya — задание ждёт воркера дольше срока дома и по нему не было ни одного вызова чтения;
//   api_dolya          — за окно доля платных вызовов с кодом «нет денег» / «лимит шлюза» не меньше порога (коды — `read-errors.json`);
//   poteryannye        — вызов открыт и не закрыт дольше срока (воркер пропал посреди платного запроса; расход неизвестен).
// Пороги и «не чаще раза в N минут» — `tools/floorplan/rules/read-alarms.json`. Отправка — служебным ботом (`LEADS_ADMIN_TG_*`), без токена бота — молча (условия остаются видны в `readAlarms`).
// Зовёт таймер сигналов раз в минуту (`app/api/internal/signals/flush`). Время считает база (`now()`), не часы сайта.
import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";
import { CALL_LOST_AFTER_MS } from "@/lib/trial/read-calls";
import { claimable, workerOnline } from "@/lib/trial/sql";
import rules from "@/tools/floorplan/rules/read-alarms.json";

export type ReadAlarmCode = "dom_molchit" | "zhdet_bez_chteniya" | "api_dolya" | "poteryannye";
export type ReadAlarm = { code: ReadAlarmCode; text: string };

const R = rules as unknown as {
  dom_molchit: { min: number }; zhdet_bez_chteniya: { online_s: number; queue_s: number };
  api_dolya: { okno_min: number; min_vyzovov: number; dolya: number; kody: string[] };
  poteryannye: { okno_min: number; min: number }; ne_chashe_min: Record<ReadAlarmCode, number>;
};
const LOST_S = Math.round(CALL_LOST_AFTER_MS / 1000);
const OPEN = sql`('chosen', 'sent', 'answered')`;
const rows = async <T>(q: SQL) => (await db().execute(q)) as unknown as T[];
const lostNow = sql`(state = 'lost' or (state in ${OPEN} and opened_at < now() - make_interval(secs => ${LOST_S}::int)))`;

const human = (sec: number): string => (sec >= 7200 ? `${Math.round(sec / 3600)} ч` : `${Math.max(1, Math.round(sec / 60))} мин`);

/** Вызов, который открыт и не закрыт дольше срока, — «потерян» (раньше метка ставилась только при следующем open того же задания). */
export async function sweepLost(): Promise<number> {
  const r = await rows<{ id: string }>(sql`update read_calls set state = 'lost', closed_at = coalesce(closed_at, now())
    where state in ${OPEN} and opened_at < now() - make_interval(secs => ${LOST_S}::int) returning id`);
  return r.length;
}

/** Какие тревоги действуют СЕЙЧАС (без отправки и без срока «не чаще»). */
export async function readAlarms(): Promise<ReadAlarm[]> {
  const out: ReadAlarm[] = [];
  const w = sql.raw("w");
  const [dom] = await rows<{ alive: number; reserve: number; silent_s: number | null; waiting: number }>(sql`select
      (select count(*) from trial_workers w where w.id not like 'rezerv-%' and ${workerOnline(w)})::int as alive,
      (select count(*) from trial_workers w where w.id like 'rezerv-%' and ${workerOnline(w)})::int as reserve,
      (select extract(epoch from now() - max(last_seen))::float8 from trial_workers w where w.id not like 'rezerv-%') as silent_s,
      (select count(*) from trial_jobs t where ${claimable(sql.raw("t"))})::int as waiting`);
  if (dom && dom.alive === 0 && (dom.silent_s === null || dom.silent_s > R.dom_molchit.min * 60)) {
    out.push({ code: "dom_molchit", text: `Дом не отвечает${dom.silent_s === null ? " (воркеров дома не было вовсе)" : ` уже ${human(dom.silent_s)}`}: ни один домашний воркер не опрашивает сайт. Заданий ждёт: ${dom.waiting}. Запасной исполнитель на связи: ${dom.reserve > 0 ? "да" : "нет"}.` });
  }
  const [wt] = await rows<{ n: number; oldest: number | null }>(sql`select count(*)::int as n, max(extract(epoch from now() - t.created_at))::float8 as oldest from trial_jobs t
    where ${claimable(sql.raw("t"))} and not exists (select 1 from read_calls c where c.job_id = t.id)
      and extract(epoch from now() - t.created_at) > (case when coalesce(t.partner_speed, 'online') = 'queue' then ${R.zhdet_bez_chteniya.queue_s}::int else ${R.zhdet_bez_chteniya.online_s}::int end)`);
  if (wt && wt.n > 0) out.push({ code: "zhdet_bez_chteniya", text: `Ждут чтения дольше срока и без единого вызова: ${wt.n} (самое старое — ${human(wt.oldest ?? 0)}). Проверьте воркеров: дом и запасной.` });
  const win = sql`opened_at > now() - make_interval(mins => ${R.api_dolya.okno_min}::int)`;
  const [tot] = await rows<{ total: number }>(sql`select count(*)::int as total from read_calls where path = 'api' and state <> 'void' and ${win}`);
  const bad = await rows<{ error_code: string; n: number }>(sql`select error_code, count(*)::int as n from read_calls where path = 'api' and state <> 'void' and ${win}
    and error_code in (${sql.join(R.api_dolya.kody.map((k) => sql`${k}`), sql`, `)}) group by error_code`);
  const total = tot?.total ?? 0;
  const nBad = bad.reduce((a, b) => a + b.n, 0);
  if (total >= R.api_dolya.min_vyzovov && nBad / total >= R.api_dolya.dolya) {
    const of = (c: string) => bad.find((b) => b.error_code === c)?.n ?? 0;
    out.push({ code: "api_dolya", text: `За последний час платных вызовов чтения: ${total}, из них «нет денег на шлюзе» — ${of("api_no_money")}, «лимит шлюза» — ${of("api_rate_limit")} (${Math.round((nBad / total) * 100)} %).` });
  }
  const [lost] = await rows<{ n: number }>(sql`select count(*)::int as n from read_calls where ${lostNow} and opened_at > now() - make_interval(mins => ${R.poteryannye.okno_min}::int)`);
  if (lost && lost.n >= R.poteryannye.min) out.push({ code: "poteryannye", text: `Потеряно вызовов чтения за час: ${lost.n} — воркер пропал посреди платного запроса, расход неизвестен.` });
  return out;
}

type Send = (text: string) => Promise<boolean> | boolean;
const tg: Send = async (t) => (await tgSend(ADMIN_TG_TOKEN(), ADMIN_TG_CHAT(), t)) !== null;

/** Метка «потерян» + отправка действующих тревог, не чаще срока на вид. Метка срока ставится ДО отправки (две минуты подряд не продублируют) и снимается, если отправка не вышла. */
export async function flushReadAlarms(send: Send = tg): Promise<{ raised: ReadAlarmCode[]; sent: ReadAlarmCode[]; lost: number }> {
  const lost = await sweepLost();
  const alarms = await readAlarms();
  const sent: ReadAlarmCode[] = [];
  for (const a of alarms) {
    const gap = R.ne_chashe_min[a.code];
    const mine = await rows<{ code: string }>(sql`insert into read_alarm_sent (code, sent_at) values (${a.code}, now())
      on conflict (code) do update set sent_at = now() where read_alarm_sent.sent_at <= now() - make_interval(mins => ${gap}::int) returning code`);
    if (!mine.length) continue;
    let ok = false;
    try { ok = (await send(`❗ Чтение планов: ${a.text}`)) === true; } catch { ok = false; }
    if (ok) sent.push(a.code);
    else await db().execute(sql`delete from read_alarm_sent where code = ${a.code}`);
  }
  return { raised: alarms.map((a) => a.code), sent, lost };
}
