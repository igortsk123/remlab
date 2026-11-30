// Чертёж агента во вкладке тура «План квартиры» (T-20261112-52; владелец TG 855, 1000, 1002): `/try/<id>/tour/source` — превью WEBP
// (вырезы листа по этажам, `tools/floorplan/source_preview.py`), `/try/<id>/tour/source/file` — исходный файл («Открыть файл»).
// Видит ТОЛЬКО агент по своей ссылке: ключ `?k=` в адресе (`buyer-gate.ts:agentOnly`); cookie-пропуск и подтверждение не открывают.
// Без ключа — 404, как будто файла нет (покупатель не узнаёт, что он был); файл снят по сроку — 410.

import { Readable } from "node:stream";
import { agentOnly, type TourGate } from "@/lib/trial/buyer-gate";
import { TRIAL_HEADERS, trialDir } from "@/lib/trial/config";
import type { SourceRow } from "@/lib/trial/repo-source";
import { openInput, openPreview } from "@/lib/trial/storage";

export type SourceKind = "source" | "sourceFile";
export type SourceDeps = { gate?: TourGate; source?: (id: string) => Promise<SourceRow | undefined>; dir?: string };

const plain = (status: number, body: string): Response => new Response(body, { status, headers: {
  ...TRIAL_HEADERS, "Content-Type": "text/plain; charset=utf-8", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow" } });

/** Тип из базы → заголовок; только известные (тип при загрузке определён по байтам, `storage.ts:sniffMime`). */
const MIMES = new Set(["image/jpeg", "image/png", "image/webp", "image/avif", "application/pdf"]);

export async function sourceResponse(id: string, kind: SourceKind, deps: SourceDeps): Promise<Response> {
  if (!deps.source || !(await agentOnly(deps.gate, id))) return plain(404, "not found");
  const row = await deps.source(id);
  if (!row) return plain(404, "not found");
  return serveSource(row, kind, deps.dir ?? trialDir());
}

/** Отдать превью или исходный файл задания — ПОСЛЕ проверки доступа вызывающим (агент — `sourceResponse`, владелец — `ownerSheetResponse`). */
export async function serveSource(row: SourceRow, kind: SourceKind, dir: string): Promise<Response> {
  const preview = kind === "source";
  if (preview ? !row.preview : !row.input && !row.inputGone) return plain(404, "not found");
  if (!preview && (row.inputGone || !MIMES.has(row.mime))) return plain(410, "deleted");
  const f = preview ? await openPreview(dir, row.preview) : await openInput(dir, row.input);
  if (!f) return plain(410, "deleted");
  const body = Readable.toWeb(f.handle.createReadStream()) as unknown as ReadableStream<Uint8Array>;
  return new Response(body, { headers: {
    ...TRIAL_HEADERS,
    "Content-Type": preview ? "image/webp" : row.mime,
    "Content-Length": String(f.size),
    "Content-Disposition": "inline",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
    // файл чужой: в песочнице, без доступа к адресу сайта; PDF — только `sandbox` (бриф T-52; просмотрщику браузера прочее не нужно),
    // картинке — ещё и никаких загрузок, кроме самой картинки
    "Content-Security-Policy": !preview && row.mime === "application/pdf" ? "sandbox"
      : "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
  } });
}

/** Лист с номерами комнат на Э2 загрузившего (ключ `k` проверен вызывающим; T-nomera-komnat): ТОЛЬКО исходная картинка — на её пикселях читатель
 *  ставил точки подписей (сетка 0–1000 = `sheet.png`, `pipeline.prepare` без поворота и обрезки). PDF, снятый по сроку файл — 404, без превью:
 *  превью другой формы (вырезы по этажам), кружки на нём съехали бы — страница карточку листа просто не рисует. */
export async function inputSheetResponse(row: SourceRow | undefined, dir = trialDir()): Promise<Response> {
  if (!row || !row.input || row.inputGone || !row.mime.startsWith("image/") || !MIMES.has(row.mime)) return plain(404, "not found");
  return serveSource(row, "sourceFile", dir);
}

/** Лист для страницы итога владельца (Э4, ключ `o` проверен вызывающим; ADR-0418): исходный файл, если это картинка и он ещё не снят по сроку,
 *  иначе превью WEBP (у PDF и после срока файла). Ничего нет — 404. */
export async function ownerSheetResponse(row: SourceRow | undefined, dir = trialDir()): Promise<Response> {
  if (!row) return plain(404, "not found");
  if (row.input && !row.inputGone && row.mime.startsWith("image/") && MIMES.has(row.mime)) {
    const r = await serveSource(row, "sourceFile", dir);
    if (r.ok || !row.preview) return r;                                  // файла на диске нет — превью, если есть
  }
  if (row.preview) return serveSource(row, "source", dir);
  return plain(404, "not found");
}
