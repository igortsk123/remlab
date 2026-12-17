// Чтение файлов случая «Планировка некорректна» с тома заданий для служебной страницы (Z44 К14). `plan_path` и `zhurnal_dir` в записи — от папки
// задания (`<том>/<job_id>/`), `foto.path` — имя файла листа в корне тома; настоящий путь (после симлинков) обязан лежать внутри своей папки.

import { promises as fs } from "node:fs";
import path from "node:path";
import type { NekorrektnaDorabotka } from "@/contracts/trial-nekorrektna";
import { bundleDir } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { ramkiOf, zhurnalKratko, type Ramka, type ZhurnalKratko } from "@/lib/trial/nekorrektnye-view";
import { inputPath, sniffMime } from "@/lib/trial/storage";

const PLAN_MAX = 16 * 1024 * 1024;
const SMALL_MAX = 2 * 1024 * 1024;
const FOTO_MAX = 20 * 1024 * 1024;

/** Настоящий путь `p` (абсолютный или от `base`) внутри папки `base` или null (чужая папка, нет файла, симлинк наружу). */
export async function insideDir(p: string | null | undefined, base: string | null): Promise<string | null> {
  if (!p || !base || p.includes("\0")) return null;
  try {
    const root = await fs.realpath(base);
    const real = await fs.realpath(path.resolve(root, p));
    return real.startsWith(root + path.sep) ? real : null;
  } catch {
    return null;
  }
}

async function readSmall(p: string | null | undefined, base: string | null, max: number): Promise<Buffer | null> {
  const real = await insideDir(p, base);
  if (!real) return null;
  const st = await fs.stat(real).catch(() => null);
  if (!st?.isFile() || st.size > max) return null;
  return fs.readFile(real).catch(() => null);
}

const jobBase = (jobId: string, dir = trialDir()): string | null => bundleDir(dir, jobId);

/** Текст плана версии (`plan_path` от папки задания) или null. */
export async function readPlanText(jobId: string, planPath: string | null, dir?: string): Promise<string | null> {
  return (await readSmall(planPath, jobBase(jobId, dir), PLAN_MAX))?.toString("utf8") ?? null;
}

/** Лист-фото для `<img>`: байты и тип по первым байтам (PDF и неизвестное не отдаём); `name` — `foto.path` записи. */
export async function readFoto(name: string | null, dir = trialDir()): Promise<{ bytes: Buffer; type: string } | null> {
  const full = inputPath(dir, name);
  const b = full ? await readSmall(full, dir, FOTO_MAX) : null;
  const type = b ? sniffMime(b.subarray(0, 16)) : null;
  return b && type && type !== "application/pdf" ? { bytes: b, type } : null;
}

const json = (b: Buffer | null): unknown => {
  if (!b) return null;
  try { return JSON.parse(b.toString("utf8")); } catch { return null; }
};

export type DorabotkaShow = { nomer: number; sostoyanie: string; resultVersion: number | null; ramki: Ramka[]; zhurnal: ZhurnalKratko | null; zhurnalNet: boolean };

/** Правка для показа: рамки (из записи, а если там пусто — из `03-ramki.json` журнала), итог и причина (`08-meta.json`), отчёт слияния. */
export async function dorabotkaShow(jobId: string, d: NekorrektnaDorabotka, dir?: string): Promise<DorabotkaShow> {
  const base = jobBase(jobId, dir);
  const zd = d.zhurnal_dir;
  const part = async (name: string) => (zd ? readSmall(path.join(zd, name), base, SMALL_MAX) : null);
  const [meta, otchet, ramkiFile] = await Promise.all([part("08-meta.json"), part("07-otchet-sliyaniya.json"), part("03-ramki.json")]);
  const net = !meta && !otchet;
  let ramki = ramkiOf(d.oblasti);
  if (!ramki.length) ramki = ramkiOf(json(ramkiFile));
  return { nomer: d.nomer, sostoyanie: d.sostoyanie, resultVersion: d.result_version, ramki, zhurnal: net ? null : zhurnalKratko(json(meta), json(otchet)), zhurnalNet: net };
}
