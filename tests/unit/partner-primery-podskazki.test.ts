import { describe, expect, it } from "vitest";
import { LK_ITEMS } from "@/components/lk/menu";
import { PARTNER_API_ERRORS } from "@/contracts/partner-api";
import { LANGS, fileText } from "@/lib/partner-api/primery-koda";

// Z177-n55о, живая сверка на стенде (a15, 30.12): подсказка при 401 в примерах называет раздел кабинета. Раздела «Ключи и секрет» в кабинете нет —
// страница ключей называется как пункт меню; подсказка в КАЖДОМ из пяти языков должна совпадать с ним, иначе партнёр ищет несуществующую кнопку.
describe("подсказка про ключ в примерах кода называет настоящий раздел кабинета", () => {
  const punkt = LK_ITEMS.find((i) => i.href === "/lk/klyuchi")?.label;

  it("у страницы ключей есть название в меню", () => {
    expect(punkt).toBeTruthy();
  });

  // Живая сверка 30.12: фраза `no_webhook` говорила «его задаёт remont-lab при подключении», а адрес партнёр задаёт сам, в кабинете (инструкция, таблица ошибок).
  it("no_webhook: фраза ответа API ведёт в тот же раздел кабинета, что и инструкция", () => {
    expect(PARTNER_API_ERRORS.no_webhook).toContain(`«${punkt}» → «Адрес для сообщений»`);
    expect(PARTNER_API_ERRORS.no_webhook).not.toMatch(/задаёт remont-lab/);
  });

  for (const l of LANGS) {
    it(`${l.tab}: «Проверьте ключ в кабинете → «<пункт меню>»»`, () => {
      const t = fileText(l.id);
      expect(t).toContain(`Проверьте ключ в кабинете → «${punkt}»`);
      expect(t).not.toContain("Ключи и секрет");
    });
  }
});
