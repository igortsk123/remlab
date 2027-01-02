import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { NEXT_MAX, safeNext } from "@/lib/lk/next";

// Z177 зона Б, Б0: адрес возврата после входа (`/lk/vhod?next=…`). Пускаем только свой путь из белого списка; всё остальное — «домой».

describe("safeNext: свои пути пускаем", () => {
  it.each([
    ["/try", "/try"],
    ["/try/", "/try/"],
    ["/try/abc123/open", "/try/abc123/open"],
    ["/try/abc123/open?x=1", "/try/abc123/open?x=1"],
    ["/lk/zadaniya", "/lk/zadaniya"],
    ["/lk/limit?page=2", "/lk/limit?page=2"],
    ["  /try  ", "/try"],
    ["/try#frag", "/try"],   // якорь отбрасываем
  ])("%s → %s", (raw, want) => expect(safeNext(raw)).toBe(want));
});

describe("safeNext: чужое и опасное — null", () => {
  it.each([
    ["чужой домен", "https://evil.example/try"],
    ["без слэша", "try"],
    ["двойной слэш", "//evil.example/try"],
    ["слэш-обратный слэш", "/\\evil.example"],
    ["обратный слэш", "/try\\..\\admin"],
    ["javascript", "javascript:alert(1)"],
    ["data", "data:text/html,x"],
    ["пусто", ""],
    ["пробелы", "   "],
    ["перевод строки", "/try\n/admin"],
    ["табуляция", "/try\t/x"],
    ["нулевой знак", "/try\u0000"],
    ["выход за каталог", "/try/../admin/partners"],
    ["закодированный выход", "/try/%2e%2e/admin"],
    ["закодированный слэш", "/try%2f..%2fadmin"],
    ["закодированный обратный", "/try%5cevil"],
    ["админка", "/admin/partners"],
    ["сам вход (петля)", "/lk/vhod"],
    ["сам вход с запросом", "/lk/vhod?next=/try"],
    ["выход (петля)", "/lk/exit"],
    ["корень", "/"],
    ["api", "/api/lk/keys"],
    ["похожее на try", "/tryout"],
    ["похожее на lk", "/lkx/zadaniya"],
    ["слишком длинный", "/try?" + "a".repeat(NEXT_MAX)],
  ])("%s", (_name, raw) => expect(safeNext(raw)).toBeNull());

  it("не строка — null", () => {
    for (const v of [undefined, null, 5, {}, ["/try"]]) expect(safeNext(v)).toBeNull();
  });
});

describe("проводка next: страница входа → форма → ручка", () => {
  const src = (p: string) => readFileSync(p, "utf8");
  it("страница входа читает next только через safeNext и отдаёт форме; «Админ» next не читает", () => {
    const page = src("app/lk/vhod/page.tsx");
    expect(page).toContain("safeNext(");
    expect(page).toContain("next={next}");
    expect(src("app/admin/vhod/page.tsx")).not.toContain("safeNext");
  });
  it("форма шлёт next только на вход партнёра, не на «Админ»", () => {
    const form = src("components/lk/LoginForm.tsx");   // Z4044: запрос проверки кода — `verifyCodeFlow` в форме
    expect(form).toMatch(/\/api\/lk\/login\/verify", \{[^}]*\.\.\.\(o\.next \? \{ next: o\.next \} : \{\}\)/);
    expect(form).not.toMatch(/\/admin\/enter", \{[^}]*next/);
  });
  it("ручка отвечает safeNext(тело.next) или «домой», и «Админ» всегда на /admin/partners", () => {
    const route = src("app/api/lk/login/verify/route.ts");
    expect(route).toContain('safeNext(b?.next) ?? "/lk/limit"');
    expect(route).toContain('next: "/admin/partners"');
  });
});
