import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { MAKET_INPUT, MAKET_TEXTS, fmtInt, percentOf, podskazka, tovarov, type PodskazkaInput, type PodskazkaView } from "./fixtures/lk/q70/podskazka";

// Z3123 (план Астры, задача 379, тип А): данные состояния «подсказка» экрана q70 «Проверка мешей». Данные собираются из известных входных чисел, результат предсказуем.

const ok = (i: Partial<PodskazkaInput> = {}): Extract<PodskazkaView, { kind: "ok" }> => {
  const v = podskazka({ ...MAKET_INPUT, ...i });
  if (v.kind !== "ok") throw new Error(`ждали ok, пришло ${v.kind}`);
  return v;
};

describe("q70 · podskazka: макет воспроизводится дословно", () => {
  it("входные числа макета (1 236 · 412 · 980 · партия 3 по 20 · страница 1) дают ровно его подписи", () => {
    const v = ok();
    expect(v.summary).toBe(MAKET_TEXTS.summary);
    expect(v.tipStatus).toBe(MAKET_TEXTS.tipStatus);
    expect(v.tipBatch).toBe(MAKET_TEXTS.tipBatch);
    expect(v.batchLabel).toBe(MAKET_TEXTS.batchLabel);
    expect(v.pager).toBe(MAKET_TEXTS.pager);
  });

  it("счётчики макета: 33 %, полоска 33%, 62 партии, партия 3 = вещи 41–60 (20 штук)", () => {
    const v = ok();
    expect([v.percent, v.barWidth, v.batchCount, v.batchFrom, v.batchTo, v.batchItems]).toEqual([33, "33%", 62, 41, 60, 20]);
  });

  it("условность макета видна: 980 «просмотрено, но не решено» больше, чем непроверенных (824), и список стоит на 1-й странице при партии 3 — оба расхождения названы", () => {
    expect(1236 - 412).toBe(824);
    expect(ok().warnings).toEqual(["seen_exceeds_unchecked", "pager_differs_from_batch"]);
  });

  it("согласованные данные — без замечаний; страница по умолчанию = партии", () => {
    const v = ok({ checked: 412, seenUndecided: 300, page: undefined });
    expect(v.warnings).toEqual([]);
    expect(v.pager).toBe("41–60 из 1 236");
    expect(ok({ seenUndecided: 824, page: 3 }).warnings).toEqual([]);                       // ровно все непроверенные — допустимо
    expect(ok({ seenUndecided: 825, page: 3 }).warnings).toEqual(["seen_exceeds_unchecked"]);
  });

  // Z3897: прежняя сверка читала выгрузку по пути под HOME и в CI молча пропускалась. Теперь эталонные строки макета — литералом прямо в тесте
  // (взяты из maket-vse/sverka-en-dannye/izvlecheno.json, ключ q70, состояние podskazka: «Проверено» / «из 1 236», подсказка-значок data-tip «Ок и Брак…»,
  // «Партия 3 из 62», data-tip партии, «1–20 из 1 236»). Они записаны отдельно от MAKET_TEXTS фикстуры — иначе сверка сравнивала бы данные сами с собой.
  // Менять — только вместе с выгрузкой макета. Числа «412» в выгрузке нет (цифра лежит в отдельном узле) — это входное число, проверяется как вход.
  const MAKET_REF = {
    summaryHead: "Проверено",
    summaryTail: "из 1 236",
    tipStatus: "«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: 980. Проверено 33 %.",
    batchLabel: "Партия 3 из 62",
    tipBatch: "В партии 20 товаров: сейчас с 41 по 60 из 1 236. «3D на сервере» — модели партии уже загружены, их можно крутить.",
    pager: "1–20 из 1 236",
  } as const;

  it("подписи макета совпадают с эталоном из выгрузки izvlecheno.json (q70 · podskazka) — литералом, без файла вне репозитория, тест не пропускается", () => {
    expect(MAKET_TEXTS.tipStatus).toBe(MAKET_REF.tipStatus);
    expect(MAKET_TEXTS.tipBatch).toBe(MAKET_REF.tipBatch);
    expect(MAKET_TEXTS.batchLabel).toBe(MAKET_REF.batchLabel);
    expect(MAKET_TEXTS.pager).toBe(MAKET_REF.pager);
    expect(MAKET_TEXTS.summary).toBe(`${MAKET_REF.summaryHead} 412 ${MAKET_REF.summaryTail}`);
    // и то, что реально выдаёт функция из входных чисел макета, — те же строки
    const v = ok();
    expect([v.summary, v.tipStatus, v.tipBatch, v.batchLabel, v.pager]).toEqual([
      `${MAKET_REF.summaryHead} 412 ${MAKET_REF.summaryTail}`, MAKET_REF.tipStatus, MAKET_REF.tipBatch, MAKET_REF.batchLabel, MAKET_REF.pager,
    ]);
  });
});

describe("q70 · podskazka: предсказуемость на других числах", () => {
  it("партии: 1236 вещей по 20 — последняя (62-я) короче: с 1 221 по 1 236, 16 товаров", () => {
    const v = ok({ batchNo: 62, page: 62 });
    expect([v.batchFrom, v.batchTo, v.batchItems]).toEqual([1221, 1236, 16]);
    expect(v.tipBatch).toBe("В партии 16 товаров: сейчас с 1 221 по 1 236 из 1 236. «3D на сервере» — модели партии уже загружены, их можно крутить.");
    expect(v.batchLabel).toBe("Партия 62 из 62");
    expect(v.pager).toBe("1 221–1 236 из 1 236");
  });

  it("первая партия: 1–20; одна вещь всего: «1 товар», партия 1 из 1", () => {
    expect(ok({ batchNo: 1, page: 1 }).tipBatch).toContain("с 1 по 20 из 1 236");
    const one = ok({ total: 1, checked: 0, seenUndecided: 0, batchNo: 1, page: 1 });
    expect(one.tipBatch.startsWith("В партии 1 товар: сейчас с 1 по 1 из 1.")).toBe(true);
    expect(one.batchLabel).toBe("Партия 1 из 1");
  });

  it("размер партии другой: 100 вещей по 30 → 4 партии, вторая — 31–60, последняя — 91–100 (10 товаров)", () => {
    const base = { total: 100, checked: 10, seenUndecided: 5, batchSize: 30 };
    expect(ok({ ...base, batchNo: 2 }).batchCount).toBe(4);
    const v2 = ok({ ...base, batchNo: 2 });
    expect([v2.batchFrom, v2.batchTo, v2.batchItems]).toEqual([31, 60, 30]);
    const v4 = ok({ ...base, batchNo: 4 });
    expect([v4.batchFrom, v4.batchTo, v4.batchItems]).toEqual([91, 100, 10]);
    expect(v4.tipBatch).toContain("В партии 10 товаров: сейчас с 91 по 100 из 100.");
  });

  it("доля: 33 % из 412/1236; 100 только когда проверено всё; 0 только когда ничего; почти-всё — 99, чуть-чуть — 1", () => {
    expect(percentOf(412, 1236)).toBe(33);
    expect(percentOf(0, 1236)).toBe(0);
    expect(percentOf(1236, 1236)).toBe(100);
    expect(percentOf(1235, 1236)).toBe(99);          // округлилось бы до 100 — но не всё проверено
    expect(percentOf(1, 1236)).toBe(1);              // округлилось бы до 0 — но уже не ноль
    expect(percentOf(618, 1236)).toBe(50);
    expect([percentOf(1, 3), percentOf(2, 3), percentOf(5, 8), percentOf(7, 8)]).toEqual([33, 67, 63, 88]);   // обычное округление: 66,7 → 67, 62,5 → 63, 87,5 → 88 (вниз дало бы 66, 62, 87)
    expect(percentOf(0, 0)).toBe(0);
    const done = ok({ checked: 1236, seenUndecided: 0, page: 3 });
    expect(done.percent).toBe(100);
    expect(done.tipStatus).toContain("Просмотрено, но не решено: 0. Проверено 100 %.");
    expect(done.barWidth).toBe("100%");
    expect(ok({ checked: 0, seenUndecided: 0, page: 3 }).tipStatus).toContain("Проверено 0 %.");
  });

  it("числа в подписях: тысячи через пробел (как в макете), без «NaN»/«undefined»/«-»", () => {
    expect([0, 7, 999, 1000, 1236, 12345, 1234567].map(fmtInt)).toEqual(["0", "7", "999", "1 000", "1 236", "12 345", "1 234 567"]);
    for (const v of [ok(), ok({ batchNo: 62, page: 62 }), ok({ checked: 0, seenUndecided: 0 })]) {
      for (const s of [v.summary, v.tipStatus, v.tipBatch, v.batchLabel, v.pager]) expect(s, s).not.toMatch(/NaN|undefined|null|Infinity|-\d/);
    }
  });

  it("«товар/товара/товаров»: 1, 2–4, 5–20, 21, 22, 25, 101, 111, 112", () => {
    expect([1, 2, 4, 5, 11, 12, 14, 20, 21, 22, 25, 101, 111, 112, 1000].map(tovarov)).toEqual([
      "1 товар", "2 товара", "4 товара", "5 товаров", "11 товаров", "12 товаров", "14 товаров", "20 товаров", "21 товар", "22 товара", "25 товаров", "101 товар", "111 товаров", "112 товаров", "1 000 товаров",
    ]);
  });

  it("одни и те же числа — один и тот же результат (без часов и случайности)", () => {
    expect(podskazka(MAKET_INPUT)).toEqual(podskazka({ ...MAKET_INPUT }));
    expect(podskazka(MAKET_INPUT)).toEqual(ok());
  });

  it("числа вход не меняют: входной объект цел", () => {
    const i = { ...MAKET_INPUT };
    const before = JSON.stringify(i);
    podskazka(i);
    expect(JSON.stringify(i)).toBe(before);
  });
});

describe("q70 · podskazka: пусто, ошибка, неверный вход", () => {
  it("мешей нет (0 всего) — состояние «пусто» с подписями макета, подсказок нет", () => {
    const v = podskazka({ total: 0, checked: 0, seenUndecided: 0, batchNo: 1, batchSize: 20 });
    expect(v).toEqual({ kind: "pusto", ...MAKET_TEXTS.pusto, tipStatus: null, tipBatch: null });
    expect(MAKET_TEXTS.pusto).toEqual({ title: "Мешей пока нет", text: "Модели появятся, когда конвейер сделает 3D.", action: "Открыть «Магазины»" });
  });

  it("список не загрузился — состояние «ошибка» с подписями макета, подсказок нет; ошибка сильнее любых чисел", () => {
    const v = podskazka({ ...MAKET_INPUT, error: true });
    expect(v).toEqual({ kind: "oshibka", ...MAKET_TEXTS.oshibka, tipStatus: null, tipBatch: null });
    expect(v.kind === "oshibka" && v.text).toBe("Сбой у нас, отметки целы. Не помогло — напишите в чат.");
    expect(podskazka({ total: 0, checked: 0, seenUndecided: 0, batchNo: 0, batchSize: 0, error: true }).kind).toBe("oshibka");
  });

  it("неверный вход — RangeError, а не «похожий» ответ", () => {
    const bad: Partial<PodskazkaInput>[] = [
      { total: -1 }, { total: 1.5 }, { total: Number.NaN }, { checked: -1 }, { checked: 1237 }, { seenUndecided: -5 }, { seenUndecided: 2.5 },
      { batchNo: 0 }, { batchNo: 63 }, { batchNo: 1.5 }, { batchSize: 0 }, { batchSize: -20 }, { page: 0 }, { page: 63 },
    ];
    for (const b of bad) expect(() => podskazka({ ...MAKET_INPUT, ...b }), JSON.stringify(b)).toThrow(RangeError);
    // сообщение называет именно то, что не так (а не случайную ошибку дальше по коду)
    expect(() => podskazka({ ...MAKET_INPUT, batchNo: 63 })).toThrow(/партия 63 вне 1…62/);
    expect(() => podskazka({ ...MAKET_INPUT, batchNo: 0 })).toThrow(/партия 0 вне 1…62/);
    expect(() => podskazka({ ...MAKET_INPUT, page: 63 })).toThrow(/страница 63 вне 1…62/);
    expect(() => podskazka({ ...MAKET_INPUT, checked: 1237 })).toThrow(/проверено \(1237\) больше, чем всего \(1236\)/);
    expect(() => fmtInt(-1)).toThrow(RangeError);
    expect(() => fmtInt(1.5)).toThrow(RangeError);
  });
});

describe("q70 · podskazka: фикстура — чистые данные", () => {
  it("исходник без сети, базы, часов, случайности и чужих импортов; настоящих людей, телефонов и ключей нет", () => {
    const src = readFileSync(path.join(process.cwd(), "tests/unit/fixtures/lk/q70/podskazka.ts"), "utf8");
    expect(src.split("\n").filter((l) => /^\s*import\s|\brequire\(|\bfetch\(/.test(l))).toEqual([]);
    expect(src).not.toMatch(/Date\.now|new Date|Math\.random|process\.env|localStorage/);
    expect(src).not.toMatch(/\+?\d[\d\s()-]{9,}\d|@[a-z0-9-]+\.[a-z]{2,}|sk-[A-Za-z0-9]{10,}|token|secret|password/i);
    const signs: string[] = [...Object.values(MAKET_TEXTS.pusto), ...Object.values(MAKET_TEXTS.oshibka)];
    expect(signs).toHaveLength(6);
    expect(signs.every((s) => s.length > 0)).toBe(true);
  });
});
