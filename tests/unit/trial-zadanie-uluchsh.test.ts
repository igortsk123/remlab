// Кнопка «Задание» улучшателя (совет 110 § 1): воркер кладёт задание `uluchsh` (текст, как ушёл улучшателю A9c) в `etazhi.zadaniya` рядом с Gemini и Opus.
// Контракт принимает шаг `uluchsh`; комментарий к улучшателю — своя ручка `/uluchsh`, через общую ручку шагов он не идёт (−контроль).
import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { trialStepCommentIn, trialZadanieShag, trialZadaniya } from "@/contracts/trial";
import { splitResult } from "@/lib/trial/repo-zadaniya";

const md5 = (s: string) => createHash("md5").update(s, "utf8").digest("hex").slice(0, 8);
const z = (shag: string, text: string, versiya: string) => ({ shag, nazvanie: shag, model: "m", versiya, md5: md5(text), text });
const UL = "You redraw a bad photo of a floor plan as a clean schema.\n";

describe("задание улучшателя", () => {
  it("результат с тремя заданиями: сервер вынимает все три, улучшатель — между Gemini и Opus", () => {
    const list = [z("labels", "G", "labels7-try"), z("uluchsh", UL, "A9c-432cce77"), z("reader", "O", "P-1ef1734f")];
    const { result, zad } = splitResult({ etazhi: { verdict: "ready", zadaniya: list } });
    expect(zad.map((x) => x.shag)).toEqual(["labels", "uluchsh", "reader"]);
    expect(zad[1]!.text).toBe(UL);
    expect(result).toEqual({ etazhi: { verdict: "ready" } });
  });

  it("шаги владельца по порядку конвейера; неизвестный шаг рушит список (−контроль: без `uluchsh` в контракте пропали бы и Gemini, и Opus)", () => {
    expect(trialZadanieShag.options).toEqual(["labels", "uluchsh", "reader"]);
    expect(trialZadaniya.safeParse([z("labels", "G", "v"), z("uluchshatel", UL, "v")]).success).toBe(false);
  });

  it("комментарий к улучшателю через общую ручку шагов не принимается — у него своя ручка", () => {
    expect(trialStepCommentIn.safeParse({ shag: "uluchsh", comment: "x" }).success).toBe(false);
    expect(trialStepCommentIn.safeParse({ shag: "labels", comment: "x" }).success).toBe(true);
  });
});
