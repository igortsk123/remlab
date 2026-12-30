// Z177-n56р: журнал партнёра — в колонке «Что» слова, а не сырые коды (было «login.success», «api_key.created»…).
// Сверка с кодом ЗАПИСИ: каждый код, который пишется в admin_audit_log с партнёром, имеет подпись; новый код без подписи — красный.
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { viewAction } from "@/lib/admin/card-view";
import { ZHURNAL_CHTO } from "@/lib/admin/zhurnal-partnera";

const read = (f: string) => readFileSync(f, "utf8");
const files = (d: string) => (readdirSync(d, { recursive: true }) as string[]).filter((f) => /\.tsx?$/.test(f)).map((f) => `${d}/${f}`);
const all = (re: RegExp, src: string) => [...src.matchAll(re)].map((m) => m[1]!);

describe("журнал партнёра: подпись у каждого кода записи", () => {
  const kody = new Set<string>();
  for (const f of [...files("app"), ...files("lib")]) for (const k of all(/auditInsert\(\s*"([a-z_.]+)"/g, read(f))) kody.add(k);
  for (const k of all(/audit\(\s*"([a-z_.]+)"/g, read("lib/lk/company.ts"))) kody.add(k);
  const union = /export type AccessEventName = ([^;]+);/.exec(read("lib/access/events.ts"))?.[1] ?? "";
  for (const k of all(/"([a-z_.]+)"/g, union)) kody.add(k);
  for (const f of [...files("lib/admin"), ...files("lib/subscription"), ...files("app/api/admin")]) for (const k of all(/"((?:partner|subscription)\.[a-z_.]+)"/g, read(f))) kody.add(k);

  it("коды нашлись (сверка не пустая): доступ, кабинет, партнёр", () => {
    for (const k of ["login.success", "api_key.created", "lk.company", "lk.staff.add", "partner.invoice", "partner.stop", "subscription.cancel", "subscription.change", "subscription.statement.file"]) expect(kody.has(k), k).toBe(true);
  });

  it("каждый код, кроме просмотров загрузок (у них «Просмотр»/«Выгрузка»), подписан словами", () => {
    const bez = [...kody].filter((k) => viewAction(k) === null && !ZHURNAL_CHTO[k]);
    expect(bez).toEqual([]);
  });

  it("подписи — по-русски, без кода внутри", () => {
    for (const [k, v] of Object.entries(ZHURNAL_CHTO)) {
      expect(v, k).toMatch(/^[А-ЯЁ]/);
      expect(v, k).not.toMatch(/[a-z]+\.[a-z]/);
    }
    expect(ZHURNAL_CHTO["login.success"]).toBe("Вход в кабинет");
  });
});
