import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z4606 (макет Z4600 п. 2): легенда «Путь в 3D» — три значка (✓ пройдено · ! замечание · · ещё нет) вместо пяти; строки списка — те же три значка из того же словаря.
// Точные состояния (в работе, не дошёл, не нужна, не прошёл) остаются в подсказке значка (title, aria-label) и по нажатию на телефоне.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);

const M = await import("@/components/admin/magaziny/model");
const { PathLegend, StageMark, StageRow } = await import("@/components/admin/magaziny/bits");
const { PipelineCard, pipelineCardView } = await import("@/components/admin/magaziny/PipelineCard");
const { Pill } = await import("@/components/lk/upload-bits");

type Status = keyof typeof M.STAGE_WORD;
const STATUSES = Object.keys(M.STAGE_WORD) as Status[];
const ROW = STATUSES.map((status) => ({ status }));

const legendGlyphs = (h: string): string[] => [...h.matchAll(/data-znachok-legend="([a-z_]+)"[^>]*>\s*<span[^>]*data-znachok="[a-z_]+"[^>]*><span aria-hidden="true">([^<]*)<\/span>/g)].map((m) => m[2] ?? "");
const rowGlyphs = (h: string): string[] => [...h.matchAll(/<span role="img"[^>]*><span[^>]*data-znachok="[a-z_]+"[^>]*><span aria-hidden="true">([^<]*)<\/span>/g)].map((m) => m[1] ?? "");

describe("Z4606: легенда пути — три значка", () => {
  it("легенда: ровно три значка с подписями «пройдено», «замечание», «ещё нет»; старых пяти слов нет", () => {
    const h = html(createElement(PathLegend, {}));
    expect(legendGlyphs(h)).toEqual(["✓", "!", "·"]);
    for (const w of ["пройдено", "замечание", "ещё нет"]) expect(h).toContain(w);
    for (const old of ["не прошёл", "в работе", "не дошёл", "не нужна"]) expect(h).not.toContain(old);
    expect(h).toContain("1 Выбор · 2 Загрузка · 3 Габариты · 4 Стили · 5 Модель");
  });

  it("пять состояний → три значка: прошёл ✓, не прошёл !, в работе / не дошёл / не нужна — один «·»", () => {
    expect(M.STAGE_ZNACHOK).toEqual({ ok: "ok", net: "zamechanie", zhdet: "eshche_net", ne_doshel: "eshche_net", ne_nuzhno: "eshche_net" });
    expect(rowGlyphs(html(createElement(StageRow, { stages: ROW })))).toEqual(["✓", "!", "·", "·", "·"]);
  });

  it("легенда и строки берут значки из одного словаря: каждый значок строки есть в легенде с тем же знаком и цветом", () => {
    const legend = html(createElement(PathLegend, {}));
    const inLegend = new Set(legendGlyphs(legend));
    for (const s of STATUSES) {
      const row = html(createElement(StageMark, { status: s }));
      const z = M.ZNACHOK[M.STAGE_ZNACHOK[s]];
      expect(rowGlyphs(row)).toEqual([z.glyph]);
      expect(inLegend.has(z.glyph)).toBe(true);
      expect(M.STAGE_GLYPH[s]).toBe(z.glyph);
      expect(M.STAGE_TONE[s]).toBe(z.tone);
    }
    // цвет рамки у значка в строке такой же, как у того же значка в легенде
    const cls = (h: string, key: string) => h.match(new RegExp(`class="([^"]*)" data-znachok="${key}"`))?.[1];
    for (const s of STATUSES) {
      const key = M.STAGE_ZNACHOK[s];
      expect(cls(html(createElement(StageMark, { status: s })), key)).toBe(cls(legend, key));
    }
    // и обратно: в легенде нет значка, которого не бывает в строках
    expect([...inLegend].sort()).toEqual([...new Set(STATUSES.map((s) => M.STAGE_GLYPH[s]))].sort());
  });

  it("точное слово состояния остаётся в подсказке и для экранного чтения, значок его не теряет", () => {
    const words: Record<Status, string> = { ok: "прошёл", net: "не прошёл", zhdet: "в работе", ne_doshel: "не дошёл", ne_nuzhno: "не нужна" };
    for (const s of STATUSES) {
      const h = html(createElement(StageMark, { status: s, label: "Габариты" }));
      expect(h).toContain(`aria-label="Габариты: ${words[s]}"`);
      expect(h).toContain(`title="Габариты: ${words[s]}"`);
    }
    expect(M.STAGE_WORD).toEqual(words);
  });

  it("у значка «ещё нет» цвет серый, у «замечание» красный, у «пройдено» зелёный — и в легенде, и в строках (по готовым классам, а не по словарю); жёлтого больше нет", () => {
    expect(M.ZNACHOK.ok.tone).toBe("success");
    expect(M.ZNACHOK.zamechanie.tone).toBe("error");
    expect(M.ZNACHOK.eshche_net.tone).toBe("gray");
    const legend = html(createElement(PathLegend, {}));
    const rows = html(createElement(StageRow, { stages: ROW }));
    const want: Record<string, string> = { ok: "utility-green", zamechanie: "utility-red", eshche_net: "utility-neutral" };
    for (const [key, color] of Object.entries(want)) {
      for (const h of [legend, rows]) {
        const cl = h.match(new RegExp(`class="([^"]*)" data-znachok="${key}"`))?.[1] ?? "";
        expect(cl, `значок ${key}`).toContain(color);
      }
    }
    expect(rows + legend).not.toContain("utility-yellow");
  });

  it("плашка этапа в карточке конвейера (PipelineCard) сохраняет прежние пять цветов: «в работе» — жёлтая, не серая (значок ряда на неё не влияет)", () => {
    expect(M.STAGE_PILL_TONE).toEqual({ ok: "success", net: "error", zhdet: "warning", ne_doshel: "gray", ne_nuzhno: "gray" });
    const st = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
    const d = { id: "1_a", name: "Тумба", freshness: "fresh", asOf: "2027-01-01T09:00:00Z", stil: "skandi", gabarity: { w: 1, d: 1, h: 1 }, fotografii: 1, sposob: "foto", prichiny: [],
      etapy: st.map((stadiya, i) => ({ stadiya, status: i === 2 ? "zhdet" : i < 2 ? "ok" : "ne_doshel" })) } as unknown as Parameters<typeof PipelineCard>[0]["data"];
    const card = html(createElement(PipelineCard, { data: d }));
    const headline = pipelineCardView(d).headline;
    expect(card).toContain(html(Pill({ color: "warning", children: headline })));
  });

  it("на телефоне наведения нет: нажатие на значок показывает точное слово (обработчик нажатия и место под слово есть)", () => {
    const src = readFileSync("components/admin/magaziny/bits.tsx", "utf8");
    expect(src).toContain('data-testid="stage-word"');
    expect(src).toContain("onClick");
    expect(src).toContain("stopPropagation");
    expect(src).toContain("onPointerDown={stop}");
    expect(src).toContain('addEventListener("pointerdown", away, true)');
  });
});
