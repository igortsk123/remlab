// Z177-n99г: номера файлов db/init идут без дублей — два «103-…» накатываются «по алфавиту», порядок случайный (сводка сборки a1, 29.12).
import { readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

describe("db/init: номера миграций", () => {
  it("у каждого номера ровно один файл", () => {
    const files = readdirSync(join(process.cwd(), "db/init")).filter((f) => /^\d{3}-.+\.sql$/.test(f));
    const byNum = new Map<string, string[]>();
    for (const f of files) {
      const n = f.slice(0, 3);
      byNum.set(n, [...(byNum.get(n) ?? []), f]);
    }
    const dups = [...byNum].filter(([, v]) => v.length > 1).map(([n, v]) => `${n}: ${v.join(", ")}`);
    expect(dups, "переименуйте один из файлов в следующий свободный номер").toEqual([]);
  });
});
