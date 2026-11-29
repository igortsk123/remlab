// Картинка улучшенного листа /try С3 (`<id>.uluchsh.webp`) на томе рядом с файлом задания — как превью чертежа (`storage.ts`, 033).
// В базе — только имя (CHECK `db/init/051-trial-uluchshatel.sql`); путь собирается здесь и только из имени, прошедшего ту же проверку.
// Отдаётся ТОЛЬКО владельцу по ключу `?o=` (`app/api/trial/[id]/uluchsh/image`); уходит вместе с результатом (`retention.ts`). SVG сюда не попадает.

import { constants, promises as fs } from "node:fs";
import path from "node:path";

export const ULUCHSH_NAME_RE = /^[A-Za-z0-9_-]{22}\.uluchsh\.webp$/;
export const uluchshName = (id: string) => `${id}.uluchsh.webp`;

/** Полный путь по имени из базы; кривое имя — null. */
export function uluchshPath(dir: string, name: string | null): string | null {
  if (!name || !ULUCHSH_NAME_RE.test(name)) return null;
  const base = path.resolve(dir);
  const full = path.resolve(base, name);
  return path.dirname(full) === base ? full : null;
}

/** Записать подменой (читатель не видит половину файла). → имя для базы. */
export async function writeUluchsh(dir: string, id: string, data: Buffer): Promise<string> {
  const name = uluchshName(id);
  const full = uluchshPath(dir, name);
  if (!full) throw new Error("bad uluchsh name");
  await fs.mkdir(path.dirname(full), { recursive: true });
  const tmp = `${full}.${process.pid}.part`;
  await fs.writeFile(tmp, data, { mode: 0o600 });
  await fs.rename(tmp, full);
  return name;
}

/** Открыть на чтение: только обычный файл, симлинк не разыменовываем (O_NOFOLLOW) — то же правило, что `storage.ts:openRegular`. */
export async function openUluchsh(dir: string, name: string | null): Promise<{ handle: fs.FileHandle; size: number } | null> {
  const full = uluchshPath(dir, name);
  if (!full) return null;
  let handle: fs.FileHandle;
  try {
    handle = await fs.open(full, constants.O_RDONLY | constants.O_NOFOLLOW);
  } catch {
    return null;
  }
  const st = await handle.stat();
  if (!st.isFile()) {
    await handle.close();
    return null;
  }
  return { handle, size: st.size };
}
