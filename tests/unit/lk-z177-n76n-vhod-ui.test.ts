import { describe, expect, it } from "vitest";
import { loginScreenSource, loginStepSource } from "./_lk-login-source";

// Z177-n76н (замечания c5 к входу, К-3): на 375 все кнопки-ссылки формы входа — цель касания не ниже 44 px; шаг 2 — читаемый отсчёт и текст про бота без «нажмите Start».
// Без базы и браузера: читает исходник формы (как тест «Ссылка устарела» в lk-z177-n76-db).
describe("Z177-n76н: форма входа — цели 44 и текст шага 2", () => {
  it("у каждой кнопки-ссылки (link-color) есть min-h-11", async () => {
    const src = loginScreenSource();   // Z4044: кнопки живут в общих шагах входа, не в самой форме
    // кнопки бывают в одну строку и в несколько — режем по «<Button … </Button>»
    const links = src.split("<Button").slice(1).map((c) => c.split("</Button>")[0] ?? "").filter((c) => c.includes('color="link-color"'));
    expect(links.length).toBeGreaterThanOrEqual(8);
    for (const l of links) expect(l).toContain("min-h-11");
  });

  it("шаг «код»: отсчёт обычным текстом (не блёклая неактивная кнопка), абзац отделён от заголовка, без «нажмите Start»", async () => {
    const src = loginStepSource("code");   // Z4044: шаг кода — components/lk/login/CodeStep.tsx
    expect(src).toContain("Отправить код ещё раз можно через ${sec}\\u00A0с");
    expect(src).not.toContain("isDisabled={wait > 0");
    expect(src).toContain('<p className="mt-3 ');
    expect(src).toContain("код и кнопка входа уже ждут в чате");
    expect(src).not.toContain("нажмите «Start» и «Поделиться номером» — код придёт сразу");
  });
});
