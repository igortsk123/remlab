import fs from "node:fs/promises";
import path from "node:path";
import { expect, test } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_PHONE_DIGITS, createOwnDb, dbExists, skipWithoutDb, startOwnServer, type OwnServer } from "./own-server";

// Z4330: пример и проверка общего помощника `own-server.ts` (образец для новых e2e-спек кабинета).
// Без `TEST_DATABASE_URL` файл пропускается целиком (`skipWithoutDb`), с ней — поднимает свой сервер со своей пустой базой, входит выдуманной парой Админа,
// а в конце гасит сервер и удаляет базу. Рабочая база и настоящие ключи не используются.

skipWithoutDb();
test.describe.configure({ mode: "serial" });

let srv: OwnServer | null = null;

test.beforeAll(async () => { srv = await startOwnServer({ tag: "example" }); });
test.afterAll(async () => {
  if (!srv) return;
  const name = srv.db.name;
  const adres = `${srv.baseURL}/admin/vhod`;
  await srv.stop();
  // главное обещание помощника — за собой убирает: после stop() своей базы в Postgres нет (иначе зелёная спека оставляла бы по базе own_* на каждый прогон)
  if (await dbExists(name)) throw new Error(`own-server: после stop() база ${name} осталась в Postgres — уборка не сработала`);
  // и сервер погашен: сирота занимал бы порт и память и портил бы следующие спеки той же части CI
  const ещёОтвечает = await fetch(adres, { redirect: "manual", signal: AbortSignal.timeout(3_000) }).then(() => true, () => false);
  if (ещёОтвечает) throw new Error(`own-server: после stop() сервер всё ещё отвечает на ${adres} — остался сервер-сирота`);
});

test("вход Админа выдуманной парой: кука выдана, страница «Партнёры» с ней открывается (200), без неё — нет", async ({ request }) => {
  const s = srv!;
  expect(s.cookieValue).toMatch(/^lk_admin=.+/);
  const ok = await request.get(`${s.baseURL}/admin/partners`, { headers: s.cookieHeader, maxRedirects: 0 });
  expect(ok.status(), "с кукой входа").toBe(200);
  const no = await request.get(`${s.baseURL}/admin/partners`, { maxRedirects: 0 });
  expect(no.status(), "без куки входа").not.toBe(200);
});

test("неверный код той же ручкой входа — 401, и кука не выдаётся", async () => {
  const s = srv!;
  const r = await fetch(`${s.baseURL}/admin/enter`, {
    method: "POST",
    headers: { "content-type": "application/json", origin: s.baseURL },
    body: JSON.stringify({ action: "verify", phone: s.phone, code: "111111", kind: "perm" }),
  });
  expect(r.status).toBe(401);
  expect(r.headers.getSetCookie().some((c) => c.startsWith("lk_admin="))).toBe(false);
});

test("база своя и со схемой: имя не совпадает с рабочей, таблицы есть, а сервер работает именно с ней", async () => {
  const s = srv!;
  const work = new URL(process.env.TEST_DATABASE_URL!).pathname.slice(1);
  expect(s.db.name).not.toBe(work);
  expect(s.db.name).toMatch(/^own_example_[0-9a-f]{8}$/);
  const [cur] = await s.db.sql<{ d: string }[]>`select current_database() as d`;
  expect(cur?.d).toBe(s.db.name);
  const [n] = await s.db.sql<{ n: number }[]>`select count(*)::int as n from information_schema.tables where table_schema = 'public' and table_name = 'trial_jobs'`;
  expect(n?.n, "схема db/init накатана").toBe(1);
  // Способ запуска проверяется, а не выводится в лог: при готовой сборке (`.next/BUILD_ID`) и в CI обязан быть `next start`.
  // `next dev` пишет в общую `.next` и ломает боевую сборку — соседние спеки той же части CI упали бы с «Could not find a production build».
  const готоваСборка = await fs.access(path.join(process.cwd(), ".next/BUILD_ID")).then(() => true, () => false);
  if (готоваСборка || process.env.CI) expect(s.mode, "есть готовая сборка или CI — сервер обязан быть next start").toBe("start");
  else expect(s.mode, "сборки нет — вне CI допустим next dev").toBe("dev");
  expect(ADMIN_PHONE_DIGITS).toMatch(/^79005550\d{3}$/);
});

test("две базы подряд с одной меткой получают РАЗНЫЕ имена (случайная часть настоящая, не нули) — две спеки не столкнутся", async () => {
  // одновременно — как две спеки в одном прогоне: имя из времени или счётчика столкнулось бы, случайное — нет
  const res = await Promise.allSettled([createOwnDb("parallel"), createOwnDb("parallel")]);
  const made = res.flatMap((r) => (r.status === "fulfilled" ? [r.value] : []));
  try {
    expect(res.map((r) => r.status), "обе базы созданы (одно имя дало бы «уже есть»)").toEqual(["fulfilled", "fulfilled"]);
    const [a, b] = made as [(typeof made)[number], (typeof made)[number]];
    expect(a.name).not.toBe(b.name);
    for (const n of [a.name, b.name]) {
      expect(n).toMatch(/^own_parallel_[0-9a-f]{8}$/);
      expect(n, "хвост не из одних нулей").not.toMatch(/_0{8}$/);
    }
  } finally {
    for (const d of made) await d.drop();
  }
  for (const d of made) expect(await dbExists(d.name), `база ${d.name} убрана`).toBe(false);
});

test("уборка: своя база после drop() исчезает из сервера Postgres, рабочая остаётся", async () => {
  const extra = await createOwnDb("uborka");
  const adminUrl = process.env.TEST_DATABASE_URL!;
  const a = postgres(adminUrl, { max: 1, onnotice: () => undefined });
  try {
    const has = async (name: string) => (await a`select 1 from pg_database where datname = ${name}`).length === 1;
    expect(await has(extra.name), "до уборки база есть").toBe(true);
    await extra.drop();
    expect(await has(extra.name), "после уборки базы нет").toBe(false);
    expect(await has(new URL(adminUrl).pathname.slice(1)), "рабочая база на месте").toBe(true);
  } finally {
    await a.end();
  }
});
