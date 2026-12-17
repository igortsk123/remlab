import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// «ПОПРАВИТЬ РАМКОЙ» НА САЙТЕ (Z44, владелец TG 7034). Compose передаёт app ЯВНЫЙ список `environment:` — ключа нет в списке, сайт его не видит
// (ручки и страница тура остались бы выключены). Значение — в самом файле, не из .env (`${…}` без значения даст пустую строку, если .env не обновили).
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
  const rest = block.slice(at).split("\n").slice(1);
  const out: string[] = [];
  for (const l of rest) {
    if (/^    \S/.test(l)) break;
    const m = /^\s+- (.+)$/.exec(l);
    if (m) out.push(m[1]!.trim());
  }
  return out;
};

describe("docker-compose: выключатель «Поправить рамкой»", () => {
  it("у app TRIAL_DORABOTKA=1 значением в файле (воркер берёт правки с К5в), ровно один раз", () => {
    const hit = envLines("app").filter((l) => l.startsWith("TRIAL_DORABOTKA="));
    expect(hit).toEqual(["TRIAL_DORABOTKA=1"]);
  });

  it("читателей флага в compose больше нет: другим сервисам он не нужен (воркер /try — юнит pakardev, не compose)", () => {
    for (const s of ["caddy", "traces-init", "imagor", "db", "mesh-receiver", "draft"]) {
      expect(envLines(s).filter((l) => l.startsWith("TRIAL_DORABOTKA"))).toEqual([]);
    }
  });
});
