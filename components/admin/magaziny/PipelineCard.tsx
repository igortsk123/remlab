// Карточка «Конвейер» одного товара в кабинете (план Астры №1006, раздел «Связь с конвейером»): стиль, размеры, число фотографий, способ создания модели,
// текущий этап и причина остановки. Кабинет только ПОКАЗЫВАЕТ то, что отдали №7 (магазин, размеры, стиль, фото, причины отказа) и №2 (способ создания, этап):
// сам размеры не считает, стиль не определяет, модель не принимает. Чего нет — «нет данных», а не выдуманное значение.
// Логика — в чистой `pipelineCardView` (проверяется тестом), вид — тонкая обёртка над ней. Подписи и цвета — из `model.ts`, новых цветов нет.
// Входные данные — `PipelineCardData`: их соберёт чтение подготовленного состояния (план №1003, различает «данных нет» и «данные устарели»).

import { cx } from "@/utils/cx";
import { Pill, StageRow } from "@/components/admin/magaziny/bits";
import { STAGES, STAGE_WORD, STAGE_PILL_TONE, STIL_LABEL, dash, num } from "@/components/admin/magaziny/model";
import { STADII, type Stadiya, type StadiyaStatus, type Stil } from "@/contracts/magaziny";

/** Способ создания модели: с фотографии товара или из библиотеки (решает №2, кабинет только показывает). */
export type PipelineMethod = "foto" | "biblioteka";

/** Свежесть подготовленных данных: есть и свежие · есть, но устарели · данных нет вовсе (это не «всё хорошо» и не «ноль»). */
export type PipelineFreshness = "fresh" | "stale" | "missing";

export type PipelineCardData = {
  /** Номер товара (`<mid>_<внешний номер>`). */
  id: string;
  name: string | null;
  freshness: PipelineFreshness;
  /** Когда данные подготовлены (ISO), для подписи «устарели». */
  asOf: string | null;
  stil: Stil | null;
  /** Размеры, см. */
  gabarity: { w: number; d: number; h: number } | null;
  fotografii: number | null;
  sposob: PipelineMethod | null;
  /** Пять этапов пути в порядке конвейера. */
  etapy: readonly { stadiya: Stadiya; status: StadiyaStatus }[];
  prichiny: readonly { kod: string; fraza: string }[];
};

export const SPOSOB_LABEL: Record<PipelineMethod, string> = { foto: "перенос с фото", biblioteka: "из библиотеки" };

export type PipelineCardView = {
  /** Нет подготовленных данных — значения ниже не показываются, даже если их передали. */
  bezDannyh: boolean;
  ustarelo: boolean;
  /** Подпись про устаревшие данные (`null` — данные свежие или их нет). */
  ustareloNote: string | null;
  rows: { key: "stil" | "gabarity" | "fotografii" | "sposob"; label: string; value: string }[];
  /** Текущий этап: первый, что не пройден и нужен; `null` — этапы не получены; `gotovo` — все пройдены. */
  etap: { index: number; name: string; status: StadiyaStatus; text: string } | null;
  gotovo: boolean;
  /** Причины остановки; пустой список при `stuck` = «причина не указана» (подпись в `prichinaText`). */
  prichiny: { kod: string; fraza: string }[];
  stuck: boolean;
  prichinaText: string | null;
  headline: string;
};

/** Число фотографий со склонением: 1 фотография, 2 фотографии, 5 фотографий. */
export function fotoText(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  const w = m10 === 1 && m100 !== 11 ? "фотография" : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "фотографии" : "фотографий";
  return `${num(n)} ${w}`;
}

const NO_DATA = "нет данных";

/** Этапы приходят ровно пять и по порядку конвейера; иначе им нельзя верить — этап не показываем. */
function etapyOk(d: PipelineCardData): boolean {
  return d.etapy.length === STADII.length && STADII.every((s, i) => d.etapy[i]?.stadiya === s);
}

function ustareloNote(asOf: string | null): string {
  return asOf ? `Данные устарели: подготовлены ${asOf.slice(0, 10).split("-").reverse().join(".")}` : "Данные устарели";
}

export function pipelineCardView(d: PipelineCardData): PipelineCardView {
  if (d.freshness === "missing") {
    return { bezDannyh: true, ustarelo: false, ustareloNote: null, rows: rowsOf(null), etap: null, gotovo: false, prichiny: [], stuck: false, prichinaText: null, headline: "Данных по конвейеру нет" };
  }
  const rows = rowsOf(d);
  if (!etapyOk(d)) {
    return { bezDannyh: false, ustarelo: d.freshness === "stale", ustareloNote: d.freshness === "stale" ? ustareloNote(d.asOf) : null, rows, etap: null, gotovo: false, prichiny: [], stuck: false, prichinaText: null, headline: "Этапы не получены" };
  }
  const index = d.etapy.findIndex((e) => e.status !== "ok" && e.status !== "ne_nuzhno");
  const gotovo = index < 0;
  const i = gotovo ? STADII.length - 1 : index;
  const status = d.etapy[i]!.status;
  const name = STAGES[i]!;
  const etap = { index: i, name, status, text: gotovo ? `${name} · ${STAGE_WORD.ok}` : `Этап ${i + 1} из ${STADII.length} · ${name} · ${STAGE_WORD[status]}` };
  const seen = new Set<string>();
  const prichiny = gotovo ? [] : d.prichiny.filter((p) => (seen.has(p.kod) ? false : (seen.add(p.kod), true))).map((p) => ({ kod: p.kod, fraza: p.fraza }));
  const stuck = !gotovo && status === "net";
  const prichinaText = stuck && prichiny.length === 0 ? "причина не указана" : null;
  return {
    bezDannyh: false,
    ustarelo: d.freshness === "stale",
    ustareloNote: d.freshness === "stale" ? ustareloNote(d.asOf) : null,
    rows,
    etap,
    gotovo,
    prichiny,
    stuck,
    prichinaText,
    headline: gotovo ? "Готово: все этапы пройдены" : stuck ? `Остановлен: ${name}` : etap.text,
  };
}

function rowsOf(d: PipelineCardData | null): PipelineCardView["rows"] {
  return [
    { key: "stil", label: "Стиль", value: d === null ? NO_DATA : d.stil ? (STIL_LABEL[d.stil] ?? d.stil) : "не оценён" },
    { key: "gabarity", label: "Размеры, см", value: d?.gabarity ? `${d.gabarity.w} × ${d.gabarity.d} × ${d.gabarity.h}` : NO_DATA },
    { key: "fotografii", label: "Фотографии", value: d?.fotografii == null ? NO_DATA : fotoText(d.fotografii) },
    { key: "sposob", label: "Способ создания", value: d === null ? NO_DATA : d.sposob ? SPOSOB_LABEL[d.sposob] : "не выбран" },
  ];
}

/** Карточка конвейера одного товара. */
export function PipelineCard({ data, className }: { data: PipelineCardData; className?: string }) {
  const v = pipelineCardView(data);
  const tone = v.etap ? STAGE_PILL_TONE[v.etap.status] : "gray";
  return (
    <section className={cx("overflow-hidden rounded-2xl border border-secondary bg-primary shadow-xs", className)} data-testid="pipeline-card" aria-label="Конвейер товара">
      <div className="flex items-center justify-between gap-3 border-b border-secondary px-5 py-4">
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm font-semibold text-primary">{dash(data.name)}</span>
          <span className="break-all font-mono text-xs text-tertiary" data-testid="pipeline-id">{data.id}</span>
        </div>
        {!v.bezDannyh && etapyOk(data) && <StageRow stages={data.etapy} />}
      </div>
      {v.ustareloNote && <div role="status" className="border-b border-secondary bg-utility-yellow-50 px-5 py-2 text-xs text-utility-yellow-700" data-testid="pipeline-ustarelo">{v.ustareloNote}</div>}
      <div className="flex flex-col gap-1.5 border-b border-secondary px-5 py-4" data-testid="pipeline-etap">
        <div className="flex items-center gap-2">
          <Pill color={tone}>{v.headline}</Pill>
        </div>
        {v.etap && !v.gotovo && v.headline !== v.etap.text && <span className="text-xs text-tertiary" data-testid="pipeline-etap-text">{v.etap.text}</span>}
        {(v.prichiny.length > 0 || v.prichinaText) && (
          <span className="flex flex-wrap gap-1.5" data-testid="pipeline-prichiny">
            {v.prichiny.map((p) => <Pill key={p.kod} color="error">{p.fraza}</Pill>)}
            {v.prichinaText && <span className="text-xs text-tertiary" data-testid="pipeline-prichina-net">{v.prichinaText}</span>}
          </span>
        )}
      </div>
      <dl>
        {v.rows.map((r) => (
          <div key={r.key} className="flex min-h-12 items-center justify-between gap-4 border-b border-secondary px-5 last:border-b-0" data-testid={`pipeline-row-${r.key}`}>
            <dt className="text-sm text-tertiary">{r.label}</dt>
            <dd className={cx("text-right text-sm font-semibold", r.value === NO_DATA ? "text-quaternary" : "text-primary")}>{r.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
