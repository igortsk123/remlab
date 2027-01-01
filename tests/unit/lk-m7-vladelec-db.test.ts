import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { promises as fs } from "node:fs";
import path from "node:path";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// M7 · v-vladelec (Z4244, №650, возврат по вердикту p23): список компаний для владельца — `proverkaPartners()` — ЗАПУСКАЕТСЯ на настоящей Postgres.
// Раньше страницу проверяли только поиском строк в исходнике («from partners»): запрос, испорченный до `where false`, оставался незамеченным.
// Здесь: нет компаний с нашей приставкой → в списке их нет; две компании → обе, с названием, id и режимом как в базе; остановленная — после действующей
// (сортировка `stopped, name, id`); режим live/test отдаётся как есть (другого база не допускает). Только при TEST_DATABASE_URL (своя ПУСТАЯ база).

const URL = process.env.TEST_DATABASE_URL;
const P = "m7vl-";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let pv: typeof import("@/lib/lk/api-proverka");

const ours = async () => (await pv.proverkaPartners()).filter((c) => c.id.startsWith(P));
async function add(id: string, name: string, mode: string, stopped = false): Promise<void> {
  await pg`insert into partners (id, name, mode, email, stopped) values (${P + id}, ${name}, ${mode}, ${`${P}${id}@m7vl-test.example`}, ${stopped})`;
}

describe.skipIf(!URL)("M7 v-vladelec: «Проверять от имени» — список компаний владельца из базы (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    pv = await import("@/lib/lk/api-proverka");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => { await pg`delete from partners where id like ${P + "%"}`; };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("наших компаний в базе нет — и в списке их нет (список не подставной)", async () => {
    expect(await ours()).toEqual([]);
  });

  it("три компании в базе — все в списке, с названием и id из базы, по названию", async () => {
    // Порядок названий не совпадает ни с id по возрастанию (a, b, c), ни с id по убыванию (c, b, a): названия по алфавиту — c, a, b (круг 3, m2 и M5)
    await add("a", "Ромашка Б", "test");
    await add("b", "Ромашка Я", "test");
    await add("c", "Ромашка А", "test");
    const list = await ours();
    expect(list.map((c) => c.id)).toEqual([`${P}c`, `${P}a`, `${P}b`]);           // по названию, не по id
    expect(list.map((c) => c.name)).toEqual(["Ромашка А", "Ромашка Б", "Ромашка Я"]);
    expect(list.every((c) => c.stopped === false)).toBe(true);
  });

  it("остановленная компания — после действующей, даже если её название раньше по алфавиту", async () => {
    await add("stop", "Аня — остановлена", "test", true);
    await add("work", "Яна — работает", "test", false);
    const list = await ours();
    expect(list.map((c) => [c.id, c.stopped])).toEqual([[`${P}work`, false], [`${P}stop`, true]]);
  });

  it("режим отдаётся как есть: live — live, test — test", async () => {
    await add("l", "Компания L", "live");
    await add("t", "Компания T", "test");
    const byId = Object.fromEntries((await ours()).map((c) => [c.id, c.mode]));
    expect(byId).toEqual({ [`${P}l`]: "live", [`${P}t`]: "test" });
  });

  it("компания, добавленная после первого чтения, появляется при втором (список не закеширован)", async () => {
    await add("one", "Первая", "test");
    expect((await ours()).length).toBe(1);
    await add("two", "Вторая", "live");
    expect((await ours()).length).toBe(2);
  });
});
