// Запись об одной правке планировки — что изменилось в задании (план Астры №1027, раздел «Связь с конвейером», задача Z4171).
// Фиксируется ровно то, что нужно кабинету и приёмке: исходная версия данных, новая версия, затронутые комнаты, причина и исполнитель.
// Чистые данные и функции: без базы, сети, времени. Как запись хранится и показывается — другие задачи (№1028 — повтор и устаревшая версия на базе; №1016 — этап в кабинете).
// Кабинет только показывает и отправляет разрешённые команды; размеры, стиль и приём моделей определяют другие направления — здесь их нет.
// Деньги: правка, подтверждение, пересборка, обновление фото и автозамена товара планировку НЕ списывают (поправка владельца TG 2000) — записи об этом здесь нет,
// потому что ни одно поле записи на расчёт не влияет.

import { z } from "zod";
import { trialPageRoomId } from "@/contracts/trial";

/** Причины правки — то, что реально меняет версию данных задания. Порядок — как в списке действий агента. */
export const PLAN_REVISION_REASONS = ["room_edit", "opening_edit", "confirm", "furnish", "photos", "auto_replace"] as const;
export const planRevisionReason = z.enum(PLAN_REVISION_REASONS);
export type PlanRevisionReason = z.infer<typeof planRevisionReason>;

/** Что видит человек: коротко и простыми словами. */
export const PLAN_REVISION_REASON_LABEL: Readonly<Record<PlanRevisionReason, string>> = {
  room_edit: "Изменена комната",
  opening_edit: "Изменены окна или двери",
  confirm: "Планировка подтверждена",
  furnish: "Расставлена мебель",
  photos: "Обновлены фотографии",
  auto_replace: "Товар заменён автоматически",
};

/** Роли сотрудника кабинета (как `AgentRole` в `lib/trial/agent-link.ts`). */
export const planRevisionRole = z.enum(["admin", "accountant", "agent"]);
export type PlanRevisionRole = z.infer<typeof planRevisionRole>;

/** Кто правил: сотрудник компании (номер и роль) или система (замена товара сама, без человека). */
export const planRevisionActor = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("staff"), staffId: z.number().int().positive(), role: planRevisionRole }),
  z.object({ kind: z.literal("system") }),
]);
export type PlanRevisionActor = z.infer<typeof planRevisionActor>;

/** Предел комнат в одной записи (квартира — единицы, но запись не должна расти без границы). */
export const PLAN_REVISION_ROOMS_MAX = 200;

/** Запись о правке. `requestId` — тот же, что у нажатия кнопки: повтор нажатия — та же запись. */
export const planRevision = z.object({
  requestId: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  fromVersion: z.number().int().positive(),
  toVersion: z.number().int().positive(),
  rooms: z.array(trialPageRoomId).min(1).max(PLAN_REVISION_ROOMS_MAX),
  reason: planRevisionReason,
  actor: planRevisionActor,
}).superRefine((r, ctx) => {
  if (r.toVersion <= r.fromVersion) ctx.addIssue({ code: "custom", path: ["toVersion"], message: "new version must be greater than the source one" });
  if (new Set(r.rooms).size !== r.rooms.length) ctx.addIssue({ code: "custom", path: ["rooms"], message: "rooms must be unique" });
  if (r.reason === "auto_replace" && r.actor.kind !== "system") ctx.addIssue({ code: "custom", path: ["actor"], message: "auto replace is made by the system" });
  if (r.reason !== "auto_replace" && r.actor.kind !== "staff") ctx.addIssue({ code: "custom", path: ["actor"], message: "a person makes this change" });
});
export type PlanRevision = z.infer<typeof planRevision>;

/** Запись из любого входа: верная — она, иначе `null` (вызывающий сам решает, что ответить). */
export function parsePlanRevision(x: unknown): PlanRevision | null {
  const r = planRevision.safeParse(x);
  return r.success ? r.data : null;
}

/** Та же правка: тот же `requestId` (повтор нажатия). Второй работы и второй записи из повтора не бывает. */
export function isPlanRevisionRepeat(a: Pick<PlanRevision, "requestId">, b: Pick<PlanRevision, "requestId">): boolean {
  return a.requestId === b.requestId;
}

/** Можно ли положить правку поверх текущей версии задания: только если она сделана именно от неё. Сделана от более старой (устарела) — нельзя, новое не затирать;
 *  от версии, которой ещё нет (больше текущей), — тоже нельзя. */
export function canApplyPlanRevision(currentVersion: number, rev: Pick<PlanRevision, "fromVersion">): boolean {
  return Number.isInteger(currentVersion) && currentVersion > 0 && rev.fromVersion === currentVersion;
}

/** Правка устарела: после неё задание уже ушло вперёд (текущая версия больше исходной). */
export function isPlanRevisionStale(currentVersion: number, rev: Pick<PlanRevision, "fromVersion">): boolean {
  return rev.fromVersion < currentVersion;
}

/** Комнаты, затронутые всеми записями (без повторов, в порядке первого появления). */
export function planRevisionRooms(revs: readonly Pick<PlanRevision, "rooms">[]): string[] {
  const seen = new Set<string>();
  for (const r of revs) for (const room of r.rooms) seen.add(room);
  return [...seen];
}
