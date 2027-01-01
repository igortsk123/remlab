// Z3475 (план Астры №149): возраст файла снимка магазинов в /api/health — сторож отличает «старый, но непустой» от «пусто» и «не читается».
import { describe, expect, it } from "vitest";
import { ageHours, stendSignal } from "@/lib/health";

const E = { STEND_SOSTOYANIE: "1" };
const base = { labItems: async () => 188, shops: async () => 2 };

describe("возраст снимка каталога в /api/health (Z3475)", () => {
  it("ageHours — часы с десятыми; время файла в будущем — 0", () => {
    const now = Date.UTC(2027, 0, 1, 12, 0, 0);
    expect(ageHours(now, now)).toBe(0);
    expect(ageHours(now - 3_600_000, now)).toBe(1);
    expect(ageHours(now - 5_400_000, now)).toBe(1.5);
    expect(ageHours(now - 26 * 3_600_000, now)).toBe(26);
    expect(ageHours(now + 7_200_000, now)).toBe(0);
  });

  it("читатель возраста задан — поле shopsAgeH рядом со старыми полями, число магазинов как было", async () => {
    expect(await stendSignal(E, { ...base, shopsAgeH: async () => 7.5 })).toEqual({ labItems: 188, shops: 2, shopsAgeH: 7.5 });
  });

  it("читателя возраста нет — ответ прежний, без нового поля (старые сторожа и тесты не ломаются)", async () => {
    const s = await stendSignal(E, base);
    expect(s).toEqual({ labItems: 188, shops: 2 });
    expect("shopsAgeH" in (s as object)).toBe(false);
  });

  it("файла снимка нет или не читается — возраст -1, а число магазинов не трогаем", async () => {
    const boom = { ...base, shopsAgeH: async () => { throw new Error("ENOENT"); } };
    expect(await stendSignal(E, boom)).toEqual({ labItems: 188, shops: 2, shopsAgeH: -1 });
  });

  it("сигнал выключен — поля stend нет, читатель возраста не зовётся", async () => {
    let called = 0;
    const r = { ...base, shopsAgeH: async () => (called++, 1) };
    expect(await stendSignal({}, r)).toBeUndefined();
    expect(called).toBe(0);
  });
});
