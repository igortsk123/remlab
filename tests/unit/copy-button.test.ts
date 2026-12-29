import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { copyText, execCopy, type DocLike } from "@/lib/clipboard";

// Общая «Копировать» (Z177-n55з, владелец TG 692): буфера нет (стенд, самоподписанный HTTPS) — не молчим, а запасной путь и окно Ctrl+C.
(globalThis as { React?: unknown }).React = React;
const { ManualCopyPanel, CopyButton, MANUAL_HINT } = await import("@/components/base/copy-button/copy-button");
const TEXT = "curl -X POST \"$API/plans\" \\\n  -H \"Authorization: Bearer $KEY\"";
const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

afterEach(() => { vi.unstubAllGlobals(); });

const fakeDoc = (exec: boolean | "throw") => {
  const log: string[] = [];
  const doc: DocLike = {
    body: { appendChild: () => { log.push("append"); } },
    createElement: () => ({
      style: {}, value: "",
      setAttribute: () => undefined, focus: () => { log.push("focus"); }, select: () => { log.push("select"); },
      setSelectionRange: () => { log.push("range"); }, remove: () => { log.push("remove"); },
    }),
    execCommand: (c) => { log.push("exec:" + c); if (exec === "throw") throw new Error("нет"); return exec; },
  };
  return { doc, log };
};

describe("copyText: порядок способов", () => {
  it("буфер есть — пишет в него, запасных путей не трогает", async () => {
    const writeText = vi.fn(async () => undefined);
    const exec = vi.fn(() => true);
    expect(await copyText(TEXT, { clipboard: { writeText }, exec })).toEqual({ ok: true, how: "clipboard" });
    expect(writeText).toHaveBeenCalledWith(TEXT);
    expect(exec).not.toHaveBeenCalled();
  });

  it("navigator.clipboard = undefined (стенд на самоподписанном HTTPS) и копировать нечем — отдаёт текст для окна Ctrl+C", async () => {
    vi.stubGlobal("navigator", { clipboard: undefined });
    const r = await copyText(TEXT);
    expect(r).toEqual({ ok: false, manual: TEXT });
  });

  it("navigator.clipboard = undefined, но execCommand срабатывает — тоже копирует", async () => {
    vi.stubGlobal("navigator", { clipboard: undefined });
    const exec = vi.fn(() => true);
    expect(await copyText(TEXT, { exec })).toEqual({ ok: true, how: "execCommand" });
    expect(exec).toHaveBeenCalledWith(TEXT);
  });

  it("буфер отказал (writeText отклонён) — запасной путь, потом окно", async () => {
    const writeText = vi.fn(async () => { throw new Error("NotAllowedError"); });
    expect(await copyText(TEXT, { clipboard: { writeText }, exec: () => true })).toEqual({ ok: true, how: "execCommand" });
    expect(await copyText(TEXT, { clipboard: { writeText }, exec: () => false })).toEqual({ ok: false, manual: TEXT });
    expect(await copyText(TEXT, { clipboard: { writeText }, exec: () => { throw new Error("нет"); } })).toEqual({ ok: false, manual: TEXT });
  });

  it("без браузера вообще (нет navigator и document) — окно, не падение", async () => {
    vi.stubGlobal("navigator", undefined);
    expect(await copyText(TEXT)).toEqual({ ok: false, manual: TEXT });
  });

  it("execCopy: скрытое поле выделяется, команда copy вызывается, поле убирается; сбой — false и поле всё равно убрано", () => {
    const ok = fakeDoc(true);
    expect(execCopy(TEXT, ok.doc)).toBe(true);
    expect(ok.log).toEqual(["append", "focus", "select", "range", "exec:copy", "remove"]);
    const no = fakeDoc(false);
    expect(execCopy(TEXT, no.doc)).toBe(false);
    expect(no.log.at(-1)).toBe("remove");
    const boom = fakeDoc("throw");
    expect(execCopy(TEXT, boom.doc)).toBe(false);
    expect(boom.log.at(-1)).toBe("remove");
    expect(execCopy(TEXT, undefined)).toBe(false);
  });
});

describe("окно «Скопируйте вручную»", () => {
  it("есть подсказка про Ctrl+C и ⌘+C, текст в поле только для чтения, кнопка закрытия", () => {
    const h = renderToStaticMarkup(createElement(ManualCopyPanel, { text: TEXT, onClose: () => undefined }));
    expect(h).toContain("Скопируйте вручную");
    expect(h).toContain("Ctrl+C");
    expect(h).toContain("⌘+C");
    expect(h).toContain(MANUAL_HINT.slice(0, 20));
    expect(h).toMatch(/<textarea[^>]*readOnly=""/);
    expect(h).toContain("Authorization: Bearer $KEY");
    expect(h).toContain("Закрыть");
    expect(h).toContain('data-testid="kopiya-vruchnuyu"');
  });

  it("без onClose кнопки закрытия нет", () => {
    expect(renderToStaticMarkup(createElement(ManualCopyPanel, { text: "x" }))).not.toContain("Закрыть");
  });

  it("CopyButton по умолчанию — «Копировать», окна нет, пока не было отказа", () => {
    const h = renderToStaticMarkup(createElement(CopyButton, { text: TEXT }));
    expect(h).toContain("Копировать");
    expect(h).not.toContain("Скопируйте вручную");
  });
});

describe("страница /partner/api: свои «Копировать» идут через общий путь", () => {
  for (const f of ["components/partner-docs/CopyCode.tsx", "components/partner-docs/PrimeryKoda.tsx"]) {
    it(f, () => {
      const s = src(f);
      expect(s).not.toContain("navigator.clipboard");               // прямой записи в буфер больше нет
      expect(s).toContain("@/components/base/copy-button/copy-button");
      expect(s).toContain("useCopy(");
      expect(s).toContain("<ManualCopyPanel");
    });
  }
});
