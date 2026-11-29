// Плоский план Этажей задания (plan.v1 рисовальщика Planwalk) для кнопки «Посмотреть в 3D» на странице итога Э4 (план try-skvoznoy-02, С1; владелец TG 2034).
// Кладёт воркер DEV (`app/api/trial/worker/[id]/plan/route.ts`), отдаёт только владелец по ключу `o` (`app/api/trial/[id]/plan/route.ts`).
// Файл `<id>.plan.json` рядом с превью (`storage.ts`); строки в базе нет: есть файл — есть кнопка. Уходит вместе с результатом (`retention.ts`).

import { promises as fs } from "node:fs";
import { sql } from "drizzle-orm";
import { trialDir } from "@/lib/trial/config";
import { rows } from "@/lib/trial/sql";
import { openPlan, planPath, writePlan } from "@/lib/trial/storage";

export type PlanSaved = { ok: true } | { ok: false; error: "not_found" | "expired" };

/** План от воркера: задание есть и результат жив (иначе 404/410) → файл подменой. Повтор безвреден (тот же файл).
 *  С4: план агента (`edited` нет) — и исходный `<id>.plan-orig.json`, и текущий; план с правками окон и дверей владельца — только текущий,
 *  исходный остаётся (у задания, чей план лёг до С4, исходного нет — сперва им становится текущий). */
export async function savePlan(id: string, text: string, dir = trialDir(), edited = false): Promise<PlanSaved> {
  const [j] = await rows<{ status: string; alive: boolean }>(sql`select status,
      (result_expires_at is null or result_expires_at > now()) as alive from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, error: "not_found" };
  if (j.status === "expired" || !j.alive) return { ok: false, error: "expired" };
  if (!edited) await writePlan(dir, id, text, true);
  else if (!(await isFile(planPath(dir, id, true)))) {
    const cur = await readText(dir, id, false);
    if (cur !== null) await writePlan(dir, id, cur, true);
  }
  await writePlan(dir, id, text);
  return { ok: true };
}

const isFile = async (full: string | null): Promise<boolean> => !!full && !!(await fs.lstat(full).catch(() => null))?.isFile();

async function readText(dir: string, id: string, orig: boolean): Promise<string | null> {
  const f = await openPlan(dir, id, orig);
  if (!f) return null;
  try {
    return await f.handle.readFile({ encoding: "utf8" });
  } finally {
    await f.handle.close();
  }
}

/** План агента как прочитан — на него воркер кладёт правки владельца (С4); у задания до С4 — текущий. Нет задания или надгробие — null. */
export async function readOrigPlanText(id: string, dir = trialDir()): Promise<string | null> {
  const [j] = await rows<{ status: string }>(sql`select status from trial_jobs where id = ${id}`);
  if (!j || j.status === "expired") return null;
  return (await readText(dir, id, true)) ?? (await readText(dir, id, false));
}

/** Текущий план (для 3D) текстом — площади комнат для страницы С4 берутся отсюда, чтобы 2D и 3D показывали одно число. */
export const readPlanText = (id: string, dir = trialDir()): Promise<string | null> => readText(dir, id, false);

/** Есть ли план у живого задания (кнопка «Посмотреть в 3D»). */
export async function hasPlan(id: string, dir = trialDir()): Promise<boolean> {
  return isFile(planPath(dir, id));
}

/** План живого задания для владельца; нет задания, надгробие или нет файла — null. */
export async function readPlan(id: string, dir = trialDir()): Promise<{ handle: fs.FileHandle; size: number } | null> {
  const [j] = await rows<{ status: string }>(sql`select status from trial_jobs where id = ${id}`);
  if (!j || j.status === "expired") return null;
  return openPlan(dir, id);
}
