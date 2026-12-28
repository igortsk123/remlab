// Остановка сотрудника или компании между постановкой пересборки и её взятием воркером (Z177 Д-6, решение директора).
// Единая точка подмены: `access.linkEditAllowed` — заглушка с ИМЕНЕМ и ФОРМОЙ ответа из `kontrakt-A.md` (lib/access/jobs.ts, a1).
// Когда `lib/access/jobs.ts` влит, заменить тело на `import { linkEditAllowed } from "@/lib/access/jobs"` — остальной файл не меняется.

export type LinkEdit = { ok: true } | { ok: false; reason: "legacy" | "company_stopped" | "author_off" };

/** ЗАГЛУШКА (a1 заменит): всё разрешено, пока нет `lib/access`. Объект — чтобы тест мог подменить ответ. */
export const access: { linkEditAllowed: (jobId: string) => Promise<LinkEdit> } = {
  linkEditAllowed: async () => ({ ok: true }),
};

/** Причина, по которой пересборку брать нельзя (`company_stopped`/`author_off`), иначе `null`. `legacy` пересборку НЕ останавливает: старое задание
 *  кабинета правят из сессии, и пересборка уже поставлена ручкой, что права проверила. */
export async function rebuildStopReason(jobId: string): Promise<string | null> {
  const a = await access.linkEditAllowed(jobId);
  return !a.ok && (a.reason === "company_stopped" || a.reason === "author_off") ? a.reason : null;
}
