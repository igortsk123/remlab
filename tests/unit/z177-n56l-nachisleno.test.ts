// Z177-n56л (d1): «осталось N из M» — M = начислено всего (пополнения + ручные «+» владельца), одно условие на все экраны.
// Было: ЛК · Лимит показывал «73 осталось из 70» (ручное «+3» в остатке есть, в размере нет); в Админе это закрыто Z177-n54ж.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { NACHISLENO, TOPUP_KINDS } from "@/lib/partner-api/limit";

const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
const raw = (x: unknown) => JSON.stringify(x);

describe("начислено всего — одно условие", () => {
  it("условие: пополнения (как TOPUP_KINDS) и ручные «+», без ручных «−»", () => {
    const s = raw(NACHISLENO);
    expect(s).toContain("kind in ('test', 'paid', 'comp')");
    expect(s).toContain("kind = 'adjust' and qty > 0");
    expect(raw(TOPUP_KINDS)).toContain("('test', 'paid', 'comp')");   // если состав пополнений сменится — поправить и NACHISLENO
  });

  it("ЛК · Лимит, окно загрузки и «Начисления» Админа берут его, а не TOPUP_KINDS", () => {
    for (const f of ["lib/lk/limit.ts", "lib/lk/plans.ts", "lib/admin/nachisleniya.ts"]) {
      const s = read(f);
      expect(s, f).toContain("${NACHISLENO}");
      expect(s, f).not.toMatch(/kind = 'adjust' and qty > 0/);   // условие не продублировано строкой
      // внутри sql`…` комментарий «//» уходит в запрос и роняет его (было при первой правке lk/limit.ts)
      for (const line of s.split("\n").filter((l) => l.includes("${NACHISLENO}"))) expect(line, f).not.toContain("//");
    }
    // API GET /limit: «total — сколько всего пополнено» (docs/partner-api-v1) — тоже с ручными «+», иначе remaining > total
    expect(read("lib/partner-api/limit.ts")).toMatch(/and \$\{NACHISLENO\}\), 0\)::int as total,/);
    expect(read("lib/lk/limit.ts")).not.toMatch(/kind in \$\{TOPUP_KINDS\}\), 0\)::int as total/);
  });
});
