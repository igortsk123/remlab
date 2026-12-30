// Z177-n56ф п.1 (галочка «Письма, когда пакет кончается», /lk/podpiska): квадрат 20×20 на телефоне сам меньше 44,
// но целью нажатия служит вся строка — ярлык 301×182 (квадрат + подпись + подсказка в одном <label>).
// Решение d1 (по слову c2 «оставить/сделать ≥44»): ОСТАВИТЬ, а то, что делает строку целью, закрепить тестом:
// подпись и подсказка — пропсы того же Checkbox (не отдельный текст рядом), а Checkbox рендерит их внутри ярлыка.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const read = (p: string) => readFileSync(p, "utf8");

describe("Z177-n56ф: галочка подписки — цель нажатия вся строка", () => {
  it("в Подписке подпись и подсказка переданы в сам Checkbox", () => {
    const src = read("components/lk/PodpiskaView.tsx");
    const blok = src.slice(src.indexOf('aria-label="Уведомления"'));
    const cb = blok.slice(blok.indexOf("<Checkbox"), blok.indexOf("/>", blok.indexOf("hint=")) + 2);
    expect(cb).toMatch(/^<Checkbox/);
    expect(cb).toMatch(/label="Письма, когда пакет кончается"/);
    expect(cb).toMatch(/hint=\{/);
  });

  it("Checkbox кладёт квадрат, подпись и подсказку внутрь одного ярлыка AriaCheckbox", () => {
    const src = read("components/base/checkbox/checkbox.tsx");
    const telo = src.slice(src.indexOf("export const Checkbox"));
    const otkr = telo.indexOf("<AriaCheckbox");
    const zakr = telo.indexOf("</AriaCheckbox>");
    expect(otkr).toBeGreaterThan(-1);
    expect(zakr).toBeGreaterThan(otkr);
    const vnutri = telo.slice(otkr, zakr);
    expect(vnutri).toMatch(/<CheckboxBase/);
    expect(vnutri).toMatch(/\{label && <p/);
    expect(vnutri).toMatch(/\{hint && \(/);
  });
});
