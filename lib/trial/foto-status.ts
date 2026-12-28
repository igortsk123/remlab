// «Готово N из M» по комнатам тура (Z87-n3 шаг 4, директор 28.12): воркер пишет решение по комнатам рядом с заказом на DEV (`render_tour.status_write`), сервис кадров отдаёт его
// ручкой `GET /render/cycles/tour-status` (с внутренним ключом), здесь сервер тура берёт ответ и кладёт в `/api/trial/<id>/photos` → `status`. Папки тура у воркера и сайта РАЗНЫЕ
// машины (сайт — exit-fi, воркер — DEV), общая у воркера и сервиса кадров; строк `trial_photos` на не заказанные комнаты нет, БД не трогаем. Сбой/нет ответа — `null`: страница как раньше.

import { z } from "zod";
import { trialDraftUrl } from "@/lib/trial/config";

const room = z.object({
  room: z.string().min(1).max(40),
  state: z.enum(["ready", "waiting", "refused"]),
  code: z.string().regex(/^[a-z_]{0,40}$/),
  ru: z.string().max(240),
  en: z.string().max(240),
  no_model: z.array(z.string().max(60)).max(8),
});

/** Ответ сервиса кадров: комнат всего с фото или причиной (`total`), с готовым кадром (`ready`), по комнатам — состояние, код и текст причины, предметы без модели. */
export const fotoStatusSchema = z.object({ total: z.number().int().min(0).max(99), ready: z.number().int().min(0).max(99), rooms: z.array(room).max(40) });
export type FotoStatus = z.infer<typeof fotoStatusSchema>;

type Fetcher = (url: string, init: { headers: Record<string, string>; signal: AbortSignal }) => Promise<{ ok: boolean; json: () => Promise<unknown> }>;

/** Статус комнат тура у сервиса кадров; ключа нет, сервис молчит или ответ не по форме — `null`. Пустой статус (нет записи воркера) — тоже `null`. */
export async function tourFotoStatus(id: string, fetcher: Fetcher = fetch as unknown as Fetcher): Promise<FotoStatus | null> {
  const key = process.env.INTERNAL_API_TOKEN;
  if (!key || !/^[A-Za-z0-9_-]{22}$/.test(id)) return null;
  try {
    const r = await fetcher(`${trialDraftUrl()}/render/cycles/tour-status?trial=${id}`, { headers: { "x-internal-token": key }, signal: AbortSignal.timeout(3_000) });
    if (!r.ok) return null;
    const p = fotoStatusSchema.safeParse(await r.json());
    return p.success && p.data.rooms.length > 0 ? p.data : null;
  } catch {
    return null;
  }
}
