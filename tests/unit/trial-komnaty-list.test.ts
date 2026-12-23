import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Readable } from "node:stream";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { KRUZHOK_R_DOLYA, KRUZHOK_R_MIN_PX, listMarks } from "@/components/trial/KomnatyList";
import { editKeyHash } from "@/lib/trial/edit-key";

// ЛИСТ С НОМЕРАМИ КОМНАТ НА Э2 (T-nomera-komnat, коммит 4): ручка `sheet` отдаёт лист загрузившему по ключу правки `?k=` ЭТОГО задания —
// только исходную картинку (по её пикселям читатель ставил точки); PDF / снятый файл — 404 (превью другой формы, кружки съехали бы).
// Чужой ключ — 403, ни `?o=`, ни `?k=` — 404, ключ владельца `?o=` — как было. База и файлы — заглушки (проверяется решение ручки).
// Контроль «минус»: на ручке из main тесты про `?k=` красные (она знала только `?o=`).
const ID = "A".repeat(22);
const K_GOOD = "g".repeat(22);
const OWN = "O".repeat(40);
type Row = { preview: string | null; input: string | null; mime: string; inputGone: boolean };
const IMG: Row = { preview: "p.webp", input: "in.jpg", mime: "image/jpeg", inputGone: false };

const state: { access: { keyHash: string | null; confirmed: boolean } | undefined; row: Row | undefined } = { access: undefined, row: undefined };
vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));
// задание партнёра API (`lib/trial/open-id.ts`) здесь не участвует: база подменена, проверку «не партнёр» держит `partner-api-db.test.ts`
vi.mock("@/lib/trial/open-id", async () => { const { validId } = await import("@/lib/trial/http"); return { openTrialId: async (id: string) => validId(id) }; });
vi.mock("@/lib/trial/buyer-gate", () => ({ tourAccess: async () => state.access }));
vi.mock("@/lib/trial/repo-source", () => ({ sourceRow: async () => state.row }));
vi.mock("@/lib/trial/storage", () => {
  const f = (b: string) => ({ handle: { createReadStream: () => Readable.from([Buffer.from(b)]) }, size: b.length });
  return { openInput: async () => f("JPEGBYTES"), openPreview: async () => f("WEBPBYTES") };
});

async function get(query: string) {
  const { GET } = await import("@/app/api/trial/[id]/sheet/route");
  const r = await GET(new Request(`http://app/api/trial/${ID}/sheet${query}`), { params: Promise.resolve({ id: ID }) });
  return { status: r.status, type: r.headers.get("content-type"), text: await r.text() };
}

describe("лист Э2 по ключу загрузившего", () => {
  beforeEach(() => {
    state.access = { keyHash: editKeyHash(K_GOOD), confirmed: false };
    state.row = { ...IMG };
    process.env.TRIAL_OWN_KEY = OWN;
  });

  it("свой ?k= — исходная картинка", async () => {
    expect(await get(`?k=${K_GOOD}`)).toEqual({ status: 200, type: "image/jpeg", text: "JPEGBYTES" });
  });
  it("чужой ?k= — 403; задание без ключа правки — 403", async () => {
    expect((await get(`?k=${"x".repeat(22)}`)).status).toBe(403);
    state.access = { keyHash: null, confirmed: false };
    expect((await get(`?k=${K_GOOD}`)).status).toBe(403);
  });
  it("ни ?o=, ни ?k= — 404; ключ не той формы — 404; задания нет — 404", async () => {
    expect((await get("")).status).toBe(404);
    expect((await get("?k=short")).status).toBe(404);
    state.access = undefined;
    expect((await get(`?k=${K_GOOD}`)).status).toBe(404);
  });
  it("по ?k= — только картинка: PDF и снятый файл — 404, превью не отдаём", async () => {
    state.row = { ...IMG, mime: "application/pdf", input: "in.pdf" };
    expect((await get(`?k=${K_GOOD}`)).status).toBe(404);
    state.row = { ...IMG, inputGone: true };
    expect((await get(`?k=${K_GOOD}`)).status).toBe(404);
  });
  it("ключ владельца ?o= — как было: снятый файл → превью", async () => {
    expect((await get(`?o=${OWN}`)).type).toBe("image/jpeg");
    state.row = { ...IMG, inputGone: true };
    expect(await get(`?o=${OWN}`)).toMatchObject({ status: 200, type: "image/webp" });
  });
});

describe("кружки листа = строки с номером и точкой", () => {
  const cell = { v: null, yellow: false, why: null, src: null };
  const row = (n: number, extra: object) => ({ n, name: `R${n}`, outside: false, cells: { dlina: cell, shirina: cell, ploshchad: cell }, ...extra });
  it("строка без точки (из слов человека) и без номера — без кружка; порядок строк", () => {
    const rows = [row(0, { metka: "2", pt: [100, 200] }), row(1, {}), row(2, { metka: "5" }), row(3, { metka: "1а", pt: [0, 1000] })];
    expect(listMarks({ rows } as never)).toEqual([{ metka: "2", x: 100, y: 200 }, { metka: "1а", x: 0, y: 1000 }]);
  });
  it("место кружка — kr (код поставил внутрь комнаты), без kr — сама точка подписи; kr без точки подписи — без кружка", () => {
    const rows = [row(0, { metka: "6", pt: [211, 611], kr: [212, 612] }), row(1, { metka: "2", pt: [676, 274] }), row(2, { metka: "3", kr: [1, 1] })];
    expect(listMarks({ rows } as never)).toEqual([{ metka: "6", x: 212, y: 612 }, { metka: "2", x: 676, y: 274 }]);
  });
  it("радиус кружка страницы = радиус, по которому код выбирал место (rules/nomera.json → kruzhok)", () => {
    const R = JSON.parse(readFileSync(join(process.cwd(), "tools/floorplan/etazhi/rules/nomera.json"), "utf8")).kruzhok;
    expect([KRUZHOK_R_DOLYA, KRUZHOK_R_MIN_PX]).toEqual([R.r_dolya, R.r_min_px]);
  });
});
