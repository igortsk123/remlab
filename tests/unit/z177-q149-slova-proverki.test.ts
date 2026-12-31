import { describe, expect, it, vi } from "vitest";

// Z177-q149: имя экрана для людей — «Проверка подключения»: метка служебного ключа (видна администратору компании в списке ключей) и первая строка
// уведомления поддержке не говорят «Проверка API». Без базы: рабочие модули подменены там, где они открывают соединение.
vi.mock("@/lib/trial/sql", () => ({ rows: async () => [] }));

import { PROVERKA_KEY_LABEL } from "@/lib/lk/api-proverka";
import { notifyText } from "@/lib/lk/support-report";
import { tekst } from "@/lib/lk/api-proverka-teksty";

const body = { call: { method: "POST", path: "/api/partner/v1/plans" }, status: 201 } as unknown as Parameters<typeof notifyText>[2];

describe("Z177-q149: слова «Проверка подключения»", () => {
  it("метка служебного ключа — «Проверка подключения (тест-сайт)», без «API»", () => {
    expect(PROVERKA_KEY_LABEL).toBe("Проверка подключения (тест-сайт)");
    expect(PROVERKA_KEY_LABEL).not.toMatch(/API/);
  });

  it("уведомление поддержке начинается «Отчёт из «Проверки подключения» №…»", () => {
    const t = notifyText(7, { id: "p1", name: "ООО Тест" }, body, "31.12.2026 09:00");
    expect(t.split("\n")[0]).toBe("Отчёт из «Проверки подключения» №7");
    expect(t).not.toMatch(/Проверки API/);
  });

  it("метка ключа и заголовок экрана говорят одно и то же слово", () => {
    expect(PROVERKA_KEY_LABEL.startsWith(tekst("screen.title", "ru"))).toBe(true);
  });
});
