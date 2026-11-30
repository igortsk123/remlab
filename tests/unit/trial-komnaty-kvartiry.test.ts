// Переключатель квартир на Э2 (совет 106 § 3.4): документ несёт экран каждой квартиры, «Далее» — номер выбранной, правки сверяются с её экраном.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { KOMNATY_KVARTIR_MAX, trialKomnatyDoc, trialKomnatyGoIn, type TrialKomnatyDoc } from "@/contracts/trial";
import { textOf } from "@/lib/trial/i18n";
import { fitDocOf, needKvartira, pravkiFit } from "@/lib/trial/repo-komnaty";
import { docOfKvartira, kvartiryOf } from "@/lib/trial/komnaty-kvartiry";

const cell = { v: 3.2, yellow: false, why: null, src: "plan" as const };
const row = (n: number, name: string, apt: number) => ({ n, name, outside: false, cells: { dlina: cell, shirina: cell, ploshchad: cell }, apt });
const ekran = (rows: ReturnType<typeof row>[]) => ({
  v: 1 as const, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows, total: { name: "Общая площадь", cell, living: null }, asks: [], apartments: 2, manyApts: true,
});
const K1 = ekran([row(0, "Кухня", 1), row(1, "Комната", 1), row(2, "Коридор", 1)]);
const K2 = ekran([row(0, "Кухня", 2), row(1, "Комната", 2)]);
const DOC = { ...K2, sajt: null, sverka: null, kvartira: 2, kvartiry: [{ apt: 1, summa: 29.9, doc: K1 }, { apt: 2, summa: 25.5, doc: K2 }] };
const GO = { k: "K".repeat(22), request_id: "go-00000001", pravki: [] };
const pr = (stroka: number) => ({ stroka, pole: "dlina" as const, bylo: null, stalo: 4, vremya: "2026-11-29T10:00:00.000Z" });

describe("переключатель квартир на Э2", () => {
  it("контракт: экраны квартир 2…предел, без вложенных; старый документ без них принимается", () => {
    const d = trialKomnatyDoc.parse(DOC);
    expect(d.kvartiry?.map((v) => v.apt)).toEqual([1, 2]);
    expect(trialKomnatyDoc.parse(K2).kvartiry).toBeUndefined();
    expect(trialKomnatyDoc.safeParse({ ...DOC, kvartiry: [DOC.kvartiry[0]] }).success).toBe(false);                     // одна — не выбор
    expect(trialKomnatyDoc.safeParse({ ...DOC, kvartiry: Array.from({ length: KOMNATY_KVARTIR_MAX + 1 }, (_, i) => ({ apt: i + 1, summa: 1, doc: K1 })) }).success).toBe(false);
    const vlozh = trialKomnatyDoc.parse({ ...DOC, kvartiry: [{ apt: 1, summa: 1, doc: { ...K1, kvartiry: DOC.kvartiry } }, DOC.kvartiry[1]] });
    expect("kvartiry" in vlozh.kvartiry![0]!.doc).toBe(false);                                                                  // вложенные отбрасываются
  });

  it("предел вариантов = правило воркера (kvartira-vybor.json: variantov_max) — один источник", () => {
    const R = JSON.parse(readFileSync(join(process.cwd(), "tools/floorplan/labels_try/kvartira-vybor.json"), "utf8")) as { variantov_max: number };
    expect(KOMNATY_KVARTIR_MAX).toBe(R.variantov_max);
  });

  it("«Далее»: kvartira — по желанию, 1…20; без неё тело как раньше", () => {
    expect(trialKomnatyGoIn.parse(GO)).toEqual(GO);
    expect(trialKomnatyGoIn.parse({ ...GO, kvartira: 1 }).kvartira).toBe(1);
    for (const bad of [0, 21, 1.5, "1"]) expect(trialKomnatyGoIn.safeParse({ ...GO, kvartira: bad }).success).toBe(false);
  });

  it("страница: по умолчанию — квартира воркера, выбор — экран этой квартиры, общее для листа — из документа", () => {
    const doc = trialKomnatyDoc.parse({ ...DOC, sverka: "Сверяем с листом…" }) as TrialKomnatyDoc;
    expect(kvartiryOf(doc)).toEqual({ list: [{ apt: 1, summa: 29.9 }, { apt: 2, summa: 25.5 }], def: 2, nuzhen: false });
    const s1 = docOfKvartira(doc, 1);
    expect(s1.rows.map((r) => r.name)).toEqual(["Кухня", "Комната", "Коридор"]);
    expect(s1.sverka).toBe("Сверяем с листом…");
    expect(docOfKvartira(doc, null)).toBe(doc);
    expect(docOfKvartira(doc, 7)).toBe(doc);
  });

  it("−контроль: без вариантов, одна квартира или квартира по умолчанию не среди вариантов — переключателя нет", () => {
    expect(kvartiryOf(trialKomnatyDoc.parse(K2))).toBeNull();
    expect(kvartiryOf(trialKomnatyDoc.parse({ ...DOC, kvartira: 3 }))).toBeNull();
    expect(kvartiryOf(trialKomnatyDoc.parse({ ...DOC, kvartira: undefined }))).toBeNull();
  });

  it("сервер: правки сверяются с экраном выбранной квартиры; квартиры нет на экране — null (422)", () => {
    const doc = trialKomnatyDoc.parse(DOC) as TrialKomnatyDoc;
    expect(pravkiFit(fitDocOf(doc, 1), [pr(2)])).toBe(true);           // строка 2 есть только у квартиры 1
    expect(pravkiFit(fitDocOf(doc, undefined), [pr(2)])).toBe(false);  // −контроль: без выбора — экран по умолчанию (2 строки)
    expect(fitDocOf(doc, 3)).toBeNull();
    expect(fitDocOf(trialKomnatyDoc.parse(K2) as TrialKomnatyDoc, 1)).toBeNull();   // переключателя не было — выбор не принимается
    expect(fitDocOf(doc, undefined)).toBe(doc);
  });

  it("слова RU/EN: строка с числом квартир, кнопка с номером", () => {
    const ru = textOf("ru").komnaty;
    const en = textOf("en").komnaty;
    expect(ru.manyAptsVybor(2)).toBe("На планировке 2 квартиры — выберите вашу или опишите в комментарии, как её найти");
    expect(ru.manyAptsVybor(4)).toMatch(/^На планировке 4 квартиры/);
    expect(en.manyAptsVybor(3)).toMatch(/^The plan shows 3 apartments/);
    expect([ru.kvartiraN(2), en.kvartiraN(2)]).toEqual(["Квартира 2", "Apartment 2"]);
    expect(ru.kvartiryLabel).not.toBe(en.kvartiryLabel);
  });

  it("ни одна не совпала с площадью объявления (vyborNuzhen): по умолчанию не выбрано, «Далее» без выбора — 422 need_kvartira", () => {
    const doc = trialKomnatyDoc.parse({ ...DOC, kvartira: undefined, vyborNuzhen: true }) as TrialKomnatyDoc;
    expect(kvartiryOf(doc)).toEqual({ list: [{ apt: 1, summa: 29.9 }, { apt: 2, summa: 25.5 }], def: null, nuzhen: true });
    expect(needKvartira(doc, undefined)).toBe(true);
    expect(needKvartira(doc, 1)).toBe(false);
    expect(pravkiFit(fitDocOf(doc, 1), [pr(2)])).toBe(true);                       // выбрал — правки к его экрану
    expect(needKvartira(trialKomnatyDoc.parse(DOC) as TrialKomnatyDoc, undefined)).toBe(false);   // −контроль: совпала — выбор не обязателен
    expect(needKvartira(trialKomnatyDoc.parse({ ...K2, vyborNuzhen: true }) as TrialKomnatyDoc, undefined)).toBe(false);   // без переключателя — нечего выбирать
    expect(trialKomnatyDoc.safeParse({ ...DOC, vyborNuzhen: false }).success).toBe(false);   // признак только «true»
    const ru = textOf("ru").komnaty;
    const en = textOf("en").komnaty;
    expect(ru.manyAptsNikakaya).toBe("Ни одна квартира не совпала с площадью объявления — выберите вашу");
    expect(en.manyAptsNikakaya).toMatch(/^None of the apartments matches the listing area/);
    expect(ru.kvartiraNuzhna).not.toBe(en.kvartiraNuzhna);
  });
});
