"use client";

// Общие мелочи экранов «Магазины»: числа в шапке, пять стадий пути, метки, шапка страницы, загрузка с ошибкой. Только токены дизайн-системы (n57), новых цветов нет.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ChevronLeft, LinkExternal01 } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Pill } from "@/components/lk/upload-bits";
import { cx } from "@/utils/cx";
import { FRESH_DOT, STAGES, STAGE_LEGEND, STAGE_WORD, STAGE_ZNACHOK, STATUS_COLOR, ZNACHOK, snapshotState, snapshotTime, type Stamp, type ZnachokKey, type ZnachokTone } from "@/components/admin/magaziny/model";
import { ITOG_COLOR, ITOG_LABEL, itogOfStatus, type Itog, type StatusProverki } from "@/components/admin/magaziny/proverka";
import type { Magazin, StadiyaStatus } from "@/contracts/magaziny";

export { Pill };

/** Z177-q53: слова вместо числа («нет данных») набираем обычным шрифтом, а не крупным числом — иначе плитки неровные и слово рвётся на две строки. */
const NUMBER_START = /^[\d−-]/;

/** Числа-итоги в одной карточке с разделителями (правило «Д»: плитки — только числа). Красное число — то, что требует решения. */
export function Stats({ items, className }: { items: { label: string; value: string; alert?: boolean; note?: string }[]; className?: string }) {
  // Z177-n59т (768 px: меню Админа слева, под содержимое ~408 px): 5 плиток — в один ряд только с xl (1280), до этого по 2 в ряд, как на телефоне.
  // Z177-q53: 4 плитки — в ряд с lg (1024): на 768 «15 653» в четвёртой плитке упиралось в край.
  const five = items.length === 5;
  const cols = five ? "xl:grid-cols-5" : "lg:grid-cols-4";
  const noBl = five ? "xl:border-l-0" : "lg:border-l-0";
  const noBt = five ? "xl:border-t-0" : "lg:border-t-0";
  const bl = five ? "xl:border-l xl:border-secondary" : "lg:border-l lg:border-secondary";
  const span1 = five ? "xl:col-span-1" : "lg:col-span-1";
  return (
    <dl className={cx("grid overflow-hidden rounded-2xl border border-secondary bg-primary shadow-xs", items.length === 3 ? "grid-cols-3" : cx("grid-cols-2", cols), className)}>
      {items.map((s, i) => (
        <div key={s.label} className={cx("flex flex-col gap-1 px-4 py-4 md:px-5", items.length === 3 ? i > 0 && "border-l border-secondary" : cx(i % 2 === 1 && "border-l border-secondary", i % 2 === 1 && noBl, i >= 2 && "border-t border-secondary", i >= 2 && noBt, i > 0 && bl, items.length % 2 === 1 && i === items.length - 1 && "col-span-2", items.length % 2 === 1 && i === items.length - 1 && span1))}>
          <dt className="text-sm text-tertiary">{s.label}</dt>
          <dd className={cx(NUMBER_START.test(s.value) ? "text-display-xs" : "whitespace-nowrap text-sm", "font-semibold tabular-nums", s.alert ? "text-error-primary" : "text-primary")}>{s.value}</dd>
          {s.note && <dd className="text-xs text-tertiary" data-testid="stat-note">{s.note}</dd>}
        </div>
      ))}
    </dl>
  );
}

/** Плашка статуса проверки (только у «Модель есть»): нет данных — серая пометка «проверка: нет данных». */
export function StatusPlashka({ status, itog, className }: { status: StatusProverki | null; itog?: Itog | null; className?: string }) {
  const v = itog ?? itogOfStatus(status);
  if (v === null) return <span className={cx("text-xs text-quaternary", className)} data-testid="status-net-dannyh">проверка: нет данных</span>;
  return <span className={className} data-testid="status-proverki"><Pill color={ITOG_COLOR[v]}>{ITOG_LABEL[v]}</Pill></span>;
}

const TONE: Record<ZnachokTone, string> = {
  success: "bg-utility-green-50 text-utility-green-700 ring-utility-green-200",
  error: "bg-utility-red-50 text-utility-red-700 ring-utility-red-200",
  gray: "bg-utility-neutral-50 text-utility-neutral-500 ring-utility-neutral-200",
};

/** Рамка значка — одна и для легенды, и для строк списка: тот же словарь `ZNACHOK`, те же цвета. */
function ZnachokBox({ znachok, size = "md" }: { znachok: ZnachokKey; size?: "md" | "lg" }) {
  const z = ZNACHOK[znachok];
  return (
    <span className={cx("inline-flex shrink-0 items-center justify-center rounded-md text-xs font-semibold ring-1 ring-inset", size === "lg" ? "size-6" : "size-5.5", TONE[z.tone])} data-znachok={znachok}>
      <span aria-hidden>{z.glyph}</span>
    </span>
  );
}

/** Один значок стадии: ✓ ! ·; точное состояние — в подсказке (наведение), для чтения с экрана («Загрузка: в работе») и по нажатию (на телефоне наведения нет). */
export function StageMark({ status, label, size = "md" }: { status: StadiyaStatus; label?: string; size?: "md" | "lg" }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLSpanElement>(null);
  const text = label ? `${label}: ${STAGE_WORD[status]}` : STAGE_WORD[status];
  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    // нажатие мимо этого значка (в том числе на другой значок) закрывает слово; слушатель в фазе перехвата — до того, как другой значок остановит событие
    const away = (e: Event) => { if (!root.current?.contains(e.target as Node)) close(); };
    const t = window.setTimeout(close, 3000);
    document.addEventListener("pointerdown", away, true);
    return () => {
      window.clearTimeout(t);
      document.removeEventListener("pointerdown", away, true);
    };
  }, [open]);
  // Значок стоит внутри строки-перехода (десктоп) и карточки-ссылки (телефон): нажатие на значок только показывает слово, в товар не ведёт.
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
  return (
    <span
      ref={root}
      className="relative inline-flex"
      onPointerDown={stop}
      onPointerUp={stop}
      onMouseDown={stop}
      onMouseUp={stop}
      onKeyDown={stop}
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen((v) => !v); }}
    >
      <span role="img" aria-label={text} title={text} className="inline-flex">
        <ZnachokBox znachok={STAGE_ZNACHOK[status]} size={size} />
      </span>
      {open && <span aria-hidden data-testid="stage-word" className="absolute left-0 top-full z-10 mt-1 whitespace-nowrap rounded-md bg-primary px-2 py-1 text-xs text-secondary shadow-lg ring-1 ring-secondary">{text}</span>}
    </span>
  );
}

/** Пять стадий в ряд (по порядку конвейера). */
export function StageRow({ stages, className }: { stages: readonly { status: StadiyaStatus }[]; className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1", className)} data-stages>
      {stages.map((s, i) => (
        <StageMark key={STAGES[i]} status={s.status} label={STAGES[i]} />
      ))}
    </span>
  );
}

/** Легенда над списком: «Путь в 3D: 1 Выбор · … 5 Модель» и расшифровка значков (v3 макета). */
export function PathLegend({ className }: { className?: string }) {
  return (
    <div className={cx("flex flex-col gap-1 text-xs text-tertiary md:flex-row md:flex-wrap md:items-center md:gap-x-4", className)}>
      <p><b className="font-semibold text-primary">Путь в 3D:</b> {STAGES.map((s, i) => `${i + 1} ${s}`).join(" · ")}</p>
      <ul className="flex flex-wrap items-center gap-x-3 gap-y-1" data-testid="path-legend-znachki">
        {STAGE_LEGEND.map((k) => (
          <li key={k} className="inline-flex items-center gap-1.5" data-znachok-legend={k}>
            <ZnachokBox znachok={k} />
            {ZNACHOK[k].word}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Время с точкой свежести: «● 06:10». */
export function StampText({ stamp, className }: { stamp: Stamp; className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap tabular-nums", className)}>
      {stamp.fresh !== "none" && <span aria-hidden className={cx("size-1.5 rounded-full", FRESH_DOT[stamp.fresh])} />}
      {stamp.label}
    </span>
  );
}

/** Шапка страницы: «‹ Назад» (ведёт на уровень выше), один h1, метки под ним, действие справа (на телефоне — под текстом). */
/** Вкладки магазина и товара на телефоне — цель нажатия не ниже 44 px (c5, 375); на ПК прежняя высота. */
export const TABS_44 = "[&_[role=tab]]:min-h-11 [&_[role=tab]]:items-end md:[&_[role=tab]]:min-h-0";

export function PageHead({ back, backHref, title, lead, tags, action }: { back?: string; backHref?: string; title: string; /** Строка под названием («фид принят не полностью»). */ lead?: string; tags?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
      <div className="flex min-w-0 flex-col gap-2">
        {back && backHref && (
          <Button href={backHref} size="sm" color="link-color" iconLeading={ChevronLeft} className="min-h-11 w-fit md:min-h-0">
            {back}
          </Button>
        )}
        <div role="heading" aria-level={1} className="break-words text-display-xs font-semibold text-primary md:text-display-sm">{title}</div>
        {lead && <p className="text-sm text-tertiary" data-testid="shop-lead">{lead}</p>}
        {tags && <div className="flex flex-wrap items-center gap-2">{tags}</div>}
      </div>
      {action && <div className="flex shrink-0 flex-col gap-2 md:flex-row [&>*]:min-h-11 md:[&>*]:min-h-0">{action}</div>}
    </div>
  );
}

/** «Сайт ↗» и подобные внешние ссылки — кнопка secondary с открытием в новой вкладке. */
export function ExternalButton({ href, children, color = "secondary" }: { href: string; children: string; color?: "primary" | "secondary" }) {
  return (
    <Button href={href} target="_blank" rel="noopener noreferrer" size="md" color={color} iconTrailing={LinkExternal01}>
      {children}
    </Button>
  );
}

/** Загрузка с «Повторить»: три состояния — крутилка, ошибка, данные. Старые данные при обновлении остаются на месте. */
export function useLoad<T>(fn: () => Promise<T>, deps: readonly unknown[]): { data: T | null; failed: boolean; busy: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(true);
  const seq = useRef(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const run = useCallback(async () => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const d = await fnRef.current();
      if (my === seq.current) setData(d);
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void run(), [run, ...deps]);
  return { data, failed, busy, reload: () => void run() };
}

export function Loading({ label }: { label: string }) {
  return <div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label={label} /></div>;
}

export function Failed({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div role="alert" className="card flex flex-col items-start gap-3">
      <p className="text-md font-semibold text-primary">{`Не загрузилось: ${what}`}</p>
      <Button size="md" color="secondary" onPress={onRetry}>Повторить</Button>
    </div>
  );
}

/**
 * Метка свежести снимка (сверка c3, п. 7): «Данные на HH:MM» (Лондон); старше срока — жёлтая плашка «Данные устарели: последний снимок HH:MM»;
 * файла нет — «Снимка ещё нет». Цифры не прячем и нулями не заменяем. `now` — для тестов.
 */
export function Freshness({ iso, staleAfterH, now }: { iso: string | null; staleAfterH: number; now?: Date }) {
  const st = snapshotState(iso, staleAfterH, now);
  if (st.kind === "net") return <p role="status" className="note">Снимка ещё нет</p>;
  const at = snapshotTime(st.at, now);
  if (st.kind === "ustarel") return <p role="status" className="note">{`Данные устарели: последний снимок ${at}`}</p>;
  return <p className="text-xs text-tertiary">{`Данные на ${at}`}</p>;
}

export function ShopLink({ href, children }: { href: string; children: ReactNode }) {
  return <Link href={href} className="text-brand-secondary hover:underline">{children}</Link>;
}

/** Статус магазина тегом; «Пусто» — вторым тегом, когда активных нет, а статус другой (h-f-l.ru: «Давно не обновлялся» + «Пусто», макет v5, c3 §5). */
export function StatusPills({ m }: { m: Pick<Magazin, "status" | "pusto"> }) {
  const pusto = m.status !== "Пусто" && m.pusto;
  return (
    <span className="flex flex-wrap gap-1">
      <Pill color={STATUS_COLOR[m.status]}>{m.status}</Pill>
      {pusto && <Pill color="gray">Пусто</Pill>}
    </span>
  );
}
