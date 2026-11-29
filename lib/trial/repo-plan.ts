// Плоский план Этажей задания (plan.v1 рисовальщика Planwalk) для кнопки «Посмотреть в 3D» на странице итога Э4 (план try-skvoznoy-02, С1; владелец TG 2034).
// Кладёт воркер DEV (`app/api/trial/worker/[id]/plan/route.ts`), отдаёт только владелец по ключу `o` (`app/api/trial/[id]/plan/route.ts`).
// Файл `<id>.plan.json` рядом с превью (`storage.ts`); строки в базе нет: есть файл — есть кнопка. Уходит вместе с результатом (`retention.ts`).

import { promises as fs } from "node:fs";
import { sql } from "drizzle-orm";
import { trialDir } from "@/lib/trial/config";
import { rows } from "@/lib/trial/sql";
import { openPlan, planPath, writePlan } from "@/lib/trial/storage";

export type PlanSaved = { ok: true } | { ok: false; error: "not_found" | "expired" };

/** План от воркера: задание есть и результат жив (иначе 404/410) → файл подменой. Повтор безвреден (тот же файл). */
export async function savePlan(id: string, text: string, dir = trialDir()): Promise<PlanSaved> {
  const [j] = await rows<{ status: string; alive: boolean }>(sql`select status,
      (result_expires_at is null or result_expires_at > now()) as alive from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, error: "not_found" };
  if (j.status === "expired" || !j.alive) return { ok: false, error: "expired" };
  await writePlan(dir, id, text);
  return { ok: true };
}

/** Есть ли план у живого задания (кнопка «Посмотреть в 3D»). */
export async function hasPlan(id: string, dir = trialDir()): Promise<boolean> {
  const full = planPath(dir, id);
  if (!full) return false;
  const st = await fs.lstat(full).catch(() => null);
  return !!st?.isFile();
}

/** План живого задания для владельца; нет задания, надгробие или нет файла — null. */
export async function readPlan(id: string, dir = trialDir()): Promise<{ handle: fs.FileHandle; size: number } | null> {
  const [j] = await rows<{ status: string }>(sql`select status from trial_jobs where id = ${id}`);
  if (!j || j.status === "expired") return null;
  return openPlan(dir, id);
}
