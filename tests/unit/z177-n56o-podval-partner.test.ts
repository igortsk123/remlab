import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

import PartnerLayout from "@/app/partner/layout";
import { PODVAL44_CSS } from "@/lib/page/podval44";

// Z177-n56о, вариант B: ≥44 у ссылок подвала только на /partner/*; публичный подвал не тронут.
describe("подвал: ≥44 на телефоне только в партнёрском разделе", () => {
  it("раздел /partner/* подключает стиль: только ≤640 px (max-sm Tailwind = not (min-width:40rem)), ссылки сквозного подвала, высота 44", () => {
    const html = renderToStaticMarkup(createElement(PartnerLayout, null, createElement("main", null, "x")));
    expect(html.startsWith("<style>")).toBe(true);
    expect(html).toContain("<main>x</main>");
    expect(PODVAL44_CSS.startsWith("@media not all and (min-width:40rem){")).toBe(true);
    expect(PODVAL44_CSS).toMatch(/footer\.container a\{display:inline-flex;align-items:center;min-height:44px\}\}$/);
    expect(PODVAL44_CSS).not.toMatch(/font|color|padding|margin/);   // меняется только высота зоны нажатия
  });

  it("публичный подвал не изменён: разметка подвала в app/layout.tsx и подвал /try (TryShell) как были", () => {
    const root = readFileSync("app/layout.tsx", "utf8");
    expect(root).toContain('<a href="/privacy">Политика обработки данных</a> · <a href="/cookies">Cookie</a> · <a href="/terms">Условия</a>');
    expect(root).toContain('<SiteChrome><footer className="container" style={{ paddingTop: 32, paddingBottom: 24 }}>');
    expect(root).not.toMatch(/min-h-11|min-height: ?44|PODVAL/);
    const tryShell = readFileSync("components/trial/TryShell.tsx", "utf8");
    expect(tryShell).toContain("<span><Link href={`/privacy?lang=${lang}`}>{t.privacy}</Link> · <Link href={`/privacy?lang=${lang}`}>{t.contact}</Link></span>");
    expect(tryShell).not.toMatch(/PODVAL|min-h-11/);
  });

  it("стиль подвала 44 — только в lib/page/podval44.ts и layout раздела /partner, не в общих стилях сайта", () => {
    const hits = execFileSync("git", ["grep", "--untracked", "-l", "-e", "PODVAL44_CSS", "-e", "footer.container a{display:inline-flex", "--", "app", "components", "styles", "lib"], { encoding: "utf8" })
      .trim().split("\n").sort();
    expect(hits).toEqual(["app/partner/layout.tsx", "lib/page/podval44.ts"]);
  });
});
