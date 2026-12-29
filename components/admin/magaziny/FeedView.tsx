"use client";

// Карточка фида: итог последнего забора, сколько принято от нормы (карантин — каталог не тронут); «Принять всё равно» пока выключена с пометкой «скоро» (ручки действия нет, владелец TG 735: ничего не убираем);
// адрес и последний успешный запуск, график «принято по дням» за 30 дней. Зачем: понять, почему каталог магазина не обновился, и решить, принимать ли урезанный фид.

import { Button } from "@/components/base/buttons/button";
import { ChevronRight } from "@untitledui/icons";
import type { ReactNode } from "react";
import Link from "next/link";
import { cx } from "@/utils/cx";
import { fmtDateTime } from "@/lib/admin/dates";
import { Failed, Freshness, Loading, PageHead, Pill, useLoad } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import { ITOG_COLOR, ITOG_LABEL, feedName, num, numOrNone, quarantineLine, runStamp, shopHref } from "@/components/admin/magaziny/model";
import type { Fid, ItogFida, Svezhest } from "@/contracts/magaziny";

/** «2026-12-29» → «29.12». */
export const dayLabel = (d: string): string => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(d);
  return m ? `${m[3]}.${m[2]}` : d;
};

const BAR: Record<ItogFida, string> = { ok: "bg-utility-brand-300", shrunk: "bg-utility-yellow-500", stale: "bg-utility-neutral-500", empty: "bg-utility-red-500", net_zapuskov: "bg-utility-neutral-300" };

/** Столбики «принято по дням»: наведи — число (подсказка и подпись для чтения с экрана); пунктир — порог карантина от прошлого успешного. */
export function Chart({ days, threshold }: { days: Fid["istoriya"]; threshold: number | null }) {
  if (days.length === 0) return <p className="text-sm text-tertiary">Запусков пока нет</p>;
  const max = Math.max(...days.map((d) => d.prinyato), threshold ?? 0, 1);
  const first = days[0] as Fid["istoriya"][number];
  const last = days[days.length - 1] as Fid["istoriya"][number];
  return (
    <div className="flex flex-col gap-3">
      <div className="relative h-36">
        <ul className="absolute inset-0 flex items-end gap-0.5" aria-label="Принято товаров по дням">
          {days.map((d) => (
            <li key={d.data} title={`${dayLabel(d.data)} — принято ${num(d.prinyato)}${d.itog === "shrunk" ? ", карантин" : ""}`} aria-label={`${dayLabel(d.data)}: принято ${num(d.prinyato)}`}
              className={cx("min-w-0 flex-1 rounded-t-sm", BAR[d.itog])} style={{ height: `${Math.max(2, (d.prinyato / max) * 100)}%` }} />
          ))}
        </ul>
        {threshold !== null && <div aria-hidden className="absolute inset-x-0 border-t border-dashed border-utility-yellow-500" style={{ bottom: `${(threshold / max) * 100}%` }} />}
      </div>
      <div className="flex justify-between text-xs text-tertiary tabular-nums"><span>{dayLabel(first.data)}</span><span>{dayLabel(last.data)}</span></div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-tertiary">
        <span>{`${dayLabel(last.data)} — принято ${num(last.prinyato)}${last.itog === "shrunk" ? ", карантин" : ""}`}</span>
        {threshold !== null && <span>{`порог — ${num(threshold)}`}</span>}
      </p>
    </div>
  );
}

function Row({ label, children, href }: { label: string; children: ReactNode; href?: string }) {
  const body = (
    <>
      <span className={cx("text-sm", href ? "font-semibold text-primary" : "text-tertiary")}>{label}</span>
      <span className="flex items-center gap-1 text-right text-sm font-semibold text-primary tabular-nums">{children}{href && <ChevronRight aria-hidden className="size-4 text-fg-quaternary" />}</span>
    </>
  );
  const cls = "flex min-h-14 items-center justify-between gap-4 border-b border-secondary px-5 last:border-b-0";
  return href ? <Link href={href} className={cx(cls, "outline-focus-ring transition-colors hover:bg-secondary focus-visible:outline-2 focus-visible:-outline-offset-2")}>{body}</Link> : <div className={cls}>{body}</div>;
}

export function FeedPage({ mid, domain, feed, index, total, svezhest, now, nalichie }: { mid: number; domain: string; feed: Fid; index: number; total: number; svezhest?: Svezhest; now?: Date; nalichie?: number | null }) {
  const status = ITOG_LABEL[feed.itog];
  const was = feed.poslednij_uspeshnyj.prinyato;
  const threshold = was ? Math.round((feed.porog_pct / 100) * was) : null;
  const line = quarantineLine(feed, was);
  const name = total <= 1 ? "Основной фид" : feedName(index, total);
  return (
    <div className="flex flex-col gap-6">
      <PageHead
        back={domain} backHref={shopHref(mid, "fidy")} title={name}
        tags={<><Pill color={ITOG_COLOR[feed.itog]}>{status}</Pill><Pill color="gray">{runStamp(feed.zagruzhen)}</Pill><span className="inline-block max-w-full whitespace-normal break-words rounded-2xl bg-utility-neutral-50 px-2 py-0.5 text-xs font-medium text-utility-neutral-700 ring-1 ring-inset ring-utility-neutral-200" data-testid="raspisanie"><span className="mr-1 inline-block size-1.5 rounded-full bg-utility-neutral-500 align-middle" aria-hidden="true" />{feed.raspisanie ?? "расписание: нет данных"}</span></>}
        action={feed.karantin ? (
          <div className="flex items-center gap-2">
            <Button size="md" color="secondary" isDisabled aria-describedby="prinyat-hint">Принять всё равно</Button>
            <span id="prinyat-hint" className="rounded-md px-2 py-0.5 text-xs font-semibold text-quaternary ring-1 ring-inset ring-primary" title="Действие пока недоступно: запуск — только по слову владельца">скоро</span>
          </div>
        ) : undefined}
      />
      {svezhest && <Freshness iso={svezhest.fidy} staleAfterH={svezhest.fidy_stale_after_h} now={now} />}
      {line && <p role="status" className="note">{line}</p>}
      <div className="overflow-hidden rounded-2xl border border-secondary bg-primary shadow-xs">
        <Row label="Адрес">{feed.url ?? `${domain}/…`}</Row>
        <Row label="Следующий запуск">{feed.sleduyushchij_start ? fmtDateTime(feed.sleduyushchij_start) : "нет данных"}</Row>
        <Row label="Файл фида">{feed.fajl ? `${feed.fajl.offerov === 0 ? "пусто" : `${num(feed.fajl.offerov)} предложений`}${feed.fajl.data_fajla ? ` · ${fmtDateTime(feed.fajl.data_fajla)}` : ""}` : "нет данных"}</Row>
        <Row label="Последний запуск">{feed.zagruzhen ? fmtDateTime(feed.zagruzhen) : "Не запускался"}</Row>
        <Row label="Последний успешный">{feed.poslednij_uspeshnyj.kogda ? fmtDateTime(feed.poslednij_uspeshnyj.kogda) : "—"}{was !== null ? ` · ${num(was)}` : ""}</Row>
        <Row label="Наличие в фиде">{numOrNone(nalichie ?? null)}</Row>
        <Row label="Товары фида" href={`${shopHref(mid)}?fid=${encodeURIComponent(feed.id)}`}>{num(feed.tovarov)}</Row>
      </div>
      <section className="card flex flex-col gap-4">
        <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Принято товаров по дням, 30 дней</div>
        <Chart days={feed.istoriya} threshold={threshold} />
      </section>
    </div>
  );
}

export function FeedView({ mid, feedId, api = realApi }: { mid: number; feedId: string; api?: Api }) {
  const { data, failed, reload } = useLoad(async () => ({ shops: await api.magaziny(), feeds: await api.fidy(mid) }), [api, mid]);
  const head = <PageHead back="Магазины" backHref="/admin/magaziny" title="Фид" />;
  if (failed && !data) return <div className="flex flex-col gap-6">{head}<Failed what="фид" onRetry={reload} /></div>;
  if (!data) return <div className="flex flex-col gap-6">{head}<Loading label="Загружаем фид…" /></div>;
  const index = data.feeds.fidy.findIndex((f) => f.id === feedId);
  const domain = data.shops.magaziny.find((m) => m.id === mid)?.domain ?? "Магазин";
  if (index === -1) return <div className="flex flex-col gap-6"><PageHead back={domain} backHref={shopHref(mid, "fidy")} title="Фид" /><div className="card"><p className="text-md font-semibold text-primary">Фида нет</p></div></div>;
  const feed = data.feeds.fidy[index];
  return feed ? <FeedPage mid={mid} domain={domain} feed={feed} index={index} total={data.feeds.fidy.length} svezhest={data.feeds.svezhest} nalichie={data.shops.magaziny.find((m) => m.id === mid)?.v_nalichii} /> : null;
}
