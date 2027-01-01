// Z4075 (план Астры №1006): карточка «Конвейер» товара в кабинете — стиль, размеры, фотографии, способ создания, этап и причина.
// Проверяется логика показа (`pipelineCardView`) и отрисовка: «нет данных» не подменяется значением, устаревшее отличается от отсутствующего,
// текущий этап — первый непройденный нужный, причина не выдумывается и не дублируется.
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

(globalThis as { React?: unknown }).React = React;

const { PipelineCard, pipelineCardView, fotoText, SPOSOB_LABEL } = await import("@/components/admin/magaziny/PipelineCard");
type Data = import("@/components/admin/magaziny/PipelineCard").PipelineCardData;

const ST = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
type S = import("@/contracts/magaziny").StadiyaStatus;
const etapy = (...s: S[]) => ST.map((stadiya, i) => ({ stadiya, status: s[i] ?? "ne_doshel" }));
const OK5 = etapy("ok", "ok", "ok", "ok", "ok");

const base = (p: Partial<Data> = {}): Data => ({
  id: "12_abc-7", name: "Диван «Сканди»", freshness: "fresh", asOf: "2027-01-01T09:00:00Z",
  stil: "skandi", gabarity: { w: 210, d: 95, h: 82 }, fotografii: 5, sposob: "foto",
  etapy: etapy("ok", "ok", "net", "ne_doshel", "ne_doshel"), prichiny: [{ kod: "dims_missing", fraza: "нет размеров" }], ...p,
});
const rowOf = (d: Data, key: string) => pipelineCardView(d).rows.find((r) => r.key === key)!.value;
const html = (d: Data) => renderToStaticMarkup(createElement(PipelineCard, { data: d }));

describe("данные: нет / устарели / свежие", () => {
  it("данных нет — значения не показываются, даже если их передали; этапа и причин нет", () => {
    const v = pipelineCardView(base({ freshness: "missing" }));
    expect(v.bezDannyh).toBe(true);
    expect(v.rows.map((r) => r.value)).toEqual(["нет данных", "нет данных", "нет данных", "нет данных"]);
    expect(v.etap).toBeNull();
    expect(v.prichiny).toEqual([]);
    expect(v.headline).toBe("Данных по конвейеру нет");
    const h = html(base({ freshness: "missing" }));
    expect(h).not.toContain("data-stages");
    expect(h).not.toContain("нет размеров");
    expect(h).not.toContain("210");
  });

  it("устарели — значения видны, сверху пометка с датой; свежие — без пометки", () => {
    const v = pipelineCardView(base({ freshness: "stale" }));
    expect(v.ustarelo).toBe(true);
    expect(v.ustareloNote).toBe("Данные устарели: подготовлены 01.01.2027");
    expect(v.bezDannyh).toBe(false);
    expect(rowOf(base({ freshness: "stale" }), "gabarity")).toBe("210 × 95 × 82");
    expect(html(base({ freshness: "stale" }))).toContain('data-testid="pipeline-ustarelo"');
    expect(pipelineCardView(base()).ustareloNote).toBeNull();
    expect(html(base())).not.toContain("pipeline-ustarelo");
  });

  it("устарели и даты нет — пометка без даты", () => {
    expect(pipelineCardView(base({ freshness: "stale", asOf: null })).ustareloNote).toBe("Данные устарели");
  });
});

describe("строки: стиль, размеры, фотографии, способ", () => {
  it("полные данные", () => {
    const d = base();
    expect(rowOf(d, "stil")).toBe("сканди");
    expect(rowOf(d, "gabarity")).toBe("210 × 95 × 82");
    expect(rowOf(d, "fotografii")).toBe("5 фотографий");
    expect(rowOf(d, "sposob")).toBe("перенос с фото");
    expect(rowOf(base({ sposob: "biblioteka" }), "sposob")).toBe("из библиотеки");
    expect(SPOSOB_LABEL.foto).not.toBe(SPOSOB_LABEL.biblioteka);
  });

  it("пусто — честные слова, а не выдуманное значение", () => {
    const d = base({ stil: null, gabarity: null, fotografii: null, sposob: null });
    expect(rowOf(d, "stil")).toBe("не оценён");
    expect(rowOf(d, "gabarity")).toBe("нет данных");
    expect(rowOf(d, "fotografii")).toBe("нет данных");
    expect(rowOf(d, "sposob")).toBe("не выбран");
  });

  it("ноль фотографий — это «0 фотографий», а не «нет данных»", () => {
    expect(rowOf(base({ fotografii: 0 }), "fotografii")).toBe("0 фотографий");
  });

  it("склонение: 1, 2, 4, 5, 11, 12, 21, 22, 111, 1 000", () => {
    const w = (n: number) => fotoText(n);
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 111, 112].map(w)).toEqual([
      "1 фотография", "2 фотографии", "4 фотографии", "5 фотографий", "11 фотографий", "12 фотографий", "14 фотографий",
      "21 фотография", "22 фотографии", "25 фотографий", "111 фотографий", "112 фотографий",
    ]);
    expect(w(1000).replace(/\s/g, " ")).toBe("1 000 фотографий"); // разделитель тысяч в `num` — неразрывный пробел
  });

  it("неизвестный стиль показывается как пришёл, не пропадает", () => {
    expect(rowOf(base({ stil: "brutalizm" as never }), "stil")).toBe("brutalizm");
  });
});

describe("текущий этап и причина", () => {
  it("первый непройденный нужный этап; «не нужна» пропускается", () => {
    const v = pipelineCardView(base({ etapy: etapy("ok", "ne_nuzhno", "zhdet", "ne_doshel", "ne_doshel"), prichiny: [] }));
    expect(v.etap).toMatchObject({ index: 2, name: "Габариты", status: "zhdet" });
    expect(v.etap!.text).toBe("Этап 3 из 5 · Габариты · в работе");
    expect(v.gotovo).toBe(false);
    expect(v.stuck).toBe(false);
    expect(v.headline).toBe("Этап 3 из 5 · Габариты · в работе");
  });

  it("этап «не дошёл» после пройденных — он текущий", () => {
    const v = pipelineCardView(base({ etapy: etapy("ok", "ok", "ok", "ok", "ne_doshel"), prichiny: [] }));
    expect(v.etap).toMatchObject({ index: 4, name: "Модель", status: "ne_doshel" });
  });

  it("все пройдены — «Готово», причины не показываются даже если переданы", () => {
    const v = pipelineCardView(base({ etapy: OK5 }));
    expect(v.gotovo).toBe(true);
    expect(v.etap).toMatchObject({ index: 4, name: "Модель" });
    expect(v.prichiny).toEqual([]);
    expect(v.headline).toBe("Готово: все этапы пройдены");
    expect(html(base({ etapy: OK5 }))).not.toContain("нет размеров");
  });

  it("«не нужна» на последнем месте не мешает готовности", () => {
    expect(pipelineCardView(base({ etapy: etapy("ok", "ok", "ok", "ok", "ne_nuzhno") })).gotovo).toBe(true);
  });

  it("остановлен на этапе «не прошёл»: заголовок и причины, повторы по коду убраны", () => {
    const d = base({ prichiny: [{ kod: "dims_missing", fraza: "нет размеров" }, { kod: "dims_missing", fraza: "нет размеров" }, { kod: "photo_collage", fraza: "на фото коллаж" }] });
    const v = pipelineCardView(d);
    expect(v.stuck).toBe(true);
    expect(v.headline).toBe("Остановлен: Габариты");
    expect(v.prichiny.map((p) => p.kod)).toEqual(["dims_missing", "photo_collage"]);
    expect(v.prichinaText).toBeNull();
    const h = html(d);
    expect(h).toContain("нет размеров");
    expect(h).toContain("на фото коллаж");
    expect(h.match(/нет размеров/g)).toHaveLength(1);
  });

  it("остановлен, а причины нет — «причина не указана», её не выдумываем", () => {
    const v = pipelineCardView(base({ prichiny: [] }));
    expect(v.stuck).toBe(true);
    expect(v.prichinaText).toBe("причина не указана");
    expect(html(base({ prichiny: [] }))).toContain('data-testid="pipeline-prichina-net"');
  });

  it("в работе и причин нет — «причина не указана» не пишем (не остановлен)", () => {
    const v = pipelineCardView(base({ etapy: etapy("ok", "zhdet"), prichiny: [] }));
    expect(v.prichinaText).toBeNull();
    expect(html(base({ etapy: etapy("ok", "zhdet"), prichiny: [] }))).not.toContain("pipeline-prichina-net");
  });

  it("этапы не по порядку или не пять — этап не показываем", () => {
    const four = pipelineCardView(base({ etapy: etapy("ok", "ok", "ok", "ok").slice(0, 4) }));
    expect(four.etap).toBeNull();
    expect(four.headline).toBe("Этапы не получены");
    const swapped = base({ etapy: [...OK5].reverse() });
    expect(pipelineCardView(swapped).etap).toBeNull();
    expect(html(swapped)).not.toContain("data-stages");
  });
});

describe("отрисовка", () => {
  it("название, номер, ряд из пяти значков, строки", () => {
    const h = html(base());
    expect(h).toContain("Диван «Сканди»");
    expect(h).toContain("12_abc-7");
    expect(h).toContain("data-stages");
    expect(h.match(/role="img"/g)).toHaveLength(5);
    for (const k of ["stil", "gabarity", "fotografii", "sposob"]) expect(h).toContain(`pipeline-row-${k}`);
    expect(h).toContain("Остановлен: Габариты");
  });

  it("названия нет — прочерк", () => {
    expect(html(base({ name: null }))).toContain("—");
  });

  it("на этапе в работе заголовок не повторяется вторым текстом", () => {
    const h = html(base({ etapy: etapy("ok", "zhdet"), prichiny: [] }));
    expect(h.match(/Этап 2 из 5/g)).toHaveLength(1);
  });
});
