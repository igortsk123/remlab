import { describe, expect, it } from "vitest";
import { DORABOTKA_PRAVOK_MAX, trialDorabotkaStatus } from "@/contracts/trial-dorabotka";
import {
  dorabotkaEff, dorabotkaOn, dorabotkaOstalos, dorabotkaPending, dorabotkaStatus, type DorabotkaEff,
} from "@/lib/trial/dorabotka-limit";

// «Поправить рамкой» (Z44, К4): чистая арифметика лимита 2 и состояний, без базы.

describe("поправить рамкой: лимит и состояния", () => {
  it("выключатель: по умолчанию выкл, включает только TRIAL_DORABOTKA=1", () => {
    expect(dorabotkaOn({})).toBe(false);
    expect(dorabotkaOn({ TRIAL_DORABOTKA: "0" })).toBe(false);
    expect(dorabotkaOn({ TRIAL_DORABOTKA: "true" })).toBe(false);
    expect(dorabotkaOn({ TRIAL_DORABOTKA: "1" })).toBe(true);
  });

  it("состояние запроса: решение человека сильнее очереди; нет строки очереди — сбой", () => {
    expect(dorabotkaEff(null, "queued")).toBe("ochered");
    expect(dorabotkaEff(null, "running")).toBe("idet");
    expect(dorabotkaEff(null, "done")).toBe("gotovo");
    expect(dorabotkaEff(null, "failed")).toBe("sboj");
    expect(dorabotkaEff(null, null)).toBe("sboj");
    expect(dorabotkaEff("prinyato", "done")).toBe("prinyato");
    expect(dorabotkaEff("otmeneno", "failed")).toBe("otmeneno");
    expect(dorabotkaEff("vernuto", "done")).toBe("vernuto");
  });

  it("ждёт ответа системы или решения: очередь, идёт, готово; остальное — нет", () => {
    const all: DorabotkaEff[] = ["ochered", "idet", "gotovo", "sboj", "otmeneno", "prinyato", "vernuto"];
    expect(all.filter(dorabotkaPending)).toEqual(["ochered", "idet", "gotovo"]);
  });

  it("лимит: макс 2; тратят очередь/идёт/готово/принято/возвращено; не тратят сбой и отмена; суточного нет", () => {
    expect(DORABOTKA_PRAVOK_MAX).toBe(2);
    expect(dorabotkaOstalos([])).toBe(2);
    expect(dorabotkaOstalos(["ochered"])).toBe(1);
    expect(dorabotkaOstalos(["sboj", "otmeneno", "sboj"])).toBe(2);
    expect(dorabotkaOstalos(["prinyato", "vernuto"])).toBe(0);
    expect(dorabotkaOstalos(["prinyato", "gotovo", "idet"])).toBe(0);
    expect(dorabotkaOstalos(["sboj", "prinyato", "otmeneno", "idet"])).toBe(0);
  });

  it("статус страницы: состояние последнего запроса, решённые — «net»; версия зажата 0..999; проходит строгий контракт", () => {
    expect(dorabotkaStatus([], 3)).toEqual({ ostalos: 2, sostoyanie: "net", versiya: 3 });
    expect(dorabotkaStatus(["prinyato", "ochered"], 2)).toEqual({ ostalos: 0, sostoyanie: "ochered", versiya: 2 });
    expect(dorabotkaStatus(["prinyato", "sboj"], 2)).toMatchObject({ ostalos: 1, sostoyanie: "sboj" });
    expect(dorabotkaStatus(["vernuto"], 2).sostoyanie).toBe("net");
    expect(dorabotkaStatus(["otmeneno"], 1000).versiya).toBe(999);
    expect(dorabotkaStatus([], -4).versiya).toBe(0);
    for (const all of [[], ["gotovo"], ["sboj", "idet"]] as DorabotkaEff[][]) {
      expect(trialDorabotkaStatus.safeParse(dorabotkaStatus(all, 1)).success).toBe(true);
    }
  });
});
