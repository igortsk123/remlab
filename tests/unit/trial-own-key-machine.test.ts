import { describe, expect, it } from "vitest";
import { TRIAL_OWN_HEADER, isMachineByKey, isOwnMachine } from "@/lib/trial/own-key";

// Кто поставил задание (владелец TG 8095, ❓152): автофото комнат — только у заданий человека; «наша машина» = верный ключ в заголовке.
const KEY = "K".repeat(40);
const env = { TRIAL_OWN_KEY: KEY, TRIAL_OWN_IPS: "203.0.113.7" } as unknown as NodeJS.ProcessEnv;
const h = (o: Record<string, string>) => new Headers(o);

describe("isMachineByKey: наша машина — только по ключу", () => {
  it("верный ключ → наша машина", () => {
    expect(isMachineByKey(h({ [TRIAL_OWN_HEADER]: KEY }), env)).toBe(true);
  });
  it("браузер владельца по адресу из TRIAL_OWN_IPS — без лимита, но это человек", () => {
    const hd = h({ "x-forwarded-for": "203.0.113.7" });
    expect(isOwnMachine(hd, env)).toBe(true);
    expect(isMachineByKey(hd, env)).toBe(false);
  });
  it("нет заголовка, чужой ключ, ключ на сервере короче 32 знаков → человек", () => {
    expect(isMachineByKey(h({}), env)).toBe(false);
    expect(isMachineByKey(h({ [TRIAL_OWN_HEADER]: "X".repeat(40) }), env)).toBe(false);
    expect(isMachineByKey(h({ [TRIAL_OWN_HEADER]: "short" }), { TRIAL_OWN_KEY: "short" } as unknown as NodeJS.ProcessEnv)).toBe(false);
  });
});
