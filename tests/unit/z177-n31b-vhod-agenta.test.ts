// Z177 n31б (a6): ссылка агента `/try/<id>?k=…` без сеанса кабинета — страница ведёт на вход (и после входа — на свою ссылку), а не «Нет связи с сервером».
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

describe("useTrialJob: 401 → вход", () => {
  const s = readFileSync(path.join(process.cwd(), "components/trial/useTrialJob.ts"), "utf8");
  it("401 ведёт на /lk/vhod?next=/try/<id>/open и останавливает опрос", () => {
    expect(s).toContain("else if (res.status === 401) { next = null; window.location.replace(`/lk/vhod?next=${encodeURIComponent(`/try/${id}/open`)}`); }");
    expect(s.indexOf("res.status === 401")).toBeLessThan(s.indexOf("else if (!res.ok) throw"));
  });
  it("адрес /try/<id>/open пропускает safeNext (иначе после входа человек попадёт на /lk/limit)", async () => {
    const { safeNext } = await import("@/lib/lk/next");
    expect(safeNext("/try/abcdefghijklmnopqrstuv/open")).toBe("/try/abcdefghijklmnopqrstuv/open");
  });
});
