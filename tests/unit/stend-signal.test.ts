// Z177-q25: сигнал «данные на стенде» в /api/health — только при STEND_SOSTOYANIE=1; числа без имён; сбой чтения — -1, а не «пусто».
import { describe, expect, it } from "vitest";
import { stendSignal } from "@/lib/health";

const ok = (labItems: number, shops: number) => ({ labItems: async () => labItems, shops: async () => shops });

describe("сигнал данных стенда (Z177-q25)", () => {
  it("выключен (по умолчанию, и на проде) — поля нет, читатели не зовутся", async () => {
    let called = 0;
    const r = { labItems: async () => (called++, 1), shops: async () => (called++, 1) };
    expect(await stendSignal({}, r)).toBeUndefined();
    expect(await stendSignal({ STEND_SOSTOYANIE: "0" }, r)).toBeUndefined();
    expect(called).toBe(0);
  });

  it("включён — два числа", async () => {
    expect(await stendSignal({ STEND_SOSTOYANIE: "1" }, ok(188, 2))).toEqual({ labItems: 188, shops: 2 });
    expect(await stendSignal({ STEND_SOSTOYANIE: "1" }, ok(0, 0))).toEqual({ labItems: 0, shops: 0 });
  });

  it("чтение упало или висит — -1 у этого числа, второе читается как есть", async () => {
    const boom = { labItems: async () => { throw new Error("db"); }, shops: async () => 2 };
    expect(await stendSignal({ STEND_SOSTOYANIE: "1" }, boom)).toEqual({ labItems: -1, shops: 2 });
  });
});
