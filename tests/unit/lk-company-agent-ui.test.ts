import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z177 зона Б, Б3: «Компания» и «Ключи» умеют агента. Ручки и права — зона А (access-db.test.ts); здесь — что экран зовёт именно их и ничего лишнего не показывает.

const view = readFileSync("components/lk/CompanyView.tsx", "utf8");
const dialogs = readFileSync("components/lk/KeyDialogs.tsx", "utf8");
const keysView = readFileSync("components/lk/KeysView.tsx", "utf8");

describe("«Компания»: агент", () => {
  it("добавление: три роли и два флага агента уходят в /api/lk/staff только для агента", () => {
    expect(view).toContain('(["admin", "accountant", "agent"] as const)');
    expect(view).toContain('...(role === "agent" ? { canTry, canApi } : {})');
    expect(view).toContain("Загружать планировки");
    expect(view).toContain("Работать через API");
  });
  it("строка сотрудника: смена на любую другую роль, флаги, личный ключ (только при API), отзыв постоянного кода", () => {
    expect(view).toContain('filter((r) => r !== s.role)');
    expect(view).toContain("{ canTry: !s.canTry }");
    expect(view).toContain("{ canApi: !s.canApi }");
    expect(view).toMatch(/s\.role === "agent" && s\.canApi && <Dropdown\.Item onAction=\{onKey\}>Выдать личный ключ для программы/);
    expect(view).toContain("`/api/lk/staff/${s.id}/code`");
  });
  it("личный ключ: тот же диалог «виден один раз», в запросе — staffId агента", () => {
    expect(view).toContain("<ShownDialog shown={shown}");
    expect(dialogs).toContain("...(staff ? { staffId: staff.id } : {})");
  });
  it("«Ключи»: у личного ключа видно, чей он", () => {
    expect(keysView).toContain("Личный ключ");
    expect(keysView).toContain("k.staffName");
  });

  it("«Админ → Вход в кабинет»: код любому сотруднику и отзыв — по списку сотрудников, в запросе staffId", () => {
    const dlg = readFileSync("components/lk/AccessDialog.tsx", "utf8");
    expect(dlg).toContain('post({ action: "code", staffId: m.id })');
    expect(dlg).toContain('post({ action: "revoke", staffId: m.id })');
    expect(dlg).toContain("info.staff.map((m)");
    const route = readFileSync("app/api/admin/partners/[id]/access/route.ts", "utf8");
    expect(route).toContain('b.action === "revoke"');
    expect(route).toContain("issueAccessCode(id, adminActorOfRequest(req), b.staffId");
  });
});
