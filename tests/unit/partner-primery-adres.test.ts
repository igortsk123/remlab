import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { API_BASE, API_PATH, SITE_FALLBACK, SITE_HOST, SITE_URL, siteUrl } from "@/lib/partner-api/adres";
import { LANGS, fileText } from "@/lib/partner-api/primery-koda";
import { PRIMERY_TEXT } from "@/lib/partner-api/primery-koda-text";

// Z177-n55н: адрес сайта в примерах кода и в ссылках страницы партнёра — один источник (`lib/partner-api/adres.ts`), второго домена нет.
const read = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");
const hosts = (t: string) => [...t.matchAll(/https?:\/\/([a-z0-9.-]+)/gi)].map((m) => m[1]!.toLowerCase());

describe("один адрес сайта для партнёра", () => {
  it("запасной — основное имя rem-lab.online (ADR-0571); настройка меняет всё сразу, мусор в настройке игнорируется", () => {
    expect(SITE_FALLBACK).toBe("https://rem-lab.online");
    expect(siteUrl(undefined)).toBe(SITE_FALLBACK);
    expect(siteUrl("")).toBe(SITE_FALLBACK);
    expect(siteUrl("javascript:alert(1)")).toBe(SITE_FALLBACK);
    expect(siteUrl("https://evil.example/путь?x=1")).toBe(SITE_FALLBACK);
    expect(siteUrl(" https://stend.example:8443/ ")).toBe("https://stend.example:8443");
    expect(API_BASE).toBe(SITE_URL + API_PATH);
    expect(SITE_HOST).toBe(SITE_URL.replace(/^https?:\/\//, ""));
  });

  it("в примерах кода (все пять языков) нет второго домена: только адрес API из общей константы", () => {
    for (const l of LANGS) {
      const t = fileText(l.id);
      expect(t, l.id).toContain(API_BASE);
      expect(new Set(hosts(t)), l.id).toEqual(new Set([SITE_HOST]));
      expect(t, l.id).not.toContain("remont-lab.online");   // зеркало «позже уберётся» (ADR-0571): в примерах его нет
    }
    expect(Object.keys(PRIMERY_TEXT).sort()).toEqual(LANGS.map((l) => l.id).sort());
  });

  it("исходники страницы не держат адрес в тексте: примеры и ссылка «без входа» берут его из adres.ts", () => {
    const txt = read("lib/partner-api/primery-koda-text.ts");
    expect(txt).not.toMatch(/https?:\/\/[a-z0-9.-]*lab\.online/i);
    expect(read("components/partner-docs/ApiDocs.tsx")).not.toMatch(/>\s*(rem|remont)-lab\.online/);
  });

  it("инструкция и primer.mjs называют тот же адрес API, что и примеры (пока настройка не задана)", () => {
    if (SITE_URL !== SITE_FALLBACK) return;
    for (const f of ["docs/partner-api-v1/README.md", "docs/partner-api-v1/primer.mjs"]) {
      const addrs = [...read(f).matchAll(/https?:\/\/[a-z0-9.-]+\/api\/partner\/v1/gi)].map((m) => m[0]);
      expect(addrs.length, f).toBeGreaterThan(0);
      for (const a of addrs) expect(a, f).toBe(API_BASE);
    }
  });
});
