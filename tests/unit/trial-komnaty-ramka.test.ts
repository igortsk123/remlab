// План try-ramka-kvartiry-01, Ш2 (T-20261205-23): рамка покупателя — сторона сервера без базы. Документ несёт `ramkaNuzhna` и размер листа; пока рамка нужна, система
// «Далее» не жмёт (`komnatyAutoGo`); «Далее» принимает рамку `oblast` только целиком в листе. Экрана ещё нет; правило воркера выкл по умолчанию.
// Задание на настоящей Postgres — `_trial-komnaty-db.ts` («рамка покупателя»).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { KOMNATY_OBLAST_MAX, trialKomnatyDoc, trialKomnatyGoIn, trialOblast, type TrialKomnatyDoc } from "@/contracts/trial";
import { chooseByHuman, komnatyAutoGo, ramkaNuzhna } from "@/lib/trial/komnaty-auto";
import { needKvartira, needOblast, oblastOk } from "@/lib/trial/repo-komnaty";

const cell = { v: 3.2, yellow: false, why: null, src: "plan" as const };
const DOC = {
  v: 1 as const, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell, shirina: cell, ploshchad: cell } }],
  total: { name: "Общая площадь", cell, living: null }, asks: [],
};
const RAMKA = { ...DOC, ramkaNuzhna: true as const, ramkaList: { w: 400, h: 300 } };
const doc = (o: Record<string, unknown>) => trialKomnatyDoc.parse({ ...DOC, ...o }) as TrialKomnatyDoc;
const GO = { k: "K".repeat(22), request_id: "go-00000001", pravki: [] };

describe("рамка покупателя: документ Э2", () => {
  it("контракт: ramkaNuzhna — только true, ramkaList — целые положительные; старый документ без них принимается и ключей не получает", () => {
    expect(trialKomnatyDoc.parse(RAMKA)).toMatchObject({ ramkaNuzhna: true, ramkaList: { w: 400, h: 300 } });
    const old = trialKomnatyDoc.parse(DOC);
    expect("ramkaNuzhna" in old || "ramkaList" in old).toBe(false);
    expect(trialKomnatyDoc.safeParse({ ...DOC, ramkaNuzhna: false }).success).toBe(false);                    // признак только «true», как vyborNuzhen
    for (const bad of [{ w: 0, h: 300 }, { w: 400.5, h: 300 }, { w: -1, h: 3 }, { w: 400 }, { w: KOMNATY_OBLAST_MAX + 1, h: 3 }]) {
      expect(trialKomnatyDoc.safeParse({ ...RAMKA, ramkaList: bad }).success).toBe(false);
    }
  });

  it("система «Далее» не жмёт, пока нужна рамка; без рамки — как раньше (авто при выключенном показе)", () => {
    expect(komnatyAutoGo(doc({}), false)).toBe(true);                                                          // −контроль: рамки нет — авто «Далее»
    expect(komnatyAutoGo(doc(RAMKA), false)).toBe(false);                                                      // нужна — ждём покупателя
    expect(komnatyAutoGo(doc(RAMKA), true)).toBe(false);                                                       // показ включён — ждали и раньше
    expect(komnatyAutoGo(null, false)).toBe(true);                                                              // нет документа — как было
    expect(ramkaNuzhna(doc(RAMKA))).toBe(true);
    expect(ramkaNuzhna(doc({}))).toBe(false);
    expect(ramkaNuzhna(null)).toBe(false);
  });

  it("рамка и выбор квартиры независимы: оба ждут человека", () => {
    const d = { vyborNuzhen: true, kvartiry: [{ apt: 1 }, { apt: 2 }], ramkaNuzhna: true } as unknown as TrialKomnatyDoc;
    expect(chooseByHuman(d)).toBe(true);
    expect(komnatyAutoGo(d, false)).toBe(false);
    expect(komnatyAutoGo({ ...d, vyborNuzhen: undefined } as unknown as TrialKomnatyDoc, false)).toBe(false);   // только рамка — тоже ждём
    expect(needKvartira({ ...d, vyborNuzhen: undefined } as unknown as TrialKomnatyDoc, undefined)).toBe(false); // рамка квартиру выбирать не заставляет
  });
});

describe("рамка покупателя: «Далее» (контракт и проверка)", () => {
  it("формат: четыре целых ≥ 0, x0 < x1, y0 < y1; поле необязательное", () => {
    expect(trialKomnatyGoIn.parse(GO).oblast).toBeUndefined();
    expect(trialKomnatyGoIn.parse({ ...GO, oblast: [10, 20, 300, 250] }).oblast).toEqual([10, 20, 300, 250]);
    expect(trialOblast.safeParse([0, 0, 1, 1]).success).toBe(true);
    for (const bad of [[5, 5, 5, 10], [10, 5, 5, 10], [5, 10, 20, 10], [5, 10, 20, 5], [-1, 0, 5, 5], [0.5, 0, 5, 5], [0, 0, 5], [0, 0, 5, 5, 5], "0,0,5,5", null, {},
      [0, 0, 5, KOMNATY_OBLAST_MAX + 1], [0, 0, "5", 5], [0, 0, NaN, 5], [0, 0, Infinity, 5]]) {
      expect(trialKomnatyGoIn.safeParse({ ...GO, oblast: bad }).success, JSON.stringify(bad)).toBe(false);
    }
  });

  it("need_oblast: рамка нужна, а её нет; рамка не нужна — не требуется", () => {
    expect(needOblast(doc(RAMKA), undefined)).toBe(true);
    expect(needOblast(doc(RAMKA), [0, 0, 10, 10])).toBe(false);
    expect(needOblast(doc({}), undefined)).toBe(false);                                                         // −контроль: выкл — «Далее» как раньше
    expect(needOblast(null, undefined)).toBe(false);
  });

  it("bad_oblast: в пределах листа (включая границу) — да; за ним, без размера листа и когда рамку не просили — нет", () => {
    const d = doc(RAMKA);
    expect(oblastOk(d, [0, 0, 400, 300])).toBe(true);
    expect(oblastOk(d, [20, 30, 380, 290])).toBe(true);
    expect(oblastOk(d, [0, 0, 401, 300])).toBe(false);
    expect(oblastOk(d, [0, 0, 400, 301])).toBe(false);
    expect(oblastOk(d, [500, 500, 600, 600])).toBe(false);
    expect(oblastOk(doc({ ramkaNuzhna: true }), [0, 0, 10, 10])).toBe(false);                                  // размера нет — проверить нечем
    expect(oblastOk(doc({}), [0, 0, 10, 10])).toBe(false);                                                      // рамку не просили
    expect(oblastOk(null, [0, 0, 10, 10])).toBe(false);
  });
});

describe("рамка покупателя: проводка в коде", () => {
  const src = (p: string) => readFileSync(p, "utf8");
  it("claim отдаёт oblast только если он есть и по форме; «Далее» кладёт его в komnaty_pravki; сверка не теряет ramkaNuzhna", () => {
    const worker = src("lib/trial/repo-worker.ts");
    expect(worker).toContain("trialOblast.safeParse(go?.oblast)");
    expect(worker).toContain("...(ob.success ? { oblast: ob.data } : {})");
    const komnaty = src("lib/trial/repo-komnaty.ts");
    expect(komnaty).toContain("...(inp.oblast !== undefined ? { oblast: inp.oblast } : {})");
    const err = (e: string) => komnaty.indexOf(`error: "${e}" }`, komnaty.indexOf("export async function goKomnaty"));
    expect([err("need_kvartira"), err("bad_kvartira"), err("bad_row"), err("need_oblast"), err("bad_oblast")].every((i) => i > 0)).toBe(true);
    expect(err("need_kvartira") < err("bad_row") && err("bad_row") < err("need_oblast") && err("need_oblast") < err("bad_oblast")).toBe(true);   // порядок: квартира → правки → рамка
    const accept = komnaty.slice(komnaty.indexOf("export async function acceptWorkerKomnaty"), komnaty.indexOf("export async function sverkaKomnaty"));
    expect(accept).toContain("komnatyAutoGo(doc, show)");                                                       // авто «Далее» — одно место, рамку знает оно
  });

  it("выключатель и условия — в tools/scout/rules/try-ramka.json (выкл), в сторожах реестра", () => {
    const r = JSON.parse(src("tools/scout/rules/try-ramka.json")) as { enabled: boolean; usloviya: { apartments_min: number; kind: string[] } };
    expect(r.enabled).toBe(false);
    expect(r.usloviya).toEqual({ apartments_min: 2, kind: ["building_floor"] });
    expect(src("tools/scout/rules/switch-settings.json")).toContain("tools/scout/rules/try-ramka.json");
    const reg = JSON.parse(src("tools/scout/rules/rule-registry.json")) as { try_rules: { rule_id: string; flag: string }[] };
    expect(reg.try_rules.find((x) => x.rule_id === "R-TRY-RAMKA-KVARTIRY")?.flag).toBe("tools/scout/rules/try-ramka.json#enabled");
  });
});
