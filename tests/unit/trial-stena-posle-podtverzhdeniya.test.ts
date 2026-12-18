import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Сотня (владелец TG 7803/7839): у всех листов `confirmedAt`, и «+ Стена» пропала. Кнопка и режим «Стена» не зависят от «Подтвердить»;
// остальное Z44 (панель «Редактировать/Подтвердить», рамка) после подтверждения по-прежнему скрыто.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const line = (start: string): string => html.split("\n").find((l) => l.startsWith(start)) ?? "";

describe("«+ Стена» на подтверждённых листах", () => {
  const stena = line("const z44StenaOn=");
  const taby = line("const z44TabyOn=");

  it("условие кнопки не смотрит на confirmedAt и dorabotka_try, но требует свою правку и не встраивание", () => {
    expect(stena).not.toBe("");
    expect(stena).not.toMatch(/confirmedAt/);
    expect(stena).not.toMatch(/dorabotka_try|TOUR_EKRAN/);
    for (const part of ["TRIAL()", "!window.__EMBED", "trEditable()"]) expect(stena).toContain(part);
  });

  it("выключатель платной рамки Z44 выключен (dorabotka_try нет) — кнопка «+ Стена» есть", () => {
    const run = (tour: unknown, embed: boolean, editable: boolean): boolean => {
      const g = { __TOUR_EKRAN: tour, __EMBED: embed };
      const body = stena.replace(/^const z44StenaOn=/, "return (").replace(/;.*$/, "") + ")()";
      return new Function("window", "TRIAL", "trEditable", body)(g, () => true, () => editable) as boolean;
    };
    expect(run({}, false, true)).toBe(true);
    expect(run({ dorabotka_try: false }, false, true)).toBe(true);
    expect(run(undefined, false, true)).toBe(true);
    expect(run({ dorabotka_try: true }, false, true)).toBe(true);
    expect(run({}, true, true)).toBe(false);
    expect(run({}, false, false)).toBe(false);
  });

  it("панель Z44 (z44TabyOn) после подтверждения по-прежнему скрыта", () => {
    expect(taby).toMatch(/!\(TCF\.ed&&TCF\.ed\.confirmedAt\)/);
  });

  it("кнопка data-tr-nw и режим troNwOn идут от z44StenaOn", () => {
    expect(html).toMatch(/z44StenaOn\(\)\?`<button class="p" type="button" data-tr-nw/);
    expect(line("const troNwOn=")).toContain("z44StenaOn()");
    expect(html).not.toMatch(/z44TabyOn\(\)\?`<button class="p" type="button" data-tr-nw/);
  });
});
