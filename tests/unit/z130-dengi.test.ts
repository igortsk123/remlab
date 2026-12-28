import { describe, expect, it, vi } from "vitest";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import {
  ACTOR_UNKNOWN, ADMIN_COOKIE, adminActorOf, adminActorOfRequest, signAdminToken, verifyAdminToken,
} from "@/lib/admin/session";
import { bigText, isBig, notifyBig, porogi } from "@/lib/admin/dengi";
import { maskPhone } from "@/lib/lk/phone";

// Z130, находки 1–2 (директор 28.12): правила без базы — «кто» в cookie входа, пороги, оповещение, и охранный тест «в журнал без кого — не пишем».

const KEY = "k".repeat(40);
const ENV = { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv;
const NOW = 1_800_000_000_000;
const PHONE = "79001234567";

describe("«кто вошёл» в cookie «Админ»", () => {
  it("с телефоном: cookie настоящая, актор — маска, полного номера в cookie нет", () => {
    const t = signAdminToken(NOW, ENV, PHONE)!;
    expect(verifyAdminToken(t, NOW + 1000, ENV)).toBe(true);
    expect(adminActorOf(t, NOW + 1000, ENV)).toBe(maskPhone(PHONE));
    expect(t).not.toContain("9001234567");
    expect(Buffer.from(t.split(".")[1]!, "base64url").toString("utf8")).not.toContain("9001234567");
  });

  it("подмена «кто» без подписи не проходит; чужая подпись — тоже; после срока — нет актора", () => {
    const t = signAdminToken(NOW, ENV, PHONE)!;
    const [until, , sig] = t.split(".");
    const forged = `${until}.${Buffer.from("+7 999 ***-**-99", "utf8").toString("base64url")}.${sig}`;
    expect(verifyAdminToken(forged, NOW, ENV)).toBe(false);
    expect(adminActorOf(forged, NOW, ENV)).toBeNull();
    expect(adminActorOf(t, NOW + 3 * 3600_000, ENV)).toBeNull();
    expect(adminActorOf(signAdminToken(NOW, { TRIAL_OWN_KEY: "z".repeat(40) } as unknown as NodeJS.ProcessEnv, PHONE), NOW, ENV)).toBeNull();
  });

  it("прежняя cookie без телефона ещё действует и пишется как «вход без телефона»; новая и прежняя с одним сроком — разные подписи", () => {
    const old = signAdminToken(NOW, ENV)!;
    expect(old.split(".")).toHaveLength(2);
    expect(verifyAdminToken(old, NOW, ENV)).toBe(true);
    expect(adminActorOf(old, NOW, ENV)).toBe(ACTOR_UNKNOWN);
    expect(signAdminToken(NOW, ENV, PHONE)!.split(".").at(-1)).not.toBe(old.split(".")[1]);
  });

  it("adminActorOfRequest: берёт актора из cookie запроса; нет cookie / чужая — «вход без телефона», не пусто", () => {
    const t = signAdminToken(Date.now(), process.env.TRIAL_OWN_KEY ? process.env : ({ ...process.env, TRIAL_OWN_KEY: KEY } as NodeJS.ProcessEnv), PHONE);
    const req = (cookie?: string) => new Request("https://x.test/api/admin/x", { headers: cookie ? { cookie } : {} });
    if (t && verifyAdminToken(t, Date.now())) expect(adminActorOfRequest(req(`${ADMIN_COOKIE}=${t}`))).toBe(maskPhone(PHONE));
    expect(adminActorOfRequest(req())).toBe(ACTOR_UNKNOWN);
    expect(adminActorOfRequest(req(`${ADMIN_COOKIE}=musor`))).toBe(ACTOR_UNKNOWN);
  });
});

describe("пороги и оповещение владельцу", () => {
  it("пороги берутся из lib/admin/porogi.json: старт 500; сломанное число — прежнее по умолчанию", () => {
    const p = porogi();
    expect(p.alertQty).toBe(500);
    expect(p.dailyQty).toBeGreaterThan(p.alertQty);
    expect(porogi({ alertQty: "много", dailyQty: -1 })).toEqual({ alertQty: 500, dailyQty: 2000 });
    expect(porogi(null)).toEqual({ alertQty: 500, dailyQty: 2000 });
    expect(porogi({ alertQty: 300, dailyQty: 900 })).toEqual({ alertQty: 300, dailyQty: 900 });
  });

  it("порог — строго «больше», по модулю", () => {
    expect(isBig(500)).toBe(false);
    expect(isBig(501)).toBe(true);
    expect(isBig(-500)).toBe(false);
    expect(isBig(-501)).toBe(true);
    expect(isBig(1)).toBe(false);
    expect(isBig(301, { alertQty: 300, dailyQty: 900 })).toBe(true);
  });

  it("текст: кто (маска), что, сколько, партнёр; длинная причина обрезана; знак есть", () => {
    const t = bigText({ actor: maskPhone(PHONE), what: "корректировка", partner: "Лофт", qty: -750, note: "я".repeat(500) });
    expect(t).toContain(maskPhone(PHONE));
    expect(t).toContain("корректировка");
    expect(t).toContain("−750");
    expect(t).toContain("Лофт");
    expect(t.length).toBeLessThan(600);
    expect(bigText({ actor: "x", what: "пакет", partner: "П", qty: 1200 })).toContain("+1");
  });

  it("notifyBig: выше порога — send вызван один раз; не выше — нет; сбой отправки не падает наружу", async () => {
    const send = vi.fn(async () => ({ message_id: 1 }));
    expect(notifyBig({ actor: "a", what: "пакет", partner: "П", qty: 500 }, send)).toBe(false);
    expect(send).not.toHaveBeenCalled();
    expect(notifyBig({ actor: "a", what: "пакет", partner: "П", qty: 501 }, send)).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
    const bad = vi.fn(async () => { throw new Error("tg down"); });
    expect(notifyBig({ actor: "a", what: "корректировка", partner: "П", qty: -900 }, bad)).toBe(true);
    await new Promise((r) => setTimeout(r, 10));   // отказ проглочен, необработанного отказа нет
    const sync = vi.fn(() => { throw new Error("sync"); });
    expect(() => notifyBig({ actor: "a", what: "пакет", partner: "П", qty: 600 }, sync as unknown as (t: string) => unknown)).not.toThrow();
  });
});

describe("охранный тест: журнал без «кто» не пишем", () => {
  const root = path.resolve(__dirname, "../..");
  const grep = (pattern: string, dirs: string[]): string[] => {
    try {
      return execFileSync("git", ["grep", "-n", "-E", pattern, "--", ...dirs], { cwd: root, encoding: "utf8" }).split("\n").filter(Boolean);
    } catch {
      return [];   // git grep: ничего не нашёл → код 1
    }
  };

  it("нигде в lib/app нет вставки в admin_audit_log без колонки actor (кроме единой auditInsert)", () => {
    const hits = grep("insert into admin_audit_log", ["lib", "app"]).filter((l) => !l.includes("lib/admin/audit.ts"));
    for (const h of hits) expect(h, "вставка в журнал без actor: " + h).toMatch(/actor/);
    const lines = grep("insert into admin_audit_log \\(action, (partner_id, )?detail\\)", ["lib", "app"]);
    expect(lines).toEqual([]);
  });

  it("каждая ручка Админа, меняющая деньги/доступ/журнал, берёт актора из cookie запроса", () => {
    const files = grep("from \"@/lib/admin/(package|nachisleniya|predely|login-access|upd|card|uploads)\"", ["app/api/admin"]).map((l) => l.split(":")[0]!);
    const uniq = [...new Set(files)].filter((f) => !f.includes("/v1/"));
    expect(uniq.length).toBeGreaterThanOrEqual(10);
    for (const f of uniq) {
      const src = readFileSync(path.join(root, f), "utf8");
      const writes = /\b(createPartner|setPackage|markPaid|addAdjust|setAccess|setPredely|setAccessPhone|issueAccessCode|updBuild|getCard|revealAgent|noteEvent|exportUploads)\(/.test(src);
      if (writes) expect(src, f).toMatch(/adminActorOfRequest\(req\)/);
    }
  });

  it("«оплачено» без счёта в lib/admin/package.ts не пропускается: ветки «цена по сетке без счёта» больше нет", () => {
    const src = readFileSync(path.join(root, "lib/admin/package.ts"), "utf8");
    expect(src).toContain("invoice_required");
    expect(src).not.toMatch(/vid === "paid" \? \(invoice \? invoice\.unit : packPrice/);
  });
});
