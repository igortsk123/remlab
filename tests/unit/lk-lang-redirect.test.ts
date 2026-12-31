import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { homeWithLang, langOfParam, homeOfPartner } from "@/lib/lk/menu-access";
import { homeOf, type ActorLite } from "@/lib/access/roles";

// Z545-s3, находка 2б: агент с /try открывает `/lk/klyuchi?lang=en` — его уводят на /try, и язык не должен теряться.

const A = (role: ActorLite["role"], extra: Partial<ActorLite> = {}): ActorLite => ({ role, staffId: 7, canTry: false, canApi: false, ...extra });

describe("язык при уходе из кабинета на /try", () => {
  it("langOfParam: только ru и en, первое из нескольких, остальное — null", () => {
    expect(langOfParam("en")).toBe("en");
    expect(langOfParam("ru")).toBe("ru");
    expect(langOfParam(["en", "ru"])).toBe("en");
    for (const bad of ["", "EN", "de", "en ", "javascript:1", undefined, null, 5, {}, []]) expect(langOfParam(bad)).toBeNull();
  });

  it("агент с /try: дом /try, с языком — /try?lang=en и /try?lang=ru", () => {
    const home = homeOf(A("agent", { canTry: true }));
    expect(home).toBe("/try");
    expect(homeWithLang(home, "en")).toBe("/try?lang=en");
    expect(homeWithLang(home, "ru")).toBe("/try?lang=ru");
  });

  it("без языка или с мусором — просто /try (ничего чужого в адрес не попадает)", () => {
    expect(homeWithLang("/try")).toBe("/try");
    expect(homeWithLang("/try", "de")).toBe("/try");
    expect(homeWithLang("/try", "en&x=1")).toBe("/try");
    expect(homeWithLang("/try", ["x"])).toBe("/try");
  });

  it("другие дома — как есть, язык не добавляется (кабинет языка не имеет)", () => {
    expect(homeWithLang(homeOf(A("agent")), "en")).toBe("/lk/zadaniya");
    expect(homeWithLang(homeOf(A("accountant")), "en")).toBe(homeOf(A("accountant")));
    expect(homeWithLang(homeOf(A("admin")), "en")).toBe(homeOf(A("admin")));
  });

  it("homeOfPartner не менялся: без языка отдаёт тот же адрес, что и homeOf", () => {
    const p = { staffRole: "agent", staffId: 7, canTry: true, canApi: false, stopped: false } as never;
    expect(homeOfPartner(p)).toBe("/try");
  });

  it("семь страниц кабинета читают ?lang= и отдают его в requireLkPerm", () => {
    for (const f of ["istoriya", "klyuchi", "kompaniya", "limit", "otchet", "podpiska", "zadaniya"]) {
      const src = readFileSync(`app/lk/(kabinet)/${f}/page.tsx`, "utf8");
      expect(src, f).toMatch(/searchParams: Promise<\{ lang\?: string \}>/);
      expect(src, f).toMatch(/const \{ lang \} = await searchParams;/);
      expect(src, f).toMatch(/requireLkPerm\(\[[^\]]*\], \{[^}]*\blang\b[^}]*\}\)/);
    }
  });

  it("«Инструкция» и «Проверка подключения» (вне группы кабинета) тоже несут ?lang= при уходе на /try", () => {
    for (const f of ["dokumentaciya", "api-proverka"]) {
      const src = readFileSync(`app/lk/${f}/page.tsx`, "utf8");
      expect(src, f).toMatch(/lang\?: string \| string\[\]/);
      expect(src, f).toMatch(/redirect\(homeWithLang\(homeOfPartner\(\w+\), \(await searchParams\)\?\.lang\)\)/);
      expect(src, f).not.toMatch(/redirect\(homeOfPartner\(/);
    }
  });
});
