import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

// Правка владельца 7 (TG 5225/5762, Z143): кнопка «Войти в кабинет» видна в шапке сайта на /try (ПК — в верхней строке, телефон — первым пунктом ряда ниже).
// Шапку рисует корневой layout через SiteChrome → SiteHeader; кабинет (/lk, /admin) и «Документация API» — со своим каркасом, там сквозной шапки нет.
let pathname = "/try";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("@/components/ZoomControl", () => ({ ZoomControl: () => null }));
vi.mock("@/components/LabBadge", () => ({ LabBadge: () => null }));

import { SiteChrome, hasOwnChrome } from "@/components/SiteChrome";
import { SiteHeader } from "@/components/SiteHeader";

const render = (path: string): string => {
  pathname = path;
  return renderToStaticMarkup(createElement(SiteChrome, null, createElement(SiteHeader)));
};
const links = (html: string) => [...html.matchAll(/<a [^>]*href="\/lk\/vhod"[^>]*>(.*?)<\/a>/g)].map((m) => ({ tag: m[0], text: (m[1] ?? "").replace(/<[^>]*>/g, "").trim() }));

describe("кнопка «Войти в кабинет» в шапке сайта", () => {
  for (const path of ["/try", "/try/abc123", "/try/later", "/", "/lab", "/calc"]) {
    it(`${path}: две кнопки на /lk/vhod — для ПК (md и шире) и для телефона (до md)`, () => {
      const l = links(render(path));
      expect(l.map((x) => x.text)).toEqual(["Войти в кабинет", "Войти в кабинет"]);
      const pk = l.filter((x) => /\bhidden\b/.test(x.tag) && /\bmd:inline-flex\b/.test(x.tag));
      const tel = l.filter((x) => /\bmd:hidden\b/.test(x.tag) && /\binline-flex\b/.test(x.tag));
      expect(pk.length, "нет кнопки для ПК (hidden md:inline-flex)").toBe(1);
      expect(tel.length, "нет кнопки для телефона (inline-flex md:hidden)").toBe(1);
    });
  }

  it("на телефоне кнопка — первая в ряду разделов (видна без прокрутки), высота касания не меньше 44 px", () => {
    const html = render("/try");
    const nav = html.slice(html.indexOf('aria-label="Разделы сайта"'));
    expect(nav.indexOf('href="/lk/vhod"')).toBeGreaterThan(-1);
    expect(nav.indexOf('href="/lk/vhod"')).toBeLessThan(nav.indexOf('href="/calc"'));
    expect(links(html).find((x) => /md:hidden/.test(x.tag))!.tag).toMatch(/min-h-11/);
  });

  for (const path of ["/lk", "/lk/zadaniya", "/admin", "/admin/vhod", "/partner/api"]) {
    it(`${path}: сквозной шапки нет (своя шапка кабинета/документации)`, () => {
      expect(links(render(path))).toEqual([]);
    });
  }

  it("кабинет — единственное исключение: /try и сайт не считаются «своим каркасом»", () => {
    for (const p of ["/try", "/try/later", "/", "/lab", "/lkx", "/administrator"]) expect(hasOwnChrome(p), p).toBe(false);
  });

  it("корневой layout рисует шапку (иначе кнопки нет нигде), а layout /try её не прячет", () => {
    const root = readFileSync("app/layout.tsx", "utf8");
    expect(root).toMatch(/<SiteChrome>\s*<SiteHeader\s*\/>\s*<\/SiteChrome>/);
    const tryLayout = readFileSync("app/try/layout.tsx", "utf8");
    expect(tryLayout).not.toMatch(/SiteHeader|SiteChrome|display:\s*none/);
    expect(readFileSync("styles/try-dizajn.css", "utf8")).not.toMatch(/\.site-header[^{]*\{[^}]*display:\s*none/);
  });
});
