import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { snimokMagaziny } from "@/contracts/magaziny";
import { buildMagaziny } from "@/lib/admin/magaziny/view";

// Z177-n54е п.3: поле `model_prinyato` из magaziny.json (c3 добавляет: привязка ready + published_3d, всего 1 324) — в списке магазинов и в итогах; нет поля — null.

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const snimok = () => snimokMagaziny.parse(JSON.parse(fs.readFileSync(path.join(FIX, "magaziny.json"), "utf8")));

describe("model_prinyato из снимка", () => {
  it("поля в снимке нет — у всех магазинов и в итогах null («нет данных», не 0)", () => {
    const r = buildMagaziny(snimok(), NOW);
    expect(r.magaziny.every((m) => m.model_prinyato === null)).toBe(true);
    expect(r.itogo.model_prinyato).toBeNull();
  });

  it("поле есть у части магазинов — берётся как есть, итог = сумма отданных, остальные null", () => {
    const s = snimok();
    s.magaziny[0]!.model_prinyato = 1000;
    s.magaziny[1]!.model_prinyato = 324;
    const r = buildMagaziny(s, NOW);
    const byId = new Map(r.magaziny.map((m) => [m.id, m.model_prinyato]));
    expect(byId.get(s.magaziny[0]!.mid)).toBe(1000);
    expect(byId.get(s.magaziny[1]!.mid)).toBe(324);
    expect(r.magaziny.filter((m) => m.model_prinyato === null)).toHaveLength(r.magaziny.length - 2);
    expect(r.itogo.model_prinyato).toBe(1324);
  });

  it("ноль принятых — это 0, а не «нет данных»", () => {
    const s = snimok();
    for (const m of s.magaziny) m.model_prinyato = 0;
    const r = buildMagaziny(s, NOW);
    expect(r.magaziny.every((m) => m.model_prinyato === 0)).toBe(true);
    expect(r.itogo.model_prinyato).toBe(0);
  });

  it("принято не больше «Модель есть» магазина — в снимке c3 так должно быть; расхождение видно в ответе, ручка его не прячет", () => {
    const s = snimok();
    s.magaziny[0]!.model_prinyato = s.magaziny[0]!.sostoyaniya.model_est + 5;
    const m = buildMagaziny(s, NOW).magaziny.find((x) => x.id === s.magaziny[0]!.mid)!;
    expect(m.model_prinyato).toBe(m.model_est + 5);
  });
});
