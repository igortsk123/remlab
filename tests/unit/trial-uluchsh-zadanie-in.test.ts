// Окно Э2 улучшателя (совет 110 § 1, вариант А): воркер шлёт задание, как ушло агенту, вместе с ok/fail — кнопка «Задание» берёт его, не копию на сайте.
import { describe, expect, it } from "vitest";

import { trialUluchshIn } from "@/contracts/trial-uluchsh";

const ZAD = { shag: "uluchsh", nazvanie: "Улучшатель плохих фото (Opus)", model: "claude-opus-5-5", versiya: "A9d-6936f23d", md5: "5e1f00aa", text: "Перерисуй план" };
const ID = "AbCdEfGhIjKlMnOpQrStUv";

describe("состояние улучшателя с заданием прогона", () => {
  it("ok и fail несут задание; без задания — как раньше", () => {
    expect(trialUluchshIn.parse({ id: ID, state: "ok", zadanie: ZAD }).zadanie).toEqual(ZAD);
    expect(trialUluchshIn.parse({ id: ID, state: "fail", why: "chertezh", zadanie: ZAD }).zadanie?.versiya).toBe("A9d-6936f23d");
    expect(trialUluchshIn.parse({ id: ID, state: "ok" }).zadanie).toBeUndefined();
  });

  it("−контроль: задание при wait/off, чужой шаг, слишком длинный текст — отказ", () => {
    expect(trialUluchshIn.safeParse({ id: ID, state: "wait", zadanie: ZAD }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id: ID, state: "off", zadanie: ZAD }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id: ID, state: "ok", zadanie: { ...ZAD, shag: "labels" } }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id: ID, state: "ok", zadanie: { ...ZAD, text: "я".repeat(40_001) } }).success).toBe(false);
  });
});
