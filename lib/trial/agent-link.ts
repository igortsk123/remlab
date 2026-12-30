// Z177 · зона Г: ссылка редактора для ВОШЕДШЕГО агента (контракт Г § 3, решения директора волны 1). Право агента на задание по-прежнему — ключ правки `k` в ссылке
// (протокол и 17 его проверок не тронуты); вошедшему по кабинету сервер отдаёт ЕГО ссылку: ключ лежит зашифрованным (`trial_jobs.edit_key_enc`, `key-box.ts`),
// его пишет приём `lk`/`try` (зона В). Ключ заново не создаётся и не меняется: перевыпуск сломал бы уже розданные ссылки. Редактируемые задания — канал `lk` и `try`;
// `api` закрыт (решение директора). Право — «админ компании: любое задание компании; агент: только своё; бухгалтер: нет; чужая компания — как «нет такого»».
// Правило живёт здесь одним местом (`mayEdit`) до слияния `lib/access` зоны А: тогда тело `mayEdit` заменяет `jobAccess(actor, id, "edit")`, остальное не меняется.

import { sql } from "drizzle-orm";
import { emitAgentEvent, type AgentEventFields, type AgentEventName } from "@/lib/trial/agent-events";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { keyBoxOn, openEditKey } from "@/lib/trial/key-box";
import { isEditableJob } from "@/lib/trial/open-id";
import { validId } from "@/lib/trial/http";
import { rows } from "@/lib/trial/sql";

export type AgentRole = "admin" | "accountant" | "agent";
/** Кто открывает: вошедший сотрудник компании. */
export type AgentActor = { partnerId: string; staffId: number | null; role: AgentRole;
  /** Флаг «/try» сотрудника (`lib/lk/auth.ts`, у агента — из базы на запросе; у админа и бухгалтера всегда false — смотреть только у агента). Нет значения — экран не решает по нему (решает ручка). */
  canTry?: boolean };

export type EditJob = {
  id: string; status: string; partner_id: string | null; source_channel: string | null; created_by_staff_id: number | null;
  edit_key_hash: string | null; edit_key_enc: string | null; revoked: boolean; past_term: boolean; legacy?: boolean;
};

export type AgentLinkResult =
  | { ok: true; url: string }
  | { ok: false; status: 403 | 404 | 409 | 410 | 503; error: "forbidden" | "not_found" | "not_editable" | "gone" | "not_saved" | "keys_not_configured" | "no_secret" };

export type AgentLinkDeps = {
  load: (id: string) => Promise<EditJob | undefined>;
  openKey: (id: string, box: string) => string | null;
  boxOn: () => boolean;
  emit: (name: AgentEventName, fields: AgentEventFields) => Promise<void>;
};

/** Можно ли этому сотруднику править это задание: ok / forbidden (своя компания, чужой агент или бухгалтер) / none (чужая компания или нет такого). */
/** bigint из базы приходит строкой ("7"), поэтому номер сотрудника сравнивается числом. */
export function mayEdit(actor: AgentActor, job: Pick<EditJob, "partner_id" | "created_by_staff_id">): "ok" | "forbidden" | "none" {
  if (!job.partner_id || job.partner_id !== actor.partnerId) return "none";
  if (actor.role === "admin") return "ok";
  if (actor.role === "agent" && actor.staffId !== null && job.created_by_staff_id !== null && Number(job.created_by_staff_id) === actor.staffId) return "ok";
  return "forbidden";
}

export const loadEditJob = async (id: string): Promise<EditJob | undefined> => {
  const [r] = await rows<EditJob>(sql`select j.id, j.status, j.partner_id, j.source_channel, j.created_by_staff_id, j.edit_key_hash, j.edit_key_enc,
      coalesce(j.legacy, false) as legacy, j.partner_revoked_at is not null as revoked, coalesce(j.result_expires_at < now(), false) as past_term from trial_jobs j where j.id = ${id}`);
  return r;
};

/** Подтверждение нажато → ссылка покупателя стала открытой: событие `tour.published {by:"confirm"}` (зона З). Только для редактируемого партнёрского задания. */
export async function emitPublishedByConfirm(id: string, load: AgentLinkDeps["load"] = loadEditJob, emit: AgentLinkDeps["emit"] = emitAgentEvent): Promise<void> {
  try {
    const job = await load(id);
    if (!job || !isEditableJob(job)) return;
    await emit("tour.published", { partnerId: job.partner_id, staffId: job.created_by_staff_id, jobId: id, channel: job.source_channel, detail: { by: "confirm" } });
  } catch {
    // событие не должно ронять ответ агенту
  }
}

const DEFAULTS: AgentLinkDeps = { load: loadEditJob, openKey: (id, box) => openEditKey(id, box), boxOn: () => keyBoxOn(), emit: emitAgentEvent };

/** Ссылка редактора `/try/<id>?k=<ключ>` или причина отказа. Ключ в ответ попадает только при успехе и нигде не пишется (ни в события, ни в журнал). */
export async function agentLinkOf(id: string, actor: AgentActor, deps: AgentLinkDeps = DEFAULTS): Promise<AgentLinkResult> {
  const no = (status: 403 | 404 | 409 | 410 | 503, error: Extract<AgentLinkResult, { ok: false }>["error"]): AgentLinkResult => ({ ok: false, status, error });
  if (!validId(id)) return no(404, "not_found");
  const job = await deps.load(id);
  if (!job) return no(404, "not_found");
  const may = mayEdit(actor, job);
  if (may === "none") return no(404, "not_found");
  if (may === "forbidden") return no(403, "forbidden");
  if (!isEditableJob(job)) return no(409, "not_editable");
  if (job.status === "expired" || job.past_term || job.revoked) return no(410, "gone");
  if (!deps.boxOn()) return no(503, "keys_not_configured");
  if (!job.edit_key_enc || !job.edit_key_hash) return no(409, "not_saved");
  const key = deps.openKey(id, job.edit_key_enc);
  // ключ сверяется с отпечатком: отдаём только ссылку, которая действительно открывает правку (как у админа, `admin.ts:revealAgentLink`)
  if (key === null || !editKeyMatches(key, job.edit_key_hash)) return no(503, "no_secret");
  await deps.emit("agent.open_editor", { partnerId: actor.partnerId, staffId: actor.staffId, jobId: id, channel: job.source_channel });
  return { ok: true, url: `/try/${id}?k=${key}` };
}
