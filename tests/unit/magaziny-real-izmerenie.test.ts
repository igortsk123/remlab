import { describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleFidy, handleKarta, handleMagaziny, handleTovary } from "@/lib/admin/magaziny/handlers";
import { readMagaziny, readTovary, resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Z177-n59 (очередь n95): ручки на НАСТОЯЩЕМ снимке c3 — числа в ХОД. Только с REAL_SNAPSHOT_DIR (вне репозитория), иначе пропуск.
// Печатает строки «ЗАМЕР …»; падает только на неверной форме ответа, расхождении числа товаров или времени одной ручки > 10 с.
const DIR = process.env.REAL_SNAPSHOT_DIR;
const get = (u: string) => new Request(`https://x.test${u}`);
const ms = async <T,>(f: () => Promise<T>): Promise<[T, number]> => {
  const t = performance.now();
  const r = await f();
  return [r, Math.round(performance.now() - t)];
};

describe.skipIf(!DIR)("настоящий снимок c3 — замер ручек", () => {
  it("список магазинов, фиды, товары (страница, фильтр, CSV), карточка: форма, числа, время", async () => {
    resetSnapshotCache();
    const m = (await readMagaziny(DIR!))!;
    const base = Date.parse(m.sdelano) + 3_600_000;
    const d = { isAdmin: async () => true, dir: DIR!, now: base };
    const lines: string[] = [];
    const slow: string[] = [];
    const note = (what: string, t: number) => { lines.push(`${what} ${t} мс`); if (t > 10_000) slow.push(what); };

    const [rl, tl] = await ms(() => handleMagaziny(get("/"), d));
    const list = magaziniOtvet.parse(await rl.json());
    note(`список магазинов (${list.magaziny.length} шт.)`, tl);

    const karantin: string[] = [];
    let rows = 0, bad = 0, withCard = 0, csvBytes = 0, fidyCount = 0, filtered = 0;
    for (const mag of m.magaziny) {
      const mid = String(mag.mid);
      const [rf, tf] = await ms(() => handleFidy(get("/"), mid, d));
      const f = fidyOtvet.parse(await rf.json());
      fidyCount += f.fidy.length;
      note(`фиды ${mag.magazin}`, tf);
      const t = await readTovary(mag.mid, DIR!);
      if (!t) continue;
      rows += t.tovary.length;
      bad += t.bad;
      const [rt, tt] = await ms(() => handleTovary(get("/"), mid, d));
      const page = tovaryOtvet.parse(await rt.json());
      expect(page.vsego, mag.magazin).toBe(mag.tovarov);
      if (mag.status === "karantin") karantin.push(` `);
      note(`товары стр.1 ${mag.magazin} (${page.vsego} шт.)`, tt);
      if (t.tovary.length >= 5000) {
        const [rc, tc] = await ms(() => handleTovary(get("/"), mid, d, true));
        csvBytes += (await rc.text()).length;
        note(`CSV ${mag.magazin}`, tc);
      }
      if (t.tovary[0]) {
        const [rk, tk] = await ms(() => handleKarta(get("/"), mid, t.tovary[0]!.model_id, d));
        tovarKartaOtvet.parse(await rk.json());
        withCard++;
        if (t.tovary.length >= 5000) note(`карточка ${mag.magazin}`, tk);
      }
      filtered += page.items.length;
    }
    // eslint-disable-next-line no-console
    console.log(["ЗАМЕР снимок c3", `магазинов ${m.magaziny.length}`, `товаров ${rows}`, `битых ${bad}`, `фидов ${fidyCount}`, `карточек проверено ${withCard}`, `на страницах ${filtered}`, `в карантине (неполный фид, товары на месте): `, `CSV ${csvBytes} симв.`, ...lines].join("\n  "));
    expect(bad).toBe(0);
    expect(slow).toEqual([]);
  }, 300_000);
});
