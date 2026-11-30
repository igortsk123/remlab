"use client";

// Экран Э2: лист человека с НОМЕРАМИ КОМНАТ над таблицей (T-nomera-komnat, коммит 4; план remlab-logs/router-manager/plan-nomera-komnat.md § 2).
// Номер в кружке = номер в строке таблицы (`rows[].metka`, тот же источник `etazhi/nomera.json`); кружок стоит в месте `rows[].kr`, которое
// код выбрал внутри комнаты подписи (`etazhi/kruzhki.py`; сетка листа 0–1000 по ширине и высоте = `sheet.png`: `pipeline.prepare` без поворота
// и обрезки). Кружки — SVG поверх картинки.
// Лист отдаёт `/api/trial/<id>/sheet?k=` только загрузившему и только исходной картинкой (PDF и снятый файл — 404: карточка не рисуется).
// Нажатие — во весь экран с увеличением (`SheetZoom`, как лист на Э4). На телефоне карточка свёрнута, на ПК (≥ 768) раскрыта. Ничего не пишет.

import { useEffect, useState } from "react";
import { SheetZoom } from "@/components/trial/SheetZoom";
import c from "@/components/trial/komnaty-list.module.css";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import type { TrialKomnatyDoc } from "@/contracts/trial";
import { textOf, type TrialLang } from "@/lib/trial/i18n";

type Size = { w: number; h: number };
export type ListMark = { metka: string; x: number; y: number };

/** Радиус кружка — тот же, по которому код выбрал место внутри комнаты (`etazhi/rules/nomera.json` → `kruzhok`; совпадение — тест). */
export const KRUZHOK_R_DOLYA = 0.026;
export const KRUZHOK_R_MIN_PX = 12;

/** Кружки листа: строки с номером и точкой (строка из слов человека точки не имеет — без кружка). Место — `kr` (код поставил внутрь своей
 *  комнаты, от стены не ближе радиуса: `etazhi/kruzhki.py`); старое задание без `kr` — сама точка подписи. */
export function listMarks(doc: Pick<TrialKomnatyDoc, "rows">): ListMark[] {
  return doc.rows.flatMap((r) => {
    const p = r.kr ?? r.pt;
    return r.metka && r.pt && p ? [{ metka: r.metka, x: p[0], y: p[1] }] : [];
  });
}

/** Лист показан как есть, без поворота по EXIF: точки читатель ставил на пиксели файла (Pillow EXIF не применяет). */
const RAW = { imageOrientation: "none" } as const;

function Marks({ marks, w, h }: { marks: ListMark[]; w: number; h: number }) {
  const r = Math.max(KRUZHOK_R_MIN_PX, Math.min(w, h) * KRUZHOK_R_DOLYA);
  return (
    <svg className={c.marks} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      {marks.map((m, i) => {
        const x = (m.x / 1000) * w;
        const y = (m.y / 1000) * h;                               // место уже выбрал код (над подписью, если там своя комната) — без сдвига вслепую
        return (
          <g key={i} data-testid="komnaty-list-mark" data-metka={m.metka}>
            <circle cx={x} cy={y} r={r} />
            <text x={x} y={y} fontSize={r * (m.metka.length > 2 ? 0.78 : 1.05)} textAnchor="middle" dominantBaseline="central">{m.metka}</text>
          </g>
        );
      })}
    </svg>
  );
}

export function KomnatyList({ id, k, lang, doc }: { id: string; k: string; lang: TrialLang; doc: TrialKomnatyDoc }) {
  const t = textOf(lang).komnaty;
  const [nat, setNat] = useState<Size | null>(null);
  const [bad, setBad] = useState(false);
  const [open, setOpen] = useState(false);
  const [zoom, setZoom] = useState(false);
  useEffect(() => { setOpen(window.matchMedia("(min-width: 768px)").matches); }, []);
  const marks = listMarks(doc);
  if (!marks.length || bad) return null;
  const src = `/api/trial/${encodeURIComponent(id)}/sheet?k=${encodeURIComponent(k)}`;
  return (
    <details className={`${l.card} ${s.askCard} ${c.list}`} open={open} onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="komnaty-list">
      <summary className={c.head}>{t.listTitle}</summary>
      <button type="button" className={c.pic} onClick={() => nat && setZoom(true)} aria-label={t.listZoom} data-testid="komnaty-list-open">
        <span className={c.frame}>
          {/* eslint-disable-next-line @next/next/no-img-element -- лист задания: свой адрес по ключу, оптимизатор не нужен */}
          <img src={src} alt={t.listAlt} draggable={false} style={RAW}
            onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} onError={() => setBad(true)} />
          {nat ? <Marks marks={marks} w={nat.w} h={nat.h} /> : null}
        </span>
      </button>
      <p className={c.hint}>{t.listHint}</p>
      {zoom && nat ? (
        <SheetZoom label={t.listZoom} onClose={() => setZoom(false)} node={{ w: nat.w, h: nat.h, render: () => (
          <div className={c.zoomPic} style={{ width: nat.w, height: nat.h }}>
            {/* eslint-disable-next-line @next/next/no-img-element -- тот же лист крупно */}
            <img src={src} alt="" draggable={false} style={RAW} />
            <Marks marks={marks} w={nat.w} h={nat.h} />
          </div>
        ) }} />
      ) : null}
    </details>
  );
}
