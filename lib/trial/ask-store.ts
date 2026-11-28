// «Спросить площади» (план try-ploshchadi-01): вопрос читателя и ответ человека лежат ФАЙЛАМИ в папке задания `<TRIAL_DIR>/<id>/` — рядом с данными
// страницы, без миграции базы. Папка уходит целиком вместе с результатом (`retention.ts:removeBundles`), сироты — `orphanBundleDirs`.
//   ask.json       — вопрос воркера (`trialAskDoc`): экран и названные комнаты; пишется ОДИН раз (повтор воркера после сбоя — молча «уже есть»);
//   ask-sheet.jpg  — лист для экрана (JPEG ≤ 1100 px);
//   areas.json     — состояние ответа: `sent` (числа ушли в пересборку) или `skipped`; сами числа в файл не пишем — они в пересборке и в результате.
// Имена — закрытый список, путь строится только из id, прошедшего `TOKEN_RE`; симлинк не разыменовывается (как `bundle.ts`).

import { randomBytes } from "node:crypto";
import { constants, promises as fs } from "node:fs";
import path from "node:path";
import { trialAskDoc, type TrialAskDoc } from "@/contracts/trial";
import { bundleDir } from "@/lib/trial/bundle";

const NAMES = new Set(["ask.json", "ask-sheet.jpg", "areas.json"]);
export type AreasState = { state: "sent" | "skipped"; at: string };

async function realDir(dir: string, id: string): Promise<string | null> {
  const d = bundleDir(dir, id);
  if (!d) return null;
  const st = await fs.lstat(d).catch(() => null);
  return st?.isDirectory() ? d : null;
}

async function writeFile(dir: string, id: string, name: string, data: Buffer | string, exclusive: boolean): Promise<boolean> {
  if (!NAMES.has(name)) throw new Error("bad_name");
  const d = bundleDir(dir, id);
  if (!d) throw new Error("bad_job_id");
  await fs.mkdir(d, { recursive: true });
  if (!(await realDir(dir, id))) throw new Error("ask_dir_not_a_directory");
  const target = path.join(d, name);
  if (exclusive && (await fs.lstat(target).catch(() => null))) return false;
  const tmp = path.join(d, `.ask-${randomBytes(6).toString("hex")}.tmp`);
  const h = await fs.open(tmp, constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL | constants.O_NOFOLLOW, 0o640);
  try {
    await h.writeFile(data);
    await h.sync();
  } finally {
    await h.close();
  }
  await fs.rename(tmp, target);
  return true;
}

async function readFile(dir: string, id: string, name: string): Promise<Buffer | null> {
  if (!NAMES.has(name)) return null;
  const d = await realDir(dir, id);
  if (!d) return null;
  let h: fs.FileHandle;
  try {
    h = await fs.open(path.join(d, name), constants.O_RDONLY | constants.O_NOFOLLOW);
  } catch {
    return null;
  }
  try {
    return (await h.stat()).isFile() ? await h.readFile() : null;
  } finally {
    await h.close();
  }
}

/** Принять вопрос воркера. Первый вопрос остаётся (воркер после сбоя шлёт тот же) → false, если уже был. */
export async function putAsk(dir: string, id: string, doc: TrialAskDoc, sheetBase64?: string): Promise<boolean> {
  if (await readFile(dir, id, "ask.json")) return false;
  if (sheetBase64) await writeFile(dir, id, "ask-sheet.jpg", Buffer.from(sheetBase64, "base64"), false);
  return writeFile(dir, id, "ask.json", JSON.stringify(doc), true);
}

/** Вопрос задания; нет файла или он не по контракту — null. `sheet` — есть ли лист для экрана. */
export async function readAsk(dir: string, id: string): Promise<{ doc: TrialAskDoc; sheet: boolean } | null> {
  const raw = await readFile(dir, id, "ask.json");
  if (!raw) return null;
  try {
    const doc = trialAskDoc.safeParse(JSON.parse(raw.toString("utf8")));
    if (!doc.success) return null;
    const sheet = (await readFile(dir, id, "ask-sheet.jpg")) !== null;
    return { doc: doc.data, sheet };
  } catch {
    return null;
  }
}

export const readAskSheet = (dir: string, id: string): Promise<Buffer | null> => readFile(dir, id, "ask-sheet.jpg");

export async function readAreasState(dir: string, id: string): Promise<AreasState["state"] | null> {
  const raw = await readFile(dir, id, "areas.json");
  if (!raw) return null;
  try {
    const s = (JSON.parse(raw.toString("utf8")) as { state?: unknown }).state;
    return s === "sent" || s === "skipped" ? s : null;
  } catch {
    return null;
  }
}

export const writeAreasState = (dir: string, id: string, state: AreasState["state"], now = new Date()): Promise<boolean> =>
  writeFile(dir, id, "areas.json", JSON.stringify({ state, at: now.toISOString() } satisfies AreasState), false);
