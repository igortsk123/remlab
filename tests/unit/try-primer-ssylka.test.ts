import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z101 (25.12, директор ❓1 б): кнопка «Посмотреть пример →» на /try вела на `/test/try-pokaz/`, а на новом проде (`caddy/Caddyfile.rem-lab`, решение Д2)
// `/test/*` закрыт — пример давал «не найдено». Ссылка обязана вести туда, что ворота нового прода отдают: путь сверяется с таблицей `caddy/rem-lab-matrix.json`.
const hero = readFileSync("components/trial/LandingHero.tsx", "utf8");
const matrix = JSON.parse(readFileSync("caddy/rem-lab-matrix.json", "utf8")) as { cases: { host: string; method: string; path: string; x: string }[] };
const m = /className=\{l\.exLink\} href=\{`([^`]+)`\}/.exec(hero);
const href = (m?.[1] ?? "").replace("${lang}", "ru");
const put = href.split("?")[0] ?? "";

describe("ссылка «Посмотреть пример» на /try", () => {
  it("найдена в разметке", () => {
    expect(href, "ссылка примера не найдена в LandingHero.tsx").not.toBe("");
  });
  it("не ведёт в закрытый на проде /test/", () => {
    expect(put.startsWith("/test/"), `${put}: на новом проде /test/* закрыт (Д2)`).toBe(false);
    expect(matrix.cases.some((c) => c.host === "site" && c.method === "GET" && c.path.startsWith("/test/try-pokaz") && c.x === "404"), "таблица ворот должна по-прежнему закрывать /test/try-pokaz/").toBe(true);
  });
  it("путь примера новый прод отдаёт (не 404 в таблице ворот)", () => {
    const c = matrix.cases.find((x) => x.host === "site" && x.method === "GET" && x.path === put);
    expect(c, `путь ${put} не описан в rem-lab-matrix.json`).toBeTruthy();
    expect(c?.x).not.toBe("404");
  });
  it("пример открывается без опроса стиля и на языке экрана", () => {
    expect(href).toContain("quiz=0");
    expect(hero).toContain("lang=${lang}");
  });
});
