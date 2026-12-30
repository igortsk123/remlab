import { readFileSync } from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Z177-q48: журнал просмотров «Админа» — что пишет строку. Здесь без базы (в CI этот файл идёт всегда; настоящая база — `lk-admin-card-db.test.ts`):
//  1) `logView` пишет РОВНО одну строку на открытие, повтор в пределах минуты по той же загрузке — ни одной;
//  2) карта «что пишет в журнал»: коды `uploads.*`, которые пишет код, совпадают с теми, что журнал умеет показать (`VIEW_LABEL`), и пишет их только нужное место.
// Разбор по экранам — `~/remlab-logs/T-20261230-z177/zhurnal-prosmotrov-razbor.md`.

const wrote: { act: string; partner: string | null; detail: Record<string, unknown>; actor: string }[] = [];
let dedupeN = 0;
vi.mock("@/lib/db", () => ({ db: () => ({ execute: async (q: { __audit?: (typeof wrote)[number] }) => { if (q.__audit) wrote.push(q.__audit); return []; } }) }));
vi.mock("@/lib/trial/sql", () => ({ rows: async () => [{ n: dedupeN }] }));
vi.mock("@/lib/admin/audit", () => ({
  auditInsert: (act: string, partner: string | null, detail: Record<string, unknown>, actor: string) => ({ __audit: { act, partner, detail, actor } }),
}));

const { logView } = await import("@/lib/admin/card");
const { VIEW_LABEL } = await import("@/lib/admin/card-view");

const SEEN = { ip: "203.0.113.7", ua: "Mozilla/5.0 test" };
const ACTOR = "+7 900 ***-**-67";

beforeEach(() => { wrote.length = 0; dedupeN = 0; });

describe("logView: одна строка на открытие", () => {
  it("открытие карточки: ровно одна строка uploads.open — номер задания, партнёр, кто (маска), с какого адреса", async () => {
    await logView("open", "AbC123_x-9", "p-1", SEEN, ACTOR, { dedupeSec: 60 });
    expect(wrote).toHaveLength(1);
    expect(wrote[0]).toMatchObject({ act: "uploads.open", partner: "p-1", actor: ACTOR, detail: { job: "AbC123_x-9", ip: SEEN.ip } });
    expect(wrote[0]!.actor, "телефон целиком в журнал не попадает").toMatch(/\*/);
  });

  it("обновление страницы в пределах минуты (в базе уже есть такая строка) — второй строки нет", async () => {
    dedupeN = 1;
    await logView("open", "AbC123_x-9", "p-1", SEEN, ACTOR, { dedupeSec: 60 });
    expect(wrote).toHaveLength(0);
  });

  it("без dedupeSec (показ ключа, копирование ссылки) — каждое действие своей строкой, даже если такая уже есть", async () => {
    dedupeN = 5;
    await logView("key_show", "AbC123_x-9", "p-1", SEEN, ACTOR);
    await logView("copy_buyer", "AbC123_x-9", "p-1", SEEN, ACTOR);
    expect(wrote.map((w) => w.act)).toEqual(["uploads.key_show", "uploads.copy_buyer"]);
  });

  it("действие без задания (выгрузка списка) не проверяет повтор и пишет число строк", async () => {
    dedupeN = 9;
    await logView("export", null, null, SEEN, ACTOR, { dedupeSec: 60, rows: 12 });
    expect(wrote).toHaveLength(1);
    expect(wrote[0]).toMatchObject({ act: "uploads.export", partner: null, detail: { rows: 12 } });
    expect(wrote[0]!.detail).not.toHaveProperty("job");
  });

  it("длинный User-Agent режется до 200 знаков, пустого нет", async () => {
    await logView("open", "AbC123_x-9", null, { ip: "198.51.100.1", ua: "u".repeat(500) }, ACTOR);
    await logView("open", "AbC123_y-9", null, { ip: "198.51.100.1", ua: "" }, ACTOR);
    expect((wrote[0]!.detail.ua as string).length).toBe(200);
    expect(wrote[1]!.detail).not.toHaveProperty("ua");
  });
});

describe("карта журнала просмотров: что пишет и где", () => {
  const src = (p: string): string => readFileSync(path.join(process.cwd(), p), "utf8");
  const card = src("lib/admin/card.ts");

  it("карточка загрузки пишет «открыл» через logView с повтором раз в минуту, ровно одним местом", () => {
    expect(card.match(/logView\("open",/g)).toHaveLength(1);
    expect(card).toMatch(/logView\("open", id, r\.partner_id, seen, actor, \{ dedupeSec: 60 \}\)/);
    expect(src("app/api/admin/uploads/[id]/route.ts")).toMatch(/getCard\(/);
  });

  it("коды, что пишет код (open, key_show, copy_*/open_buyer из браузера, export), — ровно те, что журнал умеет показать", () => {
    const pisut = new Set<string>(["open", "key_show", "export"]);
    expect(card).toMatch(/logView\("key_show",/);
    expect(src("lib/admin/uploads.ts")).toMatch(/auditInsert\("uploads\.export"/);
    for (const e of ["copy_agent", "copy_buyer", "open_buyer"]) pisut.add(e);   // событие из браузера: logView(action, …) в card.ts, действия — CLIENT_EVENTS
    expect(card).toMatch(/logView\(action, id, j\.partner_id, seen, actor\)/);
    expect([...pisut].sort()).toEqual(Object.keys(VIEW_LABEL).sort());
  });
});
