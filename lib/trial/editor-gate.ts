// Z177 · зона Г: права при КАЖДОМ обращении к редактору (решение директора №2, п. 2 и 8): ключ правки `k` доказывает, что ссылка своя, но не что человек ещё вправе
// править. Для редактируемого партнёрского задания (канал lk/try, не legacy) ручка дополнительно сверяет сессию кабинета С БАЗОЙ при каждом запросе:
//  • нет входа — 401 `login_required`; сотрудник остановлен — 403 (ничего: ни чтения, ни правок, и по ранее полученной ссылке тоже);
//  • чужая компания — 404; чужой агент и бухгалтер — 403 (`mayEdit`);
//  • компания остановлена — чтение можно, правку (любой метод, кроме GET и HEAD) — 403 `company_stopped`.
// Выключено (`TRY_LOGIN` не 1) и обычные задания /try (без партнёра) — ни запроса к базе, ни изменения ответа. Ключ в ответ не попадает.

import { sql } from "drizzle-orm";
import { lkCookieFromHeader, verifyLkSession } from "@/lib/lk/session";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { loadEditJob, mayEdit, type AgentActor, type AgentRole, type EditJob } from "@/lib/trial/agent-link";
import { fail } from "@/lib/trial/http";
import { isEditableJob } from "@/lib/trial/open-id";
import { rows } from "@/lib/trial/sql";

export type StaffNow = { actor: AgentActor; active: boolean; companyStopped: boolean };
export type EditorGateDeps = { load: (id: string) => Promise<EditJob | undefined>; staff: (req: Request) => Promise<StaffNow | null> };

const roleOf = (r: string): AgentRole => (r === "admin" || r === "agent" ? r : "accountant");

/** Сотрудник из cookie кабинета — свежо из базы (остановили — закрыто сразу). Нет cookie или подпись не сошлась — null. */
export async function staffNow(req: Request, now = Date.now()): Promise<StaffNow | null> {
  const session = verifyLkSession(lkCookieFromHeader(req.headers.get("cookie")), now);
  if (!session) return null;
  const staffId = session.staffId;
  const [r] = await rows<{ partner_id: string; role: string; active: boolean; stopped: boolean }>(sql`
    select s.partner_id, s.role, s.active, p.stopped from partner_staff s join partners p on p.id = s.partner_id where s.id = ${staffId}
      and (s.sessions_after is null or s.sessions_after <= to_timestamp(${session.issuedAt / 1000})) limit 1`);   // отзыв постоянного кода закрывает и входы, открытые раньше (как `lib/lk/auth.ts`)
  return r ? { actor: { partnerId: r.partner_id, staffId, role: roleOf(r.role) }, active: r.active, companyStopped: r.stopped } : null;
}

const DEFAULTS: EditorGateDeps = { load: loadEditJob, staff: staffNow };

/** Для `result` и `photos`: их читает и страница тура покупателя (ссылка без ключа, ворота `apiOpen` — после подтверждения открыто всем). Запрос С ключом агента
 *  (`?k=`) — это агент, ему нужна сессия кабинета; запрос без ключа — покупатель, его пускают ворота покупателя, как раньше. */
export async function editorGateForKey(req: Request, id: string, deps: EditorGateDeps = DEFAULTS): Promise<Response | null> {
  if (new URL(req.url).searchParams.get("k") === null) return null;
  return editorGate(req, id, deps);
}

/** null — пускать; иначе готовый ответ-отказ. Вызывается сразу после `openTrialId` в каждой ручке агента (`/api/trial/<id>/…`). */
export async function editorGate(req: Request, id: string, deps: EditorGateDeps = DEFAULTS): Promise<Response | null> {
  if (!tryLoginOn()) return null;
  const job = await deps.load(id);
  if (!job || !job.partner_id || !isEditableJob(job)) return null;           // обычное задание /try и закрытые (api, legacy) — не здесь
  const s = await deps.staff(req);
  if (!s) return fail(401, "login_required");
  if (!s.active) return fail(403, "forbidden");
  const may = mayEdit(s.actor, job);
  if (may === "none") return fail(404, "not_found");
  if (may === "forbidden") return fail(403, "forbidden");
  if (s.companyStopped && req.method !== "GET" && req.method !== "HEAD") return fail(403, "company_stopped");
  return null;
}
