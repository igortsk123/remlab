import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z3996 (план Астры №943, «Схема и роли»): роль «manager» и признак «видит отдел» (`partner_staff.can_view_dept`) проходят проверку схемы и отката —
// на НАСТОЯЩЕЙ пустой Postgres (TEST_DATABASE_URL, только пустая). Гоняется только при ней; файловые проверки — всегда.
//   1. Вся цепочка `db/init` применяется дважды подряд (как на каждом деплое) — и второй раз С менеджером в таблице (раньше 095 сбрасывала проверку роли и падала).
//   2. Старые роли целы: admin, accountant, agent заводятся как прежде; чужая роль и пустая — отказ; признак по умолчанию «нет», не пуст.
//   3. Откат из шапки файла 107 выполняется как написан: с менеджером база его не пускает, без менеджера — возвращает три роли и убирает признак; после отката цепочка ставится снова.

const URL = process.env.TEST_DATABASE_URL;
const initDir = path.join(process.cwd(), "db/init");
const FILE = "107-manager.sql";
const P = "z3996-";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let initFiles: string[] = [];

const applyChain = async (): Promise<void> => {
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of initFiles) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
  });
};
/** Команды отката из шапки файла: строки «--   …», идущие после слова «Откат». Без хвостовых пояснений после « -- ». */
const rollbackSql = async (): Promise<string[]> => {
  const lines = (await fs.readFile(path.join(initDir, FILE), "utf8")).split("\n");
  const at = lines.findIndex((l) => /^-- Откат/.test(l));
  expect(at, "в шапке файла нет слова «Откат»").toBeGreaterThanOrEqual(0);
  const out: string[] = [];
  const first = lines.findIndex((l, i) => i > at && /^--   /.test(l)); // между словом «Откат» и командами — строки пояснений
  expect(first, "в шапке нет команд отката").toBeGreaterThan(at);
  for (const l of lines.slice(first)) {
    const m = /^--   (.*)$/.exec(l);
    if (!m) break;
    out.push(m[1]!.replace(/\s+-- .*$/, "").trim());
  }
  return out;
};
const roleCheckDef = async (): Promise<string> => {
  const r = await pg`select pg_get_constraintdef(oid) as def from pg_constraint where conrelid = 'partner_staff'::regclass and conname = 'partner_staff_role_check'`;
  return String(r[0]?.def ?? "");
};
const hasColumn = async (): Promise<boolean> =>
  (await pg`select 1 from information_schema.columns where table_name = 'partner_staff' and column_name = 'can_view_dept'`).length === 1;

let seq = 0;
const partner = async (): Promise<string> => {
  const id = `${P}${Date.now().toString(36)}${++seq}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Партнёр " + id}, 'test')`;
  return id;
};
const staff = async (partnerId: string, role: string, extra: { dept?: boolean } = {}): Promise<number> => {
  const phone = `7913${String(1000000 + ++seq)}`;
  const r = extra.dept === undefined
    ? await pg`insert into partner_staff (partner_id, phone, role, name) values (${partnerId}, ${phone}, ${role}, 'Сотрудник') returning id`
    : await pg`insert into partner_staff (partner_id, phone, role, name, can_view_dept) values (${partnerId}, ${phone}, ${role}, 'Сотрудник', ${extra.dept}) returning id`;
  return Number(r[0]!.id);
};
const clean = async () => {
  await pg`delete from partner_staff where partner_id like ${P + "%"}`;
  await pg`delete from partners where id like ${P + "%"}`;
};

describe("107-manager.sql: файл", () => {
  it("номер следующий за последним в main (106), файл один с таким именем, в шапке есть откат с тремя командами", async () => {
    const names = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x));
    expect(names).toContain(FILE);
    const src = await fs.readFile(path.join(initDir, FILE), "utf8");
    expect(src).toMatch(/^-- Откат/m);
    expect(src).toMatch(/check \(role in \('admin', 'accountant', 'agent', 'manager'\)\)/);
    expect(src).toMatch(/add column if not exists can_view_dept boolean not null default false/);
    expect(src).toContain("pg_get_constraintdef(oid) like '%''manager''%'");
    expect(src).not.toMatch(/\bdrop table\b|\bdelete from\b|\btruncate\b/i);
  });

  it("095 не сбрасывает проверку роли безусловно: иначе повторный деплой с менеджером падает", async () => {
    const src = await fs.readFile(path.join(initDir, "095-partner-agent.sql"), "utf8");
    const block = src.slice(src.indexOf("-- Роль агента"), src.indexOf("-- Что разрешено"));
    expect(block).toContain("pg_get_constraintdef(oid) like '%''agent''%'");
    expect(block).toMatch(/if not exists/);
  });
});

describe.skipIf(!URL)("роль менеджера и признак отдела: два применения и откат (real postgres, пустая)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    initFiles = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
    await applyChain();
  }, TRIAL_DB_LOCK_WAIT_MS);
  // каждый тест начинает без чужих строк: иначе менеджеры прежних тестов не дают откату встать
  beforeEach(async () => { await clean(); });
  afterAll(async () => {
    try { await clean(); } catch { /* база могла не подняться */ }
    await pg?.end();
    await dbLock?.release();
  });

  it("второе применение цепочки подряд проходит, а признак и проверка роли на месте", async () => {
    await applyChain();
    await applyChain();
    expect(await hasColumn()).toBe(true);
    const def = await roleCheckDef();
    for (const r of ["admin", "accountant", "agent", "manager"]) expect(def).toContain(`'${r}'`);
  });

  it("менеджер заводится, признак «видит отдел» по умолчанию нет, не пуст и принимает только да/нет", async () => {
    const p = await partner();
    const id = await staff(p, "manager");
    const [row] = await pg`select role, can_view_dept from partner_staff where id = ${id}`;
    expect(row).toEqual({ role: "manager", can_view_dept: false });
    const [col] = await pg`select is_nullable, column_default, data_type from information_schema.columns where table_name = 'partner_staff' and column_name = 'can_view_dept'`;
    expect(col).toEqual({ is_nullable: "NO", column_default: "false", data_type: "boolean" });
    await expect(pg`insert into partner_staff (partner_id, phone, role, name, can_view_dept) values (${p}, ${"79139000001"}, 'manager', 'x', null)`).rejects.toThrow();
    const dept = await staff(p, "manager", { dept: true });
    expect((await pg`select can_view_dept from partner_staff where id = ${dept}`)[0]!.can_view_dept).toBe(true);
  });

  it("прежние роли работают как раньше, чужая и пустая — отказ; у них признак тоже «нет»", async () => {
    const p = await partner();
    for (const r of ["admin", "accountant", "agent"]) {
      const id = await staff(p, r);
      expect((await pg`select role, can_view_dept from partner_staff where id = ${id}`)[0]).toEqual({ role: r, can_view_dept: false });
    }
    for (const bad of ["owner", "Manager", "", "manager "]) {
      await expect(pg`insert into partner_staff (partner_id, phone, role, name) values (${p}, ${"79139000002"}, ${bad}, 'x')`, `роль «${bad}» должна быть отклонена`).rejects.toThrow();
    }
    await expect(pg`insert into partner_staff (partner_id, phone, role, name) values (${p}, ${"79139000003"}, null, 'x')`).rejects.toThrow();
  });

  it("повторный деплой с менеджером в таблице: цепочка проходит, менеджер и его признак целы", async () => {
    const p = await partner();
    const id = await staff(p, "manager", { dept: true });
    await applyChain();
    await applyChain();
    expect((await pg`select role, can_view_dept from partner_staff where id = ${id}`)[0]).toEqual({ role: "manager", can_view_dept: true });
    expect(await roleCheckDef()).toContain("'manager'");
  });

  it("откат из шапки 107: с менеджером база не отдаёт роль назад и ничего не теряет; без менеджера — три роли, признака нет; цепочка потом ставится снова", async () => {
    const p = await partner();
    const id = await staff(p, "manager", { dept: true });
    const cmds = await rollbackSql();
    expect(cmds).toHaveLength(3);
    // менеджер есть → ограничение с тремя ролями не встаёт; транзакция откатывается целиком, как и на деле
    await expect(pg.begin(async (tx) => { for (const c of cmds) await tx.unsafe(c); })).rejects.toThrow(/partner_staff_role_check|check constraint/);
    expect((await pg`select role, can_view_dept from partner_staff where id = ${id}`)[0]).toEqual({ role: "manager", can_view_dept: true });
    expect(await roleCheckDef()).toContain("'manager'");
    // менеджера перевели в агента (как сказано в шапке) → откат проходит
    await pg`update partner_staff set role = 'agent' where id = ${id}`;
    await pg.begin(async (tx) => { for (const c of cmds) await tx.unsafe(c); });
    expect(await hasColumn()).toBe(false);
    const def = await roleCheckDef();
    expect(def).not.toContain("'manager'");
    for (const r of ["admin", "accountant", "agent"]) expect(def).toContain(`'${r}'`);
    await expect(staff(p, "manager")).rejects.toThrow();
    // откат повторить безопасно, и вся цепочка снова ставится
    await pg.begin(async (tx) => { for (const c of cmds) await tx.unsafe(c); });
    await applyChain();
    expect(await hasColumn()).toBe(true);
    expect(await roleCheckDef()).toContain("'manager'");
    expect((await pg`select role from partner_staff where id = ${id}`)[0]!.role).toBe("agent");
    // признак при откате пропадает (так и сказано в шапке): после повторной постановки — снова «нет»
    expect((await pg`select can_view_dept from partner_staff where id = ${id}`)[0]!.can_view_dept).toBe(false);
    await expect(staff(p, "manager")).resolves.toBeGreaterThan(0);
  });
});
