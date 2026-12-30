// ОДНО копирование текста в буфер для всех кнопок «Копировать» (Z177-n81, владелец TG 692): три шага, ошибка не глотается молча.
//  1) `navigator.clipboard.writeText` — только на защищённой странице (`isSecureContext`): https с настоящим сертификатом, localhost;
//  2) иначе `document.execCommand('copy')` через временное поле (textarea, только чтение, выделить, снять) — работает и на тест-сайте с самоподписанным сертификатом;
//  3) не вышло — вызывающий показывает ссылку в поле, уже выделенном целиком (`components/ui/ManualCopy.tsx`): «Нажмите Ctrl+C (на телефоне — удерживайте)».
// Все зависимости подменяются (тест без браузера): `clipboard`, `secure`, `doc`.

export type CopyHow = "clipboard" | "exec";
export type CopyOutcome = { ok: true; how: CopyHow } | { ok: false };

/** Что нужно от поля-временщика (подмножество HTMLTextAreaElement). */
export type FieldLike = {
  value: string;
  readOnly: boolean;
  style: Record<string, string> | CSSStyleDeclaration;
  setAttribute(name: string, value: string): void;
  focus(opts?: { preventScroll?: boolean }): void;
  select(): void;
  setSelectionRange(a: number, b: number): void;
};
/** Что нужно от документа (подмножество Document). */
export type DocLike = {
  createElement(tag: "textarea"): FieldLike;
  body: { appendChild(n: never): unknown; removeChild(n: never): unknown };
  execCommand(cmd: string): boolean;
  activeElement?: { focus?: () => void } | null;
};
export type CopyDeps = {
  clipboard?: { writeText(t: string): Promise<void> } | null;
  /** `window.isSecureContext`; по умолчанию — из окна, а вне браузера — false. */
  secure?: boolean;
  doc?: DocLike | null;
};

/** Шаг 2: копирование через временное поле. true — браузер сказал «скопировано». Любой сбой — false, документ приводим в прежний вид. */
export function execCopy(text: string, doc: DocLike | null | undefined = typeof document !== "undefined" ? (document as unknown as DocLike) : null): boolean {
  if (!doc) return false;
  const prev = doc.activeElement ?? null;
  let field: FieldLike | null = null;
  try {
    field = doc.createElement("textarea");
    field.value = text;
    field.readOnly = true;
    field.setAttribute("readonly", "");
    field.setAttribute("aria-hidden", "true");
    Object.assign(field.style as Record<string, string>, { position: "fixed", top: "0", left: "0", width: "1px", height: "1px", opacity: "0", fontSize: "16px", pointerEvents: "none" });   // 16 px — iOS не приближает страницу
    doc.body.appendChild(field as never);
    field.focus({ preventScroll: true });
    field.select();
    field.setSelectionRange(0, text.length);                                     // iOS: select() не выделяет без диапазона
    return doc.execCommand("copy") === true;
  } catch {
    return false;
  } finally {
    try { if (field) doc.body.removeChild(field as never); } catch { /* поля уже нет */ }
    try { prev?.focus?.(); } catch { /* фокус вернуть некуда */ }
  }
}

/** Скопировать `text`: защищённая страница — буфер браузера; иначе (или буфер отказал) — через временное поле. `{ ok: false }` — вызывающий обязан показать ссылку вручную. */
export async function copyText(text: string, deps: CopyDeps = {}): Promise<CopyOutcome> {
  const secure = deps.secure ?? (typeof window !== "undefined" ? window.isSecureContext === true : false);
  const clipboard = deps.clipboard === undefined ? (typeof navigator !== "undefined" ? navigator.clipboard : null) : deps.clipboard;
  if (secure && clipboard && typeof clipboard.writeText === "function") {
    try {
      await clipboard.writeText(text);
      return { ok: true, how: "clipboard" };
    } catch { /* отказ (нет разрешения, страница не в фокусе) — пробуем временное поле */ }
  }
  if (execCopy(text, deps.doc)) return { ok: true, how: "exec" };
  return { ok: false };
}

/** Подпись запасного окна (шаг 3): одна на все кнопки. */
export const MANUAL_HINT = "Нажмите Ctrl+C (на телефоне — удерживайте)";
