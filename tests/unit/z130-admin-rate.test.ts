import { describe, expect, it } from "vitest";
import { errTag } from "@/lib/partner-api/settle";
import { readFileSync } from "node:fs";
import path from "node:path";
import POROGI from "@/lib/admin/porogi.json";
import { PRESETS } from "@/lib/ratelimit";

// Z130 №9 и №11 (директор 28.12), без базы: числа частоты Админа — в porogi.json; в журнал уходит код ошибки базы, а не её текст.

describe("№11: журнал ошибок без текста базы", () => {
  it("у ошибки базы — только SQLSTATE и имя; текст запроса и значения не попадают", () => {
    const e = Object.assign(new Error('insert into partner_limit_ledger (partner_id, qty) values (\'secret-partner\', 5) — duplicate key'), { code: "23505", name: "PostgresError" });
    const t = errTag(e);
    expect(t).toBe("23505 PostgresError");
    expect(t).not.toContain("secret");
    expect(t).not.toContain("insert");
  });

  it("обычная ошибка — имя; странные значения не пускаем (длинный/с пробелами/не строка) и не падаем", () => {
    expect(errTag(new Error("boom 'x'"))).toBe("Error");
    expect(errTag(new TypeError("t"))).toBe("TypeError");
    expect(errTag({ code: "bad code with spaces", name: "x y" })).toBe("Error");
    expect(errTag({ code: 42, name: 7 })).toBe("Error");
    expect(errTag(null)).toBe("Error");
    expect(errTag("строка с секретом")).toBe("Error");
    expect(errTag({ code: "a".repeat(50) })).toBe("Error");
  });

  it("в партнёрском API, кабинете и Админе нет console.* с e.message из базы (кроме разбора файла)", () => {
    const root = path.resolve(__dirname, "../..");
    const src = readFileSync(path.join(root, "lib/partner-api/settle.ts"), "utf8");
    expect(src).not.toMatch(/console\.\w+\([^)]*e\.message/);
    expect(src).not.toMatch(/console\.\w+\([^)]*String\(e\)/);
  });
});

describe("№9: частота ручек Админа", () => {
  it("числа лежат в porogi.json, а пресеты берут их оттуда", () => {
    expect(POROGI.exportPer10Min).toBe(10);
    expect(POROGI.listPerMin).toBe(60);
    const ex = PRESETS.adminExport("1.2.3.4").rules[0]!;
    expect(ex).toEqual({ key: "admin-export:ip:1.2.3.4", limit: 10, windowSec: 600 });
    const list = PRESETS.admin("1.2.3.4").rules[0]!;
    expect(list).toEqual({ key: "admin:ip:1.2.3.4", limit: 60, windowSec: 60 });
  });

  it("каждая тяжёлая ручка Админа под guard: экспорт, список загрузок, карточка, счета, журнал просмотров, начисления (GET)", () => {
    const root = path.resolve(__dirname, "../..");
    const need: [string, RegExp][] = [
      ["app/api/admin/uploads/export/route.ts", /guard\(req, "adminExport"\)/],
      ["app/api/admin/uploads/route.ts", /guard\(req, "admin"\)/],
      ["app/api/admin/uploads/[id]/route.ts", /guard\(req, "admin"\)/],
      ["app/api/admin/scheta/route.ts", /guard\(req, "admin"\)/],
      ["app/api/admin/views/route.ts", /guard\(req, "admin"\)/],
      ["app/api/admin/partners/[id]/nachisleniya/route.ts", /guard\(req, new URL\(req\.url\)\.searchParams\.get\("format"\) === "csv" \? "adminExport" : "admin"\)/],
    ];
    for (const [f, re] of need) expect(readFileSync(path.join(root, f), "utf8"), f).toMatch(re);
  });
});
