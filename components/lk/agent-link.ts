// «Ссылка» в списке загрузок (владелец TG 6004): по клику админ получает ссылку агента с ключом и она сразу лежит в буфере обмена — чтобы увидеть то, что видит агент.
// Ключ в список и в HTML не попадает: ссылка приходит отдельным запросом по клику (`POST /api/admin/uploads/{id}/link`, только админ, показ пишется в журнал),
// а в буфер уходит, минуя состояние страницы. Safari разрешает запись в буфер только в самом клике: поэтому в буфер кладём обещание ссылки, а не готовый текст.

import { copyText, type CopyDeps } from "@/lib/ui/copy-text";

/** `manual` — ссылка для окна «Скопируйте вручную» (Z177-n47 ч.6): буфер обмена отказал, а ссылку сервер дал. Странице — только пока окно открыто. */
export type CopyResult = { ok: true } | { ok: false; message: string; manual?: string };

export const MANUAL_TEXT = "Браузер не дал записать в буфер обмена — скопируйте ссылку вручную.";

const FAIL: Record<number, string> = {
  409: "Ключ этого задания не сохранялся — ссылки с ключом нет.",
  410: "Срок тура вышел — ссылки больше нет.",
  503: "Показать ссылку сейчас нельзя: на нашей стороне не включена защита ссылок. Напишите нам.",
  404: "Задание не найдено или вход в «Админ» закончился.",
};

type Deps = {
  fetchFn?: typeof fetch;
  clipboard?: Pick<Clipboard, "writeText"> & Partial<Pick<Clipboard, "write">>;
  makeItem?: (p: Promise<Blob>) => ClipboardItem;
  /** Общее копирование (`lib/ui/copy-text.ts`): запасной шаг через временное поле, когда буфера нет или он отказал. Тесту — подмена. */
  fallback?: CopyDeps;
};

/** Запросить ссылку агента и скопировать её в буфер. Ничего не возвращает наружу, кроме «получилось» или понятного отказа: сама ссылка в результат не попадает. */
export async function copyAgentLink(id: string, deps: Deps = {}): Promise<CopyResult> {
  const fetchFn = deps.fetchFn ?? fetch;
  const clipboard = deps.clipboard ?? (typeof navigator !== "undefined" ? navigator.clipboard : undefined);
  let status = 0;
  const askLink = async (): Promise<string> => {
    const r = await fetchFn(`/api/admin/uploads/${encodeURIComponent(id)}/link`, { method: "POST", cache: "no-store" });
    status = r.status;
    const j = (await r.json().catch(() => ({}))) as { agentUrl?: string };
    if (!r.ok || !j.agentUrl) throw new Error(String(r.status));
    return j.agentUrl;
  };
  const failOf = (): CopyResult => {
    const known = FAIL[status];
    if (known) return { ok: false, message: known };
    if (status >= 400) return { ok: false, message: "Не удалось получить ссылку. Повторите." };
    return { ok: false, message: "Не удалось скопировать ссылку. Повторите." };
  };
  if (!clipboard) {                                                               // небезопасный адрес (http, чужой сертификат без исключения): буфера нет вовсе
    try {
      const url = await askLink();
      return (await copyText(url, deps.fallback)).ok ? { ok: true } : { ok: false, message: MANUAL_TEXT, manual: url };   // временное поле, потом — окно с выделенной ссылкой
    } catch { return failOf(); }
  }
  let linkP: Promise<string> | null = null;
  try {
    const makeItem = deps.makeItem ?? (typeof ClipboardItem !== "undefined" ? (p: Promise<Blob>) => new ClipboardItem({ "text/plain": p }) : undefined);
    if (makeItem && clipboard.write) {
      linkP = askLink();
      await clipboard.write([makeItem(linkP.then((u) => new Blob([u], { type: "text/plain" })))]);
    } else {
      linkP = askLink();
      await clipboard.writeText(await linkP);
    }
    return { ok: true };
  } catch {
    const url = linkP ? await linkP.catch(() => null) : null;                     // ссылку сервер дал, отказал только буфер → временное поле, потом окно с полем
    if (url && (await copyText(url, deps.fallback)).ok) return { ok: true };
    return url ? { ok: false, message: MANUAL_TEXT, manual: url } : failOf();
  }
}
