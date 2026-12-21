// Фото с iPhone (HEIC/HEIF, Z106, TG 3971): при приёме переводим в JPEG одним местом — `receiveUpload` (`lib/trial/upload.ts`);
// дальше всё как у JPEG (воркер, тур, превью) — формат HEIC дальше приёма не доходит. Перевод — `heic-convert` (чистый JS, декодер HEVC
// внутри: libvips из `sharp` читает из HEIF только AVIF). Файл целиком в памяти: лимит приёма 15 МБ.

import { promises as fs } from "node:fs";
import convert from "heic-convert";

/** Бренды ISO BMFF, под которыми iPhone и другие камеры пишут HEIC/HEIF (HEVC). `avif`/`avis` сюда не входят — у них своя дорога. */
const HEIC_BRANDS = new Set(["heic", "heix", "hevc", "hevx", "heim", "heis", "hevm", "hevs"]);
/** Общие бренды: HEIC под ними — только если среди совместимых есть бренд HEVC и нет AVIF. */
const GENERIC_BRANDS = new Set(["mif1", "msf1"]);
/** Сколько первых байт нужно на разбор `ftyp` (коробка типа файла короткая; длиннее — не наш случай). */
export const HEIC_HEAD_BYTES = 64;

/** Это HEIC/HEIF по `ftyp`? `head` — первые байты файла (нужно ≥ 12). Тип от клиента (mime, расширение) не слушаем. */
export function isHeic(head: Buffer): boolean {
  if (head.length < 12 || head.subarray(4, 8).toString("latin1") !== "ftyp") return false;
  const major = head.subarray(8, 12).toString("latin1");
  if (HEIC_BRANDS.has(major)) return true;
  if (!GENERIC_BRANDS.has(major)) return false;
  const size = Math.min(head.readUInt32BE(0) || head.length, head.length);
  const compat: string[] = [];
  for (let at = 16; at + 4 <= size; at += 4) compat.push(head.subarray(at, at + 4).toString("latin1"));
  if (compat.some((b) => b === "avif" || b === "avis")) return false;
  return compat.some((b) => HEIC_BRANDS.has(b));
}

export class HeicUnreadable extends Error {
  constructor() { super("heic_unreadable"); }
}

const JPEG_QUALITY = 0.92;

/** HEIC → JPEG (поворот камеры `irot` декодер применяет сам). Не читается/пусто — `HeicUnreadable`. */
export async function heicToJpeg(data: Buffer): Promise<Buffer> {
  try {
    const out = await convert({ buffer: data, format: "JPEG", quality: JPEG_QUALITY });
    const jpg = Buffer.from(out);
    if (jpg.length < 3 || jpg[0] !== 0xff || jpg[1] !== 0xd8 || jpg[2] !== 0xff) throw new HeicUnreadable();
    return jpg;
  } catch {
    throw new HeicUnreadable();
  }
}

/** Первые байты файла на диске (для `isHeic`). */
export async function readHead(file: string, n = HEIC_HEAD_BYTES): Promise<Buffer> {
  const h = await fs.open(file, "r");
  try {
    const buf = Buffer.alloc(n);
    const { bytesRead } = await h.read(buf, 0, n, 0);
    return buf.subarray(0, bytesRead);
  } finally {
    await h.close();
  }
}
