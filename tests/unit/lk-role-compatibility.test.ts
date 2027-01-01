import { readdirSync, readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ActorLite, Perm, StaffRole } from "@/lib/access/roles";
import { homeOf, permsOf } from "@/lib/access/roles";
import { MANAGER_NEVER_PERMS } from "@/contracts/lk-manager";
import type { LkPartner } from "@/lib/lk/auth";

// Z3837 (план Астры №059, О4 «Права и сотрудники»): проверка потребителей СТАРОГО названия роли.
// Старый вид — `LkPartner.role` (`lib/lk/auth.ts:legacyRole`): «admin» или «accountant», причём «accountant» получает ЛЮБАЯ роль кроме администратора (агент уже так живёт).
// Новый тип (менеджер по ссылкам, риэлтор… — таблица § 2.4 плана Астры; контракт менеджера — `contracts/lk-manager.ts`, Z3408) в базе появится позже;
// здесь он — любое значение `staffRole`, которого нет в `lib/access/roles.ts` (`"manager"`). Правило приёмки: через старое представление он НЕ получает возможностей бухгалтера.
// Тест чистый (без базы): решения принимают сами функции, вход и лимиты подменены.
//
// Что закреплено «зелёным» (так сейчас и должно быть): права берутся из `staffRole`, а не из старого `role`; меню, «дом», ворота `perm`/`role:"admin"`, редактор задания и экран /try
// нового типа бухгалтерских возможностей не дают. Что было НАЙДЕНО дырой (it.fails) и починено в Z4231 — теперь это обычные проверки:
//   · ворота `gate({ role: "accountant" })` пускали любой не-админ-тип — теперь сравнивают настоящую роль (`staffRole`); ни одна ручка такого условия не просит (сканер ниже);
//   · `GET /api/usage/partner` отдавал в отчёт старое `role`: агент и новый тип видели отчёт «как бухгалтер» (вся компания + остаток пакета + список агентов) — теперь вид отчёта `usageRoleOf(staffRole)`.
// Что в отчёте получает каждый вид — по данным, на настоящей базе: `tests/unit/usage-partner-vid-z4231.test.ts`.

vi.mock("@/lib/lk/auth", async (orig) => ({
  ...(await orig<typeof import("@/lib/lk/auth")>()),
  staffOfRequest: vi.fn(), partnerOfRequest: vi.fn(), partnerSession: vi.fn(),
}));
vi.mock("@/lib/ratelimit", async (orig) => ({ ...(await orig<typeof import("@/lib/ratelimit")>()), checkLimits: vi.fn(async () => ({ ok: true })) }));
vi.mock("@/lib/ratelimit/http", () => ({ guard: vi.fn(async () => null) }));
vi.mock("@/lib/usage/partner-report", () => ({ buildPartnerUsage: vi.fn(async (actor: unknown) => ({ ok: true, actor })), usageCsv: () => "" }));

import { legacyRole, partnerOfRequest, staffOfRequest } from "@/lib/lk/auth";
import { gate } from "@/lib/lk/gate";
import { homeOfPartner, permsOfPartner } from "@/lib/lk/menu-access";
import { agentActorOfRequest } from "@/lib/trial/agent-actor";
import { mayEdit } from "@/lib/trial/agent-link";
import { tryScreen } from "@/lib/trial/agent-screen";
import { buildPartnerUsage } from "@/lib/usage/partner-report";
import { usageRoleOf } from "@/lib/usage/scope";
import { GET as usageGet } from "@/app/api/usage/partner/route";

const NEW = "manager";   // новый тип: в StaffRole его нет
/** Вошедший с данной настоящей ролью; старое `role` — ровно как его считает `legacyRole`. */
const P = (staffRole: string, over: Partial<LkPartner> = {}): LkPartner => ({
  id: "p1", name: "Компания", staffId: 5, role: legacyRole(staffRole as StaffRole), stopped: false, staffRole: staffRole as StaffRole,
  canTry: false, canApi: false, companyStopped: false, ...over,
});
/** Права по таблице; неизвестная роль — без прав (сейчас `rolePerms` для неё отдаёт undefined, а с readOnly `filter` по нему бросает — прав не даёт). */
const permsSafe = (a: ActorLite): Perm[] => {
  try { return (permsOf(a) as Perm[] | undefined) ?? []; } catch { return []; }
};
const actorOf = (p: LkPartner): ActorLite => ({ role: p.staffRole, staffId: p.staffId, canTry: p.canTry, canApi: p.canApi, readOnly: p.stopped });
const MONEY: Perm[] = ["finance.view", "finance.invoice"];
const accountantPerms = permsOf({ role: "accountant", staffId: 2, canTry: false, canApi: false });

const req = () => new Request("https://x.test/api/lk/x", { method: "POST" });
async function gateOutcome(p: LkPartner, opts: Parameters<typeof gate>[3]): Promise<string> {
  vi.mocked(staffOfRequest).mockResolvedValue(p);
  try {
    const g = await gate(req(), "k", 5, opts);
    return g instanceof Response ? `denied:${g.status}:${((await g.json()) as { error?: string }).error}` : "pass";
  } catch {
    return "denied:throw";   // неизвестная роль: `can()` не нашла таблицу — ворота не открылись
  }
}

beforeEach(() => { vi.mocked(staffOfRequest).mockReset(); vi.mocked(partnerOfRequest).mockReset(); vi.mocked(buildPartnerUsage).mockClear(); });

describe("старое представление роли (legacyRole)", () => {
  it("admin остаётся admin, ВСЕ остальные — «accountant» (агент, бухгалтер, менеджер, любое неизвестное)", () => {
    expect(legacyRole("admin")).toBe("admin");
    for (const r of ["accountant", "agent", NEW, "realtor", "programmer", "owner", ""]) expect(legacyRole(r as StaffRole), r).toBe("accountant");
  });

  it("поэтому «accountant» в старом виде значит «не администратор», а НЕ «бухгалтер»: у агента и менеджера он тот же, права разные", () => {
    expect(P("agent").role).toBe(P(NEW).role);
    expect(permsSafe(actorOf(P("agent")))).not.toEqual(accountantPerms);
    expect(permsSafe(actorOf(P(NEW)))).not.toEqual(accountantPerms);
  });
});

describe("права новому типу не достаются от бухгалтера", () => {
  it("контроль: у настоящего бухгалтера деньги есть (иначе проверки ниже ничего не различают)", () => {
    expect(accountantPerms).toEqual(expect.arrayContaining(MONEY));
  });

  it("permsOf нового типа — без денег и без прав из списка «менеджеру никогда» контракта Z3408; и readOnly ничего не добавляет", () => {
    for (const readOnly of [false, true]) {
      const got = permsSafe({ role: NEW as StaffRole, staffId: 5, canTry: false, canApi: false, readOnly });
      for (const x of [...MANAGER_NEVER_PERMS, ...MONEY]) expect(got, `readOnly=${readOnly}: ${x}`).not.toContain(x);
      expect(got.filter((x) => accountantPerms.includes(x)), `readOnly=${readOnly}`).toEqual([]);
    }
  });

  it("меню и страницы (`permsOfPartner`, через `staffRole`): у нового типа денег нет, даже если старое `role` = «accountant»", () => {
    const p = P(NEW);
    expect(p.role).toBe("accountant");
    const got = (permsOfPartner(p) as Perm[] | undefined) ?? [];
    for (const x of MONEY) expect(got).not.toContain(x);
    expect(got.filter((x) => accountantPerms.includes(x))).toEqual([]);
  });

  it("после входа нового типа не ведут на страницу денег бухгалтера (/lk/limit); бухгалтера — ведут", () => {
    expect(homeOfPartner(P(NEW))).not.toBe("/lk/limit");
    expect(homeOf(actorOf(P(NEW)))).not.toBe("/lk/limit");
    expect(homeOfPartner(P("accountant"))).toBe("/lk/limit");
  });
});

describe("ворота ручек (lib/lk/gate.ts)", () => {
  it("контроль: бухгалтер проходит ворота с правом finance.view и не проходит ворота администратора", async () => {
    expect(await gateOutcome(P("accountant"), { perm: "finance.view" })).toBe("pass");
    expect(await gateOutcome(P("accountant"), { role: "admin" })).toBe("denied:403:forbidden_role");
  });

  it("новый тип: ворота администратора — 403 forbidden_role", async () => {
    expect(await gateOutcome(P(NEW), { role: "admin" })).toBe("denied:403:forbidden_role");
  });

  it("новый тип: ворота с правами бухгалтера (finance.view, finance.invoice) и компании (company.manage, staff.manage) не открываются", async () => {
    for (const perm of ["finance.view", "finance.invoice", "company.manage", "staff.manage", "keys.company"] as Perm[]) {
      expect(await gateOutcome(P(NEW), { perm }), perm).toMatch(/^denied/);
    }
  });

  it("агент: как и прежде, ворота `role` ему закрыты, а деньги — по праву (их у агента нет)", async () => {
    expect(await gateOutcome(P("agent"), { role: "accountant" })).toBe("denied:403:forbidden_role");
    expect(await gateOutcome(P("agent"), { perm: "finance.view" })).toBe("denied:403:forbidden_perm");
  });

  it("ворота `{ role: \"accountant\" }` не пускают новый тип (Z4231: сравнивают настоящую роль, а не старое `role`); бухгалтера пускают, администратору закрыты", async () => {
    expect(await gateOutcome(P(NEW), { role: "accountant" })).toBe("denied:403:forbidden_role");
    expect(await gateOutcome(P("accountant"), { role: "accountant" })).toBe("pass");
    expect(await gateOutcome(P("admin"), { role: "accountant" })).toBe("denied:403:forbidden_role");
  });

  it("ворота `{ role: \"admin\" }` по-прежнему пускают только администратора (бухгалтер, агент, новый тип — 403)", async () => {
    expect(await gateOutcome(P("admin"), { role: "admin" })).toBe("pass");
    for (const r of ["accountant", "agent", NEW]) expect(await gateOutcome(P(r), { role: "admin" }), r).toBe("denied:403:forbidden_role");
  });
});

describe("редактор задания и экран /try (lib/trial/agent-actor.ts → agent-link, agent-screen)", () => {
  const job = { partner_id: "p1", created_by_staff_id: 5 };   // задание создал он сам

  it("контроль: администратор правит задание компании; агент — своё", async () => {
    vi.mocked(partnerOfRequest).mockResolvedValue(P("admin"));
    expect(mayEdit((await agentActorOfRequest(req()))!, job)).toBe("ok");
    vi.mocked(partnerOfRequest).mockResolvedValue(P("agent", { canTry: true }));
    expect(mayEdit((await agentActorOfRequest(req()))!, job)).toBe("ok");
  });

  it("новый тип: в редакторе он «бухгалтер» (чужого не правит и своего тоже — 403), /try ему — «нет права»", async () => {
    vi.mocked(partnerOfRequest).mockResolvedValue(P(NEW));
    const actor = (await agentActorOfRequest(req()))!;
    expect(actor.role).toBe("accountant");
    expect(mayEdit(actor, job)).toBe("forbidden");
    expect(mayEdit(actor, { partner_id: "p1", created_by_staff_id: null })).toBe("forbidden");
    expect(tryScreen(true, actor, 5)).toBe("noright");
  });

  it("контроль экрана /try: администратору с остатком «нет права» не показывают", async () => {
    vi.mocked(partnerOfRequest).mockResolvedValue(P("admin"));
    expect(tryScreen(true, (await agentActorOfRequest(req()))!, 5)).not.toBe("noright");
  });
});

describe("отчёт использования GET /api/usage/partner берёт старое `role`", () => {
  async function roleSeen(p: LkPartner): Promise<string> {
    vi.mocked(partnerOfRequest).mockResolvedValue(p);
    await usageGet(new Request("https://x.test/api/usage/partner"));
    return (vi.mocked(buildPartnerUsage).mock.calls.at(-1)![0] as { role: string }).role;
  }

  it("контроль: администратору в отчёт уходит «admin»", async () => {
    expect(await roleSeen(P("admin"))).toBe("admin");
  });

  it("агенту в отчёт уходит «agent» — отчёт сужается до его заданий, без остатка пакета и списка сотрудников (Z4231)", async () => {
    expect(await roleSeen(P("agent"))).toBe("agent");
  });

  it("новому типу в отчёт уходит самый узкий вид «agent», не «accountant» (вся компания, остаток пакета, итоги по агентам)", async () => {
    expect(await roleSeen(P(NEW))).toBe("agent");
  });

  it("контроль: бухгалтеру по-прежнему «accountant» (итоги и остаток компании), партнёру-администратору «admin»", async () => {
    expect(await roleSeen(P("accountant"))).toBe("accountant");
    expect(await roleSeen(P("admin"))).toBe("admin");
  });

  it("компания и сотрудник берутся из сессии, а не из запроса", async () => {
    vi.mocked(partnerOfRequest).mockResolvedValue(P("agent", { id: "pX", staffId: 9 }));
    await usageGet(new Request("https://x.test/api/usage/partner?partner=чужая&staffId=1&role=admin"));
    expect(vi.mocked(buildPartnerUsage).mock.calls.at(-1)![0]).toEqual({ partnerId: "pX", staffId: 9, role: "agent" });
  });

  it("usageRoleOf: широкий вид — только admin и accountant; неизвестное, пустое и чужое — «agent»", () => {
    expect(usageRoleOf("admin")).toBe("admin");
    expect(usageRoleOf("accountant")).toBe("accountant");
    for (const r of ["agent", "manager", "", null, undefined, "Admin", "company_key"]) expect(usageRoleOf(r as string), String(r)).toBe("agent");
  });
});

describe("сканер: кто ещё читает старое представление (новый потребитель — только с разбором)", () => {
  const walk = (dir: string): string[] =>
    readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(`${dir}/${e.name}`) : /\.tsx?$/.test(e.name) ? [`${dir}/${e.name}`] : []));
  const files = walk("app/api");

  it("ни одна ручка не просит ворота `role: \"accountant\"` (они пустили бы любой не-админ-тип)", () => {
    const bad = files.filter((f) => /gate\([^)]*\{[^}]*\brole:\s*"accountant"/.test(readFileSync(f, "utf8")));
    expect(bad).toEqual([]);
  });

  it("старое `p.role` читают в ручках ровно три файла, каждый разобран: company (=== admin), trial (=== admin), session (отдаёт); usage/partner после Z4231 его не читает", () => {
    const who = files.filter((f) => /\bp\.role\b/.test(readFileSync(f, "utf8"))).sort();
    expect(who).toEqual(["app/api/lk/company/route.ts", "app/api/lk/session/route.ts", "app/api/trial/route.ts"]);
  });

  it("ворота `role:` в ручках просят только \"admin\"", () => {
    const roles = new Set<string>();
    for (const f of files) for (const m of readFileSync(f, "utf8").matchAll(/gate\([^)]*\{[^}]*\brole:\s*"(\w+)"/g)) roles.add(m[1]!);
    expect([...roles]).toEqual(["admin"]);
  });
});
