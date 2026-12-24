import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// ВКЛЮЧЕНИЕ API ПАРТНЁРОВ (приёмка a1, совет до включения). Compose передаёт app ЯВНЫЙ список `environment:` — переменной нет в списке,
// сайт её не видит: `PARTNER_API=1` в /opt/remlab/.env ничего бы не включил, а без `PARTNER_SECRET_KEY` не сохранить секрет вебхука.
// Каждая `env.PARTNER_*`, которую читает код партнёров, — в списке app значением из .env, по умолчанию пусто (выключатель — ВЫКЛ).
const compose = readFileSync("docker-compose.yml", "utf8");
const service = (name: string): string => {
  const m = new RegExp(`^  ${name}:\\n([\\s\\S]*?)(?=^  [a-z][\\w-]*:\\n|^[a-z]+:)`, "m").exec(compose);
  if (!m) throw new Error(`нет сервиса ${name} в docker-compose.yml`);
  return m[1]!;
};
const envLines = (name: string): string[] => {
  const block = service(name);
  const at = block.indexOf("    environment:");
  if (at < 0) return [];
  const out: string[] = [];
  for (const l of block.slice(at).split("\n").slice(1)) {
    if (/^    \S/.test(l)) break;
    const m = /^\s+- (.+)$/.exec(l);
    if (m) out.push(m[1]!.trim());
  }
  return out;
};
const files = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(path.join(dir, e.name)) : /\.tsx?$/.test(e.name) ? [path.join(dir, e.name)] : []));
const readByCode = (): string[] =>
  [...new Set(["lib/partner-api", "app/api/partner/v1"].flatMap(files).flatMap((f) => [...readFileSync(f, "utf8").matchAll(/\benv\.(PARTNER_[A-Z0-9_]+)/g)].map((m) => m[1]!)))].sort();

describe("docker-compose: переменные API партнёров у app", () => {
  it("код читает выключатель и ключ шифра (иначе тест ничего не доказывает)", () => {
    expect(readByCode()).toEqual(expect.arrayContaining(["PARTNER_API", "PARTNER_SECRET_KEY"]));
  });

  it("каждая env.PARTNER_* кода — у app ровно одной строкой `ИМЯ=${ИМЯ:-}`: значение из .env, по умолчанию пусто", () => {
    const app = envLines("app");
    for (const k of readByCode()) expect(app.filter((l) => l.startsWith(`${k}=`)), k).toEqual([`${k}=\${${k}:-}`]);
  });

  it("выключатель не зашит в файле: PARTNER_API=1 только словом владельца в .env; другим сервисам переменные не нужны", () => {
    expect(envLines("app").some((l) => /^PARTNER_API=1\b/.test(l))).toBe(false);
    for (const s of ["caddy", "traces-init", "imagor", "db", "mesh-receiver", "draft"]) expect(envLines(s).filter((l) => l.startsWith("PARTNER_")), s).toEqual([]);
  });
});
