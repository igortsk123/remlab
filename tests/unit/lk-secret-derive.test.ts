import { createHmac } from "node:crypto";
import { describe, expect, it } from "vitest";
import { ADMIN_TTL_MS, signAdminToken, verifyAdminToken } from "@/lib/admin/session";
import { codeHash } from "@/lib/lk/login-code";
import { LK_TTL_MS, signLkToken, verifyLkToken } from "@/lib/lk/session";
import { codeKey, derive, ownerSecret } from "@/lib/secret-derive";

// Один секрет на всё (дыра 4 проверки API r11, Z130): ключи подписей — производные от `TRIAL_OWN_KEY` по делам; коды партнёров — на своём `LK_CODE_KEY`.
// Значение подписи кода без `LK_CODE_KEY` НЕ меняется: константа ниже посчитана по коду ДО правки (HMAC-SHA256, ключ — 40 × «k», сообщение `lk-code|7|123456`).

const env = (o: Record<string, string>) => o as unknown as NodeJS.ProcessEnv;
const OWN = "k".repeat(40);
const OWN2 = "n".repeat(40);
const CODE_KEY = "c".repeat(40);
const NOW = 1_800_000_000_000;
const LEGACY_HASH = "0cd5d6e8d28a0cc30247f0bc6868836abab921e1e5fe74d27b644b4fcdc16e26";

describe("коды входа партнёров: подпись", () => {
  it("без LK_CODE_KEY подпись та же, что была до правки (прежние коды в базе работают)", () => {
    expect(codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN }))).toBe(LEGACY_HASH);
    expect(codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: "" }))).toBe(LEGACY_HASH);
  });

  it("с LK_CODE_KEY подпись не зависит от ключа владельца: смена ключа владельца кодов не ломает", () => {
    const before = codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: CODE_KEY }));
    const after = codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN2, LK_CODE_KEY: CODE_KEY }));
    expect(before).not.toBeNull();
    expect(after).toBe(before);
    expect(before).toBe(createHmac("sha256", CODE_KEY).update("lk-code|7|123456").digest("hex"));
    expect(before).not.toBe(LEGACY_HASH);
  });

  it("без LK_CODE_KEY смена ключа владельца подпись меняет (поэтому LK_CODE_KEY ставят ДО смены)", () => {
    expect(codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN2 }))).not.toBe(LEGACY_HASH);
  });

  it("LK_CODE_KEY задан, но короче 32 знаков — вход кодом закрыт, а не тихо на другом ключе", () => {
    expect(codeHash(7, "123456", env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: "short" }))).toBeNull();
    expect(codeKey(env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: "short" }))).toBeNull();
  });

  it("нет ни того, ни другого ключа — пропуска нет ни у кого", () => {
    expect(codeHash(7, "123456", env({}))).toBeNull();
    expect(codeHash(7, "123456", env({ TRIAL_OWN_KEY: "short" }))).toBeNull();
  });

  it("LK_CODE_KEY без ключа владельца работает сам по себе; код другого сотрудника и другой код — другая подпись", () => {
    const e = env({ LK_CODE_KEY: CODE_KEY });
    expect(codeHash(7, "123456", e)).not.toBeNull();
    expect(codeHash(8, "123456", e)).not.toBe(codeHash(7, "123456", e));
    expect(codeHash(7, "123457", e)).not.toBe(codeHash(7, "123456", e));
  });
});

describe("ключи подписи cookie — производные по делам", () => {
  it("у каждого дела свой ключ; ни один не равен ключу владельца и не содержит его", () => {
    const a = derive("admin-session", env({ TRIAL_OWN_KEY: OWN }))!;
    const l = derive("lk-session", env({ TRIAL_OWN_KEY: OWN }))!;
    expect(a).toMatch(/^[0-9a-f]{64}$/);
    expect(l).toMatch(/^[0-9a-f]{64}$/);
    expect(a).not.toBe(l);
    expect(a).not.toBe(OWN);
    expect(l).not.toBe(OWN);
    expect(a).not.toContain(OWN);
    expect(codeKey(env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: CODE_KEY }))).not.toBe(a);
  });

  it("ключ определён ключом владельца: тот же — тот же; другой — другой; короче 32 или нет — null", () => {
    expect(derive("lk-session", env({ TRIAL_OWN_KEY: OWN }))).toBe(derive("lk-session", env({ TRIAL_OWN_KEY: OWN })));
    expect(derive("lk-session", env({ TRIAL_OWN_KEY: OWN2 }))).not.toBe(derive("lk-session", env({ TRIAL_OWN_KEY: OWN })));
    expect(derive("lk-session", env({ TRIAL_OWN_KEY: "short" }))).toBeNull();
    expect(derive("admin-session", env({}))).toBeNull();
    expect(ownerSecret(env({ TRIAL_OWN_KEY: OWN }))).toBe(OWN);
    expect(ownerSecret(env({ TRIAL_OWN_KEY: "short" }))).toBeNull();
  });

  it("cookie, подписанная по-старому (сам ключ владельца), больше не принимается: ни «Админ», ни кабинет", () => {
    const e = env({ TRIAL_OWN_KEY: OWN });
    const adminUntil = String(NOW + ADMIN_TTL_MS);
    const oldAdmin = `${adminUntil}.${createHmac("sha256", OWN).update(`lk-admin|${adminUntil}`).digest("hex")}`;
    expect(verifyAdminToken(oldAdmin, NOW, e)).toBe(false);
    const lkUntil = String(NOW + LK_TTL_MS);
    const oldLk = `5.${lkUntil}.${createHmac("sha256", OWN).update(`lk-staff|5|${lkUntil}`).digest("hex")}`;
    expect(verifyLkToken(oldLk, NOW, e)).toBeNull();
  });

  it("cookie «Админ» подписана ключом дела `admin-session`, кабинета — `lk-session`: чужим ключом дела подпись не проходит", () => {
    const e = env({ TRIAL_OWN_KEY: OWN });
    const admin = signAdminToken(NOW, e)!;
    const [until, sig] = admin.split(".");
    expect(sig).toBe(createHmac("sha256", derive("admin-session", e)!).update(`lk-admin|${until}`).digest("hex"));
    const forged = `${until}.${createHmac("sha256", derive("lk-session", e)!).update(`lk-admin|${until}`).digest("hex")}`;
    expect(verifyAdminToken(forged, NOW, e)).toBe(false);
    const lk = signLkToken(5, NOW, e)!;
    const [id, lkUntil, lkSig] = lk.split(".");
    expect(lkSig).toBe(createHmac("sha256", derive("lk-session", e)!).update(`lk-staff|${id}|${lkUntil}`).digest("hex"));
    const forgedLk = `${id}.${lkUntil}.${createHmac("sha256", derive("admin-session", e)!).update(`lk-staff|${id}|${lkUntil}`).digest("hex")}`;
    expect(verifyLkToken(forgedLk, NOW, e)).toBeNull();
  });

  it("смена ключа владельца обрывает cookie «Админ» и кабинета (так и задумано), а коды партнёров при LK_CODE_KEY остаются", () => {
    const before = env({ TRIAL_OWN_KEY: OWN, LK_CODE_KEY: CODE_KEY });
    const after = env({ TRIAL_OWN_KEY: OWN2, LK_CODE_KEY: CODE_KEY });
    expect(verifyAdminToken(signAdminToken(NOW, before), NOW, after)).toBe(false);
    expect(verifyLkToken(signLkToken(5, NOW, before), NOW, after)).toBeNull();
    expect(codeHash(5, "000111", after)).toBe(codeHash(5, "000111", before));
  });
});
