// Z177 n34: окно «Корректировка» шлёт ключ повтора (один на открытие окна, новый — после записи), ручка передаёт его в addAdjust.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ADJUST_KEY_RE, ADJUST_REPLAY_SEC } from "@/lib/admin/nachisleniya";

const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

describe("«Корректировка»: ключ повтора", () => {
  it("окно: ключ в теле, один на окно, после записи — новый; ошибка ключ не меняет", () => {
    const d = src("components/lk/NachisleniyaDialogs.tsx");
    expect(d).toContain('{ action: "adjust", qty, reason, key: key.current }');
    expect(d).toContain("const key = useRef<string>(newKey());");
    expect(d.indexOf("key.current = newKey();")).toBeGreaterThan(d.indexOf('{ action: "adjust", qty, reason, key: key.current }'));
    const err = d.slice(d.indexOf('{ action: "adjust"'), d.indexOf("key.current = newKey();"));
    expect(err).not.toContain("newKey()");
  });
  it("ручка передаёт ключ; ключ — 8–64 знака, окно без ключа — 10 с", () => {
    expect(src("app/api/admin/partners/[id]/nachisleniya/route.ts")).toContain("addAdjust(id, b.qty, b.reason, adminActorOfRequest(req), b.key)");
    expect(ADJUST_KEY_RE.test("abcdefgh")).toBe(true);
    expect(ADJUST_KEY_RE.test("short")).toBe(false);
    expect(ADJUST_KEY_RE.test("a".repeat(65))).toBe(false);
    expect(ADJUST_KEY_RE.test("bad key!!")).toBe(false);
    expect(ADJUST_REPLAY_SEC).toBe(10);
  });
});
