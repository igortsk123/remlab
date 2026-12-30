import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ПАКЕТ НА ПРОД, первый день (Z177-n87, приёмка a8 v6.5): то, что код читает, а контейнер сайта без строки в compose не получит.
// Без ADMIN_OWNER_PHONES никто не владелец — кнопки отметки в «Админ → Каталог» и колонка «Наш канал» молчат (404);
// без тома /var/lib/remlab-dannye «Админ → Каталог» пуст («Снимка ещё нет»). Прод и стенд — одинаково.
// Строка ADMIN_OWNER_PHONES — ОДНА (её добавил n82; повтор в compose = два источника правды, a8 03:16).
const FILES = ["docker-compose.yml", "infra/test-env/compose.yml"] as const;

describe("compose: переменные и том пакета первого дня", () => {
  for (const f of FILES) {
    const text = readFileSync(f, "utf8");
    const lines = text.split("\n").map((l) => l.trim());
    it(`${f}: ADMIN_OWNER_PHONES приходит из .env, по умолчанию пусто, строка ОДНА`, () => {
      expect(lines.filter((l) => l.startsWith("- ADMIN_OWNER_PHONES="))).toHaveLength(1);
      expect(lines).toContain("- ADMIN_OWNER_PHONES=${ADMIN_OWNER_PHONES:-}");
    });
    it(`${f}: снимки каталога — том только для чтения`, () => {
      expect(lines).toContain("- /var/lib/remlab-dannye:/var/lib/remlab-dannye:ro");
    });
  }
  it("ADMIN_OWNER_PHONES стоит рядом с ADMIN_PHONES (владелец — подмножество администраторов)", () => {
    const l = readFileSync("docker-compose.yml", "utf8").split("\n").map((x) => x.trim());
    const a = l.indexOf("- ADMIN_PHONES=${ADMIN_PHONES:-}");
    const b = l.indexOf("- ADMIN_OWNER_PHONES=${ADMIN_OWNER_PHONES:-}");
    expect(a).toBeGreaterThan(-1);
    expect(b).toBeGreaterThan(a);
    expect(b - a).toBeLessThanOrEqual(5);
  });
});
