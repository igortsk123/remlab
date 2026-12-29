import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { PARTNER_API_ERRORS, partnerPlanError } from "@/contracts/partner-api";
import { PARTNER_API_DOC_MD } from "@/lib/partner-api/doc-files";

// Таблица «Ошибки» в документации /partner/api (Z177-n55е): каждый код, который ручка отдаёт партнёру, есть в таблице с тем же кодом ответа,
// у каждой строки заполнены «Что случилось» и «Что делать»; страница (doc-files.ts) не отстала от docs/partner-api-v1/README.md.
const root = process.cwd();
const README = readFileSync(path.join(root, "docs/partner-api-v1/README.md"), "utf8");
const section = (md: string): string[] => {
  const s = md.split(/^## Ошибки\s*$/m)[1] ?? "";
  return s.split(/^## /m)[0]!.split("\n").filter((l) => /^\|\s*\d{3}\s*\|/.test(l));
};
const rows = section(README).map((l) => l.split("|").slice(1, -1).map((c) => c.trim()));

const walk = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]));
/** Пары «код ответа — код ошибки», записанные в коде буквально: papiFail(409, "not_ready"), Reject(415, "file_damaged"), { status: 400, error: "no_file" }. */
const emitted = (): Array<[number, string]> => {
  const files = [...walk(path.join(root, "app/api/partner/v1")), path.join(root, "lib/trial/upload.ts"), path.join(root, "lib/partner-api/prinyat.ts"), path.join(root, "lib/partner-api/http.ts")];
  const out = new Map<string, [number, string]>();
  for (const f of files.filter((x) => x.endsWith(".ts"))) {
    const t = readFileSync(f, "utf8");
    for (const m of t.matchAll(/(?:papiFail|Reject)\(\s*(\d{3}),\s*"([a-z_]+)"/g)) out.set(`${m[1]}${m[2]}`, [Number(m[1]), m[2]!]);
    for (const m of t.matchAll(/status:\s*(\d{3}),\s*error:\s*"([a-z_]+)"/g)) out.set(`${m[1]}${m[2]}`, [Number(m[1]), m[2]!]);
  }
  return [...out.values()];
};

describe("таблица ошибок в документации партнёра ↔ код", () => {
  it("таблица найдена и не короткая", () => {
    expect(rows.length).toBeGreaterThanOrEqual(25);
  });

  it("у каждой строки четыре заполненные колонки: код ответа, error, что случилось, что делать", () => {
    for (const r of rows) {
      expect(r.length, r.join(" | ")).toBe(4);
      for (const c of r) expect(c.length, r.join(" | ")).toBeGreaterThan(1);
      expect(r[2]!.length, `слишком коротко «что случилось»: ${r[1]}`).toBeGreaterThan(5);
      expect(r[3]!.length, `слишком коротко «что делать»: ${r[1]}`).toBeGreaterThan(10);
    }
  });

  it("каждая пара «код ответа + error», которую код отдаёт буквально, есть в таблице", () => {
    const pairs = emitted();
    expect(pairs.length).toBeGreaterThanOrEqual(20);
    // только для людей на /try (`!mode.partner` в lib/trial/upload.ts): партнёру этот отказ не приходит
    const TOLKO_TRY = new Set(["consent_required"]);
    for (const [status, code] of pairs.filter(([, c]) => !TOLKO_TRY.has(c))) {
      const hit = rows.find((r) => r[0] === String(status) && r[1]!.includes(`\`${code}\``));
      expect(hit, `${status} ${code} нет в таблице «Ошибки»`).toBeTruthy();
    }
  });

  it("каждый код из закрытого списка ручек (кроме stopped — он партнёру не приходит) есть в таблице", () => {
    const inTable = rows.map((r) => r[1]).join(" ");
    for (const k of Object.keys(PARTNER_API_ERRORS).filter((c) => c !== "stopped")) expect(inTable, k).toContain(`\`${k}\``);
    expect(README).toContain("Код `stopped` из нашего списка кодов вам не приходит");
  });

  it("коды отказа задания (поле error у failed) описаны отдельной таблицей", () => {
    for (const k of partnerPlanError.options) expect(README, k).toContain(`\`${k}\``);
  });

  it("страница (doc-files.ts) не отстала от README: та же таблица ошибок", () => {
    expect(section(PARTNER_API_DOC_MD).length).toBe(rows.length);
    expect(PARTNER_API_DOC_MD).toBe(README.replace(/\r\n/g, "\n").replace(/\s+$/, "") + (PARTNER_API_DOC_MD.endsWith("\n") ? "\n" : ""));
  });
});
