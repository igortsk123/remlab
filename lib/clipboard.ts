// Копирование в буфер обмена с запасными путями (Z177-n55з, владелец TG 692): на стенде (самоподписанный HTTPS, http) `navigator.clipboard`
// недоступен — кнопка «Копировать» не должна молчать. Порядок: 1) `navigator.clipboard.writeText`; 2) старый путь `document.execCommand("copy")`
// через скрытое поле; 3) иначе — отдать текст, чтобы показать окно «Скопируйте вручную» (Ctrl+C). Всё подменяется в `deps` для тестов.

export type CopyResult = { ok: true; how: "clipboard" | "execCommand" } | { ok: false; manual: string };

export type CopyDeps = {
  /** `null` — буфера нет; не задано — взять `navigator.clipboard`. */
  clipboard?: { writeText: (t: string) => Promise<void> } | null;
  /** Старый способ; не задано — `execCopy(document)`. */
  exec?: (text: string) => boolean;
};

type FakeNode = { style: Record<string, string>; value: string; setAttribute: (k: string, v: string) => void; focus: () => void; select: () => void; setSelectionRange: (a: number, b: number) => void; remove: () => void };
export type DocLike = {
  body: { appendChild: (n: never) => unknown };
  createElement: (tag: string) => FakeNode;
  execCommand: (cmd: string) => boolean;
};

/** Копирование через скрытое выделенное поле. Без документа (сервер) или при отказе — `false`. */
export function execCopy(text: string, doc: DocLike | undefined = typeof document === "undefined" ? undefined : (document as unknown as DocLike)): boolean {
  if (!doc) return false;
  const ta = doc.createElement("textarea");
  try {
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.setAttribute("aria-hidden", "true");
    Object.assign(ta.style, { position: "fixed", top: "0", left: "-9999px", opacity: "0" });
    doc.body.appendChild(ta as never);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, text.length);
    return doc.execCommand("copy") === true;
  } catch {
    return false;
  } finally {
    try { ta.remove(); } catch { /* уже убрано */ }
  }
}

export async function copyText(text: string, deps: CopyDeps = {}): Promise<CopyResult> {
  const clipboard = deps.clipboard !== undefined ? deps.clipboard : typeof navigator === "undefined" ? null : (navigator.clipboard ?? null);
  if (clipboard) {
    try {
      await clipboard.writeText(text);
      return { ok: true, how: "clipboard" };
    } catch { /* отказ браузера — пробуем запасной путь */ }
  }
  const exec = deps.exec ?? ((t: string) => execCopy(t));
  let done = false;
  try { done = exec(text); } catch { done = false; }
  return done ? { ok: true, how: "execCommand" } : { ok: false, manual: text };
}
