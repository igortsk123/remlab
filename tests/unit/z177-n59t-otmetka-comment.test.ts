import { beforeAll, describe, expect, it } from "vitest";
import { sql, type SQL } from "drizzle-orm";
import { otmetkaZapros } from "@/contracts/magaziny";
import { KOMMENT_MAX, ochistitKomment } from "@/lib/admin/magaziny/proverka";

// Z177-n59т: необязательное поле «Что не так» (comment) в POST отметки. Чистка текста — без базы; запись в решение переделки — на настоящем Postgres (TEST_DATABASE_URL, db/init до 105).
describe("ochistitKomment: «Что не так»", () => {
  it("пусто, не строка, одни пробелы → undefined", () => {
    expect(ochistitKomment(undefined)).toBeUndefined();
    expect(ochistitKomment(5)).toBeUndefined();
    expect(ochistitKomment("  \n\t ")).toBeUndefined();
    expect(ochistitKomment("<b></b>")).toBeUndefined();
  });
  it("разметка и служебные знаки убираются, пробелы сжимаются", () => {
    expect(ochistitKomment("  у дивана <script>alert(1)</script> нет\u0000 ножки\n\nслева ")).toBe("у дивана alert(1) нет ножки слева");
    expect(ochistitKomment("a < b > c")).toBe("a c");
  });
  it("длиннее 300 — обрезается (не отказ)", () => {
    const r = ochistitKomment("я".repeat(900))!;
    expect(KOMMENT_MAX).toBe(300);
    expect(r.length).toBe(300);
  });
  it("контракт: comment необязателен, action/gk прежние", () => {
    expect(otmetkaZapros.safeParse({ action: "brak", gk: "g1" }).success).toBe(true);
    expect(otmetkaZapros.safeParse({ action: "brak", gk: "g1", comment: "нет ножки" }).success).toBe(true);
    expect(otmetkaZapros.safeParse({ action: "brak", gk: "g1", comment: 5 }).success).toBe(false);
    expect(otmetkaZapros.safeParse({ action: "brak" }).success).toBe(false);
  });
});

const url = process.env.TEST_DATABASE_URL;
describe.skipIf(!url)("comment → решение переделки (Postgres)", () => {
  let st: typeof import("@/lib/admin/magaziny/proverka-store-mesh");
  let items: typeof import("@/lib/mesh-audit/repo-items");
  let d: ReturnType<typeof import("@/lib/db").db>;
  const mk = () => ({ mid: 810000 + (Date.now() % 90000), eid: `c${Date.now()}${Math.floor(Math.random() * 1000)}` });
  const one = async <T,>(q: SQL): Promise<T> => ((await d.execute(q)) as unknown as T[])[0]!;

  beforeAll(async () => {
    process.env.DATABASE_URL = url;
    d = (await import("@/lib/db")).db();
    st = await import("@/lib/admin/magaziny/proverka-store-mesh");
    items = await import("@/lib/mesh-audit/repo-items");
  });

  it("«Брак» с comment — текст в решении; без comment — comment пуст (прежнее поведение)", async () => {
    const a = mk();
    const skuA = `${a.mid}:${a.eid}`;
    await items.upsertItems([{ sku: skuA, generationKey: "g1", role: "диван", modelPath: "x/model.glb" }]);
    expect(await st.meshStore.brak(a.mid, a.eid, "+7 900 ***-**-33", "g1", "нет левой ножки")).toMatchObject({ ok: true, itog: "brak" });
    expect(await one(sql`select verdict, comment from mesh_audit_decisions where sku = ${skuA}`)).toEqual({ verdict: "redo", comment: "нет левой ножки" });

    const b = mk();
    const skuB = `${b.mid + 1}:${b.eid}x`;
    await items.upsertItems([{ sku: skuB, generationKey: "g1", role: "диван", modelPath: "x/model.glb" }]);
    expect(await st.meshStore.brak(b.mid + 1, `${b.eid}x`, "+7 900 ***-**-33", "g1")).toMatchObject({ ok: true, itog: "brak" });
    expect(await one(sql`select verdict, comment from mesh_audit_decisions where sku = ${skuB}`)).toEqual({ verdict: "redo", comment: null });
  });
});
