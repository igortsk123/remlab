import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Z131-n3 п.1–2 (замечания проверки тест-сайта 28.12): на телефоне 375 кнопка кабинета слипалась с «Русский · English», а подсказка поля площади обрезалась.
// Стили — CSS-модуль; тест держит числа, чтобы правка не откатилась молча.
const css = readFileSync(join(process.cwd(), "components/trial/landing.module.css"), "utf8");
const phone = css.slice(css.indexOf("@media (max-width: 420px) {"));

describe("шапка и поле площади /try на телефоне", () => {
  it("между кнопкой кабинета и переключателем языка зазор не меньше 8px", () => {
    const m = /\.headRight\s*\{\s*gap:\s*(\d+)px/.exec(phone);
    expect(m, "в блоке до 420px нет .headRight { gap }").not.toBeNull();
    expect(Number(m![1])).toBeGreaterThanOrEqual(8);
  });

  it("кнопка кабинета ниже шапки (60px): высота ≤ 44px, но не меньше 40px для касания", () => {
    const m = /\.header \.cabinet\s*\{[^}]*min-height:\s*(\d+)px/.exec(phone);
    expect(m, "в блоке до 420px нет высоты кнопки").not.toBeNull();
    expect(Number(m![1])).toBeGreaterThanOrEqual(40);
    expect(Number(m![1])).toBeLessThanOrEqual(44);
  });

  it("подсказка поля площади на телефоне не крупнее 13px, справа место под «м²»", () => {
    const blk = /@media \(max-width: 420px\) \{ \.one \.area input \{ padding-right: (\d+)px; \} \.one \.area input::placeholder \{ font-size: (\d+)px; \} \}/.exec(css);
    expect(blk, "нет правила подсказки поля площади для телефона").not.toBeNull();
    expect(Number(blk![1])).toBeGreaterThanOrEqual(40);
    expect(Number(blk![2])).toBeLessThanOrEqual(13);
  });
});
