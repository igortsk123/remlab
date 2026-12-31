// Z3406 (план Астры №047, О4 «Права и сотрудники»): стартовые страницы — каждая роль после входа попадает в доступное место.
// Вход ведёт на одну страницу (`/lk/limit`), а кто там права не имеет, того страница отправляет «домой» (`homeOf`): агента — на /try или «Задания», остальных — на «Задания».
// Тест не копирует правила руками: права страниц и адреса входов читает из исходников (`requireLkPerm([...])`, redirect, go), а решения — зовёт настоящие
// `homeOf` / `permsOf` / `tryScreen`. Пройти надо для всех ролей × флагов агента × обычной и остановленной компании: без петли, не больше одного прыжка,
// и приземление принимается тем же правом, что требует страница. (Тест роли и права как таковых — `access-roles.test.ts`, Z2849.)
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { STAFF_ROLES, homeOf, permsOf, type ActorLite, type Perm } from "@/lib/access/roles";
import { tryScreen } from "@/lib/trial/agent-screen";

const read = (p: string): string => readFileSync(p, "utf8");

// ── что страницы требуют: из исходников ────────────────────────────────────────────────────────────────────────────────────────────────────────
const PAGE_FILE: Record<string, string> = {
  "/lk/limit": "app/lk/(kabinet)/limit/page.tsx",
  "/lk/zadaniya": "app/lk/(kabinet)/zadaniya/page.tsx",
};

type Guard = { need: Perm[]; readStopped: boolean };
function guardOf(file: string): Guard {
  const m = /requireLkPerm\(\s*\[([^\]]*)\]\s*(?:,\s*\{([^}]*)\})?/.exec(read(file));
  if (!m) throw new Error(`в ${file} нет requireLkPerm([...])`);
  return { need: [...m[1]!.matchAll(/"([a-z.]+)"/g)].map((x) => x[1] as Perm), readStopped: /readStopped:\s*true/.test(m[2] ?? "") };
}
const GUARD: Record<string, Guard> = Object.fromEntries(Object.entries(PAGE_FILE).map(([path, file]) => [path, guardOf(file)]));

// ── куда ведут три входа: из исходников ─────────────────────────────────────────────────────────────────────────────────────────────────────────
const ENTRY = {
  "/lk (уже вошёл)": /redirect\(\(await partnerSession\(true\)\) \? "(\/lk\/[a-z]+)" : "\/lk\/vhod"\)/.exec(read("app/lk/page.tsx"))?.[1],
  "код из SMS (verify)": /safeNext\([^)]*\) \?\? "(\/lk\/[a-z]+)"/.exec(read("app/api/lk/login/verify/route.ts"))?.[1],
  "вход по ссылке (link)": /go\("(\/lk\/[a-z]+)", lkSetCookie/.exec(read("app/api/lk/login/link/route.ts"))?.[1],
};

// ── путь человека: вход → (отказ страницы → домой)… ────────────────────────────────────────────────────────────────────────────────────────────
type Landing = { path: string; hops: number; screen?: string };
/** Что видит `a` по адресу `from`. Правила страницы кабинета — как в `requireLkPerm` (проверяется якорями ниже); /try — как в `app/try/page.tsx`. */
function land(a: ActorLite, stopped: boolean, from: string): Landing {
  const seen = new Set<string>();
  let path = from;
  for (let hops = 0; hops < 6; hops++) {
    if (seen.has(path)) throw new Error(`петля: ${[...seen, path].join(" → ")}`);
    seen.add(path);
    if (path === "/try") {
      const actor = a.role === "company_key" ? null : { role: a.role, canTry: a.canTry };
      return { path, hops, screen: stopped ? "stopped" : tryScreen(true, actor, null) };
    }
    const g = GUARD[path];
    if (!g) throw new Error(`нет страницы ${path}`);
    if (stopped && !g.readStopped) { path = "/lk/zadaniya"; continue; }   // requireLkPerm: остановленную компанию — на «Задания»
    if (g.need.some((p) => permsOf({ ...a, readOnly: stopped }).includes(p))) return { path, hops };
    path = homeOf(a);
  }
  throw new Error(`слишком много прыжков с ${from}`);
}

const A = (role: ActorLite["role"], canTry = false, canApi = false): ActorLite => ({ role, staffId: role === "company_key" ? null : 7, canTry, canApi });
const ENTRY_PATH = ENTRY["код из SMS (verify)"]!;

describe("стартовые страницы: откуда и куда (Z3406)", () => {
  it("три входа ведут на одну и ту же страницу кабинета, и у неё есть файл и право в исходнике", () => {
    expect(Object.values(ENTRY)).toEqual([ENTRY_PATH, ENTRY_PATH, ENTRY_PATH]);
    expect(Object.keys(GUARD)).toContain(ENTRY_PATH);
    expect(GUARD[ENTRY_PATH]!.need.length).toBeGreaterThan(0);
  });

  it("якоря модели: страница отправляет «домой» и остановленную — на «Задания», вход читает остановку, /try показывает «остановлена»", () => {
    const menu = read("lib/lk/menu-access.ts");
    expect(menu).toMatch(/if \(p\.stopped && !opts\.readStopped\) redirect\("\/lk\/zadaniya"\)/);
    expect(menu).toMatch(/if \(!need\.some\(\(x\) => perms\.includes\(x\)\)\) redirect\(homeWithLang\(homeOfPartner\(p\), opts\.lang\)\)/);
    expect(menu).toMatch(/readOnly: p\.stopped/);
    expect(read("app/try/page.tsx")).toMatch(/stopped \? <AgentGate lang=\{lang\} kind="stopped"/);
  });

  it("«дом» — всегда адрес, у которого есть страница: /try или страница кабинета с правом", () => {
    for (const role of [...STAFF_ROLES, "company_key" as const])
      for (const canTry of [false, true])
        for (const canApi of [false, true]) {
          const home = homeOf(A(role, canTry, canApi));
          expect(home === "/try" || Object.keys(GUARD).includes(home), `${role} try=${canTry} api=${canApi} → ${home}`).toBe(true);
        }
  });
});

describe("каждая роль попадает в доступное место", () => {
  // [кто, флаги] → куда приземляется после входа (ожидание написано руками, не выведено из кода) в обычной и в остановленной компании
  const WANT: { name: string; a: ActorLite; ok: Landing; stopped: Landing }[] = [
    { name: "админ", a: A("admin"), ok: { path: "/lk/limit", hops: 0 }, stopped: { path: "/lk/limit", hops: 0 } },
    { name: "бухгалтер", a: A("accountant"), ok: { path: "/lk/limit", hops: 0 }, stopped: { path: "/lk/limit", hops: 0 } },
    { name: "агент без флагов", a: A("agent"), ok: { path: "/lk/zadaniya", hops: 1 }, stopped: { path: "/lk/zadaniya", hops: 1 } },
    { name: "агент с API", a: A("agent", false, true), ok: { path: "/lk/zadaniya", hops: 1 }, stopped: { path: "/lk/zadaniya", hops: 1 } },
    { name: "агент с /try", a: A("agent", true), ok: { path: "/try", hops: 1, screen: "form" }, stopped: { path: "/try", hops: 1, screen: "stopped" } },
    { name: "агент с /try и API", a: A("agent", true, true), ok: { path: "/try", hops: 1, screen: "form" }, stopped: { path: "/try", hops: 1, screen: "stopped" } },
    { name: "ключ компании", a: A("company_key"), ok: { path: "/lk/limit", hops: 0 }, stopped: { path: "/lk/limit", hops: 0 } },
  ];

  for (const w of WANT) {
    it(`${w.name}: после входа — ${w.ok.path}${w.ok.screen ? ` (${w.ok.screen})` : ""}, прыжков ${w.ok.hops}`, () => {
      expect(land(w.a, false, ENTRY_PATH)).toEqual(w.ok);
    });
    it(`${w.name}: остановленная компания — ${w.stopped.path}${w.stopped.screen ? ` (${w.stopped.screen})` : ""}, читать готовое можно`, () => {
      expect(land(w.a, true, ENTRY_PATH)).toEqual(w.stopped);
    });
  }

  it("все роли × флаги × остановка: без петли, не больше одного прыжка, и «дом» принимает человека сразу (без второго отказа)", () => {
    let n = 0;
    for (const role of STAFF_ROLES)
      for (const canTry of [false, true])
        for (const canApi of [false, true])
          for (const stopped of [false, true]) {
            const a = A(role, canTry, canApi);
            const first = land(a, stopped, ENTRY_PATH);
            expect(first.hops, `${role} try=${canTry} api=${canApi} stopped=${stopped}`).toBeLessThanOrEqual(1);
            expect(land(a, stopped, homeOf(a)).hops, `дом ${homeOf(a)} отправил ${role} дальше`).toBe(0);
            n += 1;
          }
    expect(n).toBe(STAFF_ROLES.length * 8);
  });

  it("человек без права на «дом» никуда не «приземляется» тихо: бухгалтер и агент без флага на /try видят «нет права», а не форму", () => {
    expect(tryScreen(true, { role: "accountant", canTry: false }, null)).toBe("noright");
    expect(tryScreen(true, { role: "agent", canTry: false }, null)).toBe("noright");
    for (const role of ["accountant", "agent"] as const) expect(homeOf(A(role, false, false))).not.toBe("/try");
  });

  it("агент не попадает на финансы, а бухгалтер — на «/try»: чужие места их «домом» не бывают", () => {
    for (const canTry of [false, true]) for (const canApi of [false, true]) expect(homeOf(A("agent", canTry, canApi))).not.toBe("/lk/limit");
    expect(homeOf(A("accountant"))).not.toBe("/try");
    expect(homeOf(A("admin"))).not.toBe("/try");
  });
});
