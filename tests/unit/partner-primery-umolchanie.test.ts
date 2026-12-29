import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DEFAULT_LANG, LANGS } from "@/lib/partner-api/primery-koda";

// Z177-n55н (замечание c5 по сборке): на странице /partner/api язык примера по умолчанию один и тот же — cURL — и в «Быстром старте»,
// и в «Примерах кода», и в самой странице целиком; без причины его не менять.
(globalThis as { React?: unknown }).React = React;
const { ApiDocs } = await import("@/components/partner-docs/ApiDocs");
const README = readFileSync(path.join(process.cwd(), "docs/partner-api-v1/README.md"), "utf8");

describe("язык по умолчанию — cURL везде", () => {
  it("в «Примерах кода» первая вкладка и язык по умолчанию — cURL", () => {
    expect(DEFAULT_LANG).toBe("curl");
    expect(LANGS[0]!.id).toBe("curl");
  });

  it("в «Быстром старте» первый пример кода — команда curl", () => {
    const start = README.split(/^## Быстрый старт\s*$/m)[1]!.split(/^## /m)[0]!;
    const first = /```[a-z]*\n([\s\S]*?)```/.exec(start)![1]!;
    expect(first).toMatch(/\bcurl\b/);
  });

  it("страница целиком: выбрана вкладка cURL, остальные языки не выбраны", () => {
    const h = renderToStaticMarkup(createElement(ApiDocs, { primery: { serverNone: false, canCreate: false, keysHref: null } } as never));
    const selected = [...h.matchAll(/role="tab"[^>]*data-selected="true"[^>]*>(?:<[^>]+>)*([^<]+)</g)].map((m) => m[1]);
    expect(selected).toEqual(["cURL"]);
  });
});
