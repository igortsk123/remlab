import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { copyText, execCopy, MANUAL_HINT, type DocLike, type FieldLike } from "@/lib/ui/copy-text";
import { ManualCopyField } from "@/components/ui/ManualCopy";

(globalThis as { React?: unknown }).React = React;

// Z177-n81 (владелец TG 692): ОДНО копирование для всех кнопок «Копировать», три шага. Браузера (jsdom) в проекте нет — документ и буфер подменяем
// простыми заглушками тех же вызовов (createElement/select/execCommand): проверяется порядок шагов и то, что временное поле убрано.

type Log = string[];
function fakeDoc(o: { exec: boolean | "throw"; log?: Log }): { doc: DocLike; field: FieldLike & { removed: boolean; appended: boolean; selected: boolean; range: [number, number] | null }; log: Log } {
  const log = o.log ?? [];
  const field = { value: "", readOnly: false, style: {} as Record<string, string>, removed: false, appended: false, selected: false, range: null as [number, number] | null,
    setAttribute(n: string, v: string) { log.push(`attr ${n}=${v}`); }, focus() { log.push("focus"); }, select() { this.selected = true; log.push("select"); },
    setSelectionRange(a: number, b: number) { this.range = [a, b]; } };
  const prev = { focus: vi.fn() };
  const doc: DocLike = {
    createElement: () => field,
    body: { appendChild: () => { field.appended = true; log.push("append"); }, removeChild: () => { field.removed = true; log.push("remove"); } } as DocLike["body"],
    execCommand: (cmd: string) => { log.push(`exec ${cmd}`); if (o.exec === "throw") throw new Error("нельзя"); return o.exec; },
    activeElement: prev,
  };
  return { doc, field, log };
}
const URL_T = "https://192.168.0.44:8443/try/AbCdEfGhIjKlMnOpQrStUv/tour";

describe("copyText — три шага", () => {
  it("1) защищённая страница: буфер браузера; временное поле не трогаем", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const { doc, log } = fakeDoc({ exec: true });
    expect(await copyText(URL_T, { secure: true, clipboard: { writeText }, doc })).toEqual({ ok: true, how: "clipboard" });
    expect(writeText).toHaveBeenCalledWith(URL_T);
    expect(log).toEqual([]);
  });

  it("2) страница не защищена (самоподписанный сертификат): буфер даже не пробуем — временное поле: только чтение, выделено, execCommand('copy'), поле убрано", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const { doc, field, log } = fakeDoc({ exec: true });
    expect(await copyText(URL_T, { secure: false, clipboard: { writeText }, doc })).toEqual({ ok: true, how: "exec" });
    expect(writeText).not.toHaveBeenCalled();
    expect(field.value).toBe(URL_T);
    expect(field.readOnly).toBe(true);
    expect(field.selected).toBe(true);
    expect(field.range).toEqual([0, URL_T.length]);
    expect(log).toContain("exec copy");
    expect(log.indexOf("select")).toBeLessThan(log.indexOf("exec copy"));
    expect(field.removed).toBe(true);                                             // документ в прежнем виде
  });

  it("2) защищённая, но буфер отказал (нет разрешения) — тоже временное поле", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("NotAllowedError"));
    const { doc, field } = fakeDoc({ exec: true });
    expect(await copyText("abc", { secure: true, clipboard: { writeText }, doc })).toEqual({ ok: true, how: "exec" });
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(field.removed).toBe(true);
  });

  it("3) оба сбоят — {ok:false} (вызывающий показывает выделенное поле); поле всё равно убрано; исключение execCommand не вылетает", async () => {
    const a = fakeDoc({ exec: false });
    expect(await copyText("abc", { secure: false, clipboard: null, doc: a.doc })).toEqual({ ok: false });
    expect(a.field.removed).toBe(true);
    const b = fakeDoc({ exec: "throw" });
    expect(await copyText("abc", { secure: true, clipboard: { writeText: () => Promise.reject(new Error("x")) }, doc: b.doc })).toEqual({ ok: false });
    expect(b.field.removed).toBe(true);
    expect(await copyText("abc", { secure: false, clipboard: null, doc: null })).toEqual({ ok: false });   // нет документа вовсе
    expect(execCopy("abc", null)).toBe(false);
  });
});

describe("запасное окно (шаг 3)", () => {
  it("поле только для чтения с текстом, подпись «Нажмите Ctrl+C (на телефоне — удерживайте)»; выделяется при показе и при фокусе", () => {
    const html = renderToStaticMarkup(createElement(ManualCopyField, { text: URL_T, label: "Адрес тура" }));
    expect(html).toMatch(/readOnly=""/);
    expect(html).toContain(`value="${URL_T}"`);
    expect(html).toContain("Нажмите Ctrl+C (на телефоне — удерживайте)");
    expect(MANUAL_HINT).toBe("Нажмите Ctrl+C (на телефоне — удерживайте)");
    const src = readFileSync("components/ui/ManualCopy.tsx", "utf8");
    expect(src).toMatch(/el\.select\(\)/);                                        // выделено сразу при показе
    expect(src).toMatch(/onFocus=\{\(e\) => e\.currentTarget\.select\(\)\}/);     // и при нажатии в поле
  });
});

/** Все файлы кода сайта (компоненты, страницы, ручки), где ищем прямые вызовы буфера. */
function walk(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    const p = path.join(dir, n);
    if (statSync(p).isDirectory()) { if (n !== "node_modules" && !n.startsWith(".")) walk(p, out); } else if (/\.(ts|tsx)$/.test(n)) out.push(p);
  }
  return out;
}

describe("страж: ни одна кнопка «Копировать» не зовёт буфер напрямую", () => {
  it("navigator.clipboard — только в общем копировании и в ссылке агента (она кладёт в буфер ОБЕЩАНИЕ ссылки ради Safari)", () => {
    const allowed = new Set(["lib/ui/copy-text.ts", "lib/clipboard.ts", "components/lk/agent-link.ts"]);
    const bad = [...walk("components"), ...walk("app"), ...walk("lib")].filter((f) => !allowed.has(f.split(path.sep).join("/")) && /navigator\.clipboard/.test(readFileSync(f, "utf8")));
    expect(bad).toEqual([]);
  });
  it("кнопки из списка владельца подключены к общему копированию", () => {
    const need: Record<string, RegExp> = {
      "components/ShareButton.tsx": /useCopyText|copyText/,
      "components/flat3d/FlatConfigurator.tsx": /copyText/,
      "components/lk/AccessDialog.tsx": /useCopyText/,
      "components/lk/KeyDialogs.tsx": /useCopyText/,
      "components/lk/PlansView.tsx": /useCopyText/,
      "components/lk/UploadCard.tsx": /copyText|useCopyText/,
      "components/manager/SendRow.tsx": /useCopyText/,
      "components/partner-docs/CopyCode.tsx": /useCopy/,   // у a15 (n55з) общий хук components/base/copy-button — второй путь, см. отчёт Z177-n99з
      "components/trial/TrialStatus.tsx": /useCopyText/,
      "components/lk/UploadsView.tsx": /useCopyText/,
    };
    for (const [f, re] of Object.entries(need)) expect(readFileSync(f, "utf8"), f).toMatch(re);
  });
});
