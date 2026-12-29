import { describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleFidy, handleKarta, handleMagaziny, handleTovary } from "@/lib/admin/magaziny/handlers";
import { readMagaziny, readTovary, resetSnapshotCache } from "@/lib/admin/magaziny/snimok";
import type { ProverkaStore } from "@/lib/admin/magaziny/proverka";

/** Пустое хранилище отметок: читать нечего, писать не умеет (Z177-n99: запись — через приёмку мешей). */
const nope = async (): Promise<never> => { throw new Error("запись в этом тесте не нужна"); };
const bezZapisi = (): ProverkaStore => ({ chitat: async () => new Map(), proveren: nope, brak: nope, neBrak: nope });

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
      if (mag.status === "karantin") karantin.push(`${mag.magazin} ${page.vsego}`);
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

// Z177-n59л п.3: сверка чисел списка и ручек на настоящем снимке: «Модель есть» (сумма и по магазинам), магазины без потерь (в т.ч. при неполном фиде),
// фильтр «Модель есть» = число магазина, статус проверки (заглушка: все «ждут проверки»), второй фид, поля карточки по макету v5.
describe.skipIf(!DIR)("настоящий снимок c3 — числа и без потерь", () => {
  it("сумма «Модель есть», магазины без потерь, поля карточки", async () => {
    resetSnapshotCache();
    const m = (await readMagaziny(DIR!))!;
    const store = bezZapisi();
    const d = { isAdmin: async () => true, dir: DIR!, now: Date.parse(m.sdelano) + 3_600_000, store };
    const list = magaziniOtvet.parse(await (await handleMagaziny(get("/"), d)).json());
    const sumList = list.magaziny.reduce((s, x) => s + x.model_est, 0);
    expect(list.magaziny).toHaveLength(m.magaziny.length);
    let sumFilter = 0, sumRows = 0, sumAll = 0, karantinShops = 0, karantinLost = 0, waiting = 0, cardChecked = 0;
    const gaps = new Set<string>();
    for (const mag of m.magaziny) {
      const mid = String(mag.mid);
      const t = await readTovary(mag.mid, DIR!);
      const rows = t ? t.tovary.length : 0;
      sumAll += rows;
      sumRows += t ? t.tovary.filter((x) => x.sostoyanie === "model_est").length : 0;
      const first = tovaryOtvet.parse(await (await handleTovary(get("/"), mid, d)).json());
      const me = tovaryOtvet.parse(await (await handleTovary(get("/?sostoyanie=model_est"), mid, d)).json());
      expect(first.vsego, `${mag.magazin}: товаров в ручке = в списке`).toBe(mag.tovarov);
      expect(me.naideno, `${mag.magazin}: фильтр «Модель есть» = число магазина`).toBe(mag.sostoyaniya.model_est);
      sumFilter += me.naideno;
      const wait = tovaryOtvet.parse(await (await handleTovary(get("/?status=ozhidaet_proverki"), mid, d)).json());
      expect(wait.naideno, `${mag.magazin}: без отметок все «Модель есть» ждут проверки`).toBe(me.naideno);
      waiting += wait.naideno;
      if (mag.status === "karantin" || mag.posledniy_zapusk?.itog === "shrunk") {
        karantinShops++;
        karantinLost += mag.tovarov - first.vsego;
      }
      const f = fidyOtvet.parse(await (await handleFidy(get("/"), mid, d)).json());
      expect(f.fidov, mag.magazin).toBe(mag.fidov);
      expect(f.vtoroj_fid_ne_podklyuchen, mag.magazin).toBe(mag.fidov < 2);
      // карточка «Модель есть» — все поля макета v5; чего нет — null (экран «нет данных»), а не пропавший ключ
      const model = me.items[0];
      if (model) {
        const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), mid, model.id, d)).json()).tovar;
        for (const key of ["nazvanie", "cena", "preview", "artikul", "nalichie", "sostoyanie", "zamechanie", "prichina", "put3d", "tip", "gabarity", "stili", "stil", "nalichie_svedeniya", "status_kataloga", "fid_domain", "ssylka_sait", "ssylka_3d", "vozrast_v_etape_dnej", "status_proverki", "proverka"]) {
          expect(key in k, `${mag.magazin}: поле ${key}`).toBe(true);
          if ((k as Record<string, unknown>)[key] === null) gaps.add(key);
        }
        expect(k.status_proverki).toBe("ozhidaet_proverki");
        cardChecked++;
      }
    }
    expect(sumList).toBe(sumFilter);
    expect(sumList).toBe(sumRows);
    expect(karantinLost).toBe(0);
    // eslint-disable-next-line no-console
    console.log(["ЗАМЕР числа c3", `магазинов ${list.magaziny.length}`, `«Модель есть» по списку ${sumList}`, `по фильтру ${sumFilter}`, `по строкам снимка ${sumRows}`, `ждут проверки ${waiting}`, `товаров в снимке ${sumAll}`, `магазинов в карантине ${karantinShops}, потеряно товаров ${karantinLost}`, `карточек «Модель есть» проверено ${cardChecked}`, `поля карточки, где у первого товара null: ${[...gaps].join(", ") || "нет"}`].join(" · "));
    if (process.env.REAL_MODEL_EST_SUM) expect(sumList).toBe(Number(process.env.REAL_MODEL_EST_SUM));
  }, 300_000);
});
