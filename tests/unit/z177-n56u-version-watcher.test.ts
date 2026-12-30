// Z177-n56у (d1, проход Safari): сторож версии не шлёт /api/health при уходе со страницы — только когда страницу видно.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { kogdaVidno } from "@/components/VersionWatcher";

const g = globalThis as { document?: unknown };
const byl = g.document;
afterEach(() => { g.document = byl; });

describe("VersionWatcher: проверка версии только при видимой странице", () => {
  it("страница скрыта (уход, сворачивание) — запроса нет", () => {
    g.document = { visibilityState: "hidden" };
    const check = vi.fn();
    kogdaVidno(check)();
    expect(check).not.toHaveBeenCalled();
  });

  it("страницу видно (возврат на вкладку, фокус) — проверка идёт", () => {
    g.document = { visibilityState: "visible" };
    const check = vi.fn();
    kogdaVidno(check)();
    expect(check).toHaveBeenCalledTimes(1);
  });

  it("сторож вешает на focus и visibilitychange именно этот обработчик, интервал 60 с остался", () => {
    const src = readFileSync(join(process.cwd(), "components/VersionWatcher.tsx"), "utf8");
    expect(src).toMatch(/const onFocus = kogdaVidno\(/);
    expect(src).toMatch(/addEventListener\("focus", onFocus\)/);
    expect(src).toMatch(/addEventListener\("visibilitychange", onFocus\)/);
    expect(src).toMatch(/setInterval\(check, 60_000\)/);
  });
});
