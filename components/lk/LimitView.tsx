"use client";

// «Лимит» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 4, 4а, 4б, 4г, 4д): сколько осталось в пакете, цвет полосы, расход за 14 дней, цены пакетов.
// Состояния: загрузка, ошибка с «Повторить», обычный / «мало» (≤ 15 %) / «лимит истёк». «Пополнить» — окно «счёт на оплату»; после отправки — строка «Счёт … ждём оплату».

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { BUYER_TEXT } from "@/contracts/partner-api";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { num } from "@/lib/admin/partners-view";
import { PACK_NAME, barHeights, currentTier, monthName, plan, qtyForTier, resetLabel, shortDate, tiers, total14, barPercent, legendLow, limitNumbers, type LimitData, type LimitState } from "@/lib/lk/limit-view";
import { InvoiceLink, TopupDialog, type SentRequest } from "@/components/lk/TopupDialog";

const FILL: Record<LimitState, string> = { active: "bg-brand-solid", low: "bg-[var(--color-bg-warning-solid)]", exhausted: "bg-error-solid" };

export function Bar({ state, remaining, size }: { state: LimitState; remaining: number; size: number }) {
  const left = limitNumbers(remaining, size).barPercent;
  return (
    <div role="progressbar" aria-label="Осталось в пакете" aria-valuemin={0} aria-valuemax={100} aria-valuenow={left} className="h-2.5 w-full overflow-hidden rounded-full bg-quaternary">
      <div className={`h-full rounded-full ${FILL[state]}`} style={{ width: `${left}%` }} />
    </div>
  );
}

/** Две главные цифры: крупно «7 осталось из 10», полоса — доля остатка, под ней «потрачено 3». */
export function Summary({ state, remaining, size }: { state: LimitState; remaining: number; size: number }) {
  const n = limitNumbers(remaining, size);
  return (
    <>
      <div className="flex items-baseline gap-2">
        <span className="text-display-xs font-semibold text-primary md:text-display-md">{num(n.big)}</span>
        <span className="text-md text-tertiary">осталось из {num(n.of)}</span>
      </div>
      <Bar state={state} remaining={remaining} size={size} />
      <p className="text-xs text-tertiary">потрачено {num(n.spent)}</p>
    </>
  );
}

function Banner({ d, onTopup }: { d: LimitData; onTopup: () => void }) {
  if (d.state === "active") return null;
  const out = d.state === "exhausted";
  const tone = out ? "border-error_subtle bg-error-primary text-primary" : "border-[var(--color-yellow-300)] bg-[var(--color-bg-warning-primary)] text-primary";
  return (
    <div role={out ? "alert" : "status"} className={`flex flex-col gap-3 rounded-xl border p-4 md:flex-row md:items-center md:gap-4 ${tone}`}>
      <AlertTriangle aria-hidden className={`size-5 shrink-0 ${out ? "text-error-primary" : "text-utility-yellow-700"}`} />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold">{out ? "Пакет закончился" : "Пакет почти закончился"}</p>
        <p className="mt-0.5">
          {out
            ? `Пакет «${PACK_NAME[d.pack]}» (${plan(d.size)}) закончился: новые планировки не принимаются, принятые обрабатываются. Чтобы продолжить, пополните лимит.`
            : `Осталось ${num(d.remaining)} из ${num(d.size)}. ${d.mailSent ? "Мы написали вам на почту. " : ""}Чтобы приём не остановился, пополните лимит.`}
        </p>
      </div>
      <Button size="sm" color="primary" onPress={onTopup} className="w-full md:w-auto">
        Пополнить
      </Button>
    </div>
  );
}

function Legend({ lowAt, lowMail }: { lowAt: number; lowMail: boolean }) {
  const rows: { color: string; title: string; text: string }[] = [
    { color: "bg-brand-solid", title: "Норма", text: "пакет расходуется спокойно" },
    { color: "bg-[var(--color-bg-warning-solid)]", title: "Мало", text: legendLow(lowAt, lowMail) },
    { color: "bg-error-solid", title: "Пакет закончился", text: "новые планировки не принимаются" },
  ];
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Цвет полосы</div>
      <ul className="flex flex-col gap-3">
        {rows.map((r) => (
          <li key={r.title} className="flex items-start gap-3 text-sm text-secondary">
            <span aria-hidden className={`mt-1.5 h-2 w-9 shrink-0 rounded-full ${r.color}`} />
            <span>
              <b className="font-semibold text-primary">{r.title}</b> — {r.text}
            </span>
          </li>
        ))}
      </ul>
      <p className="note flex items-start gap-3">
        <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>Покупатели на вашем сайте, когда пакет закончится, увидят: «{BUYER_TEXT.limit_exhausted.ru.promise}»</span>
      </p>
    </div>
  );
}

function Days({ d }: { d: LimitData }) {
  const h = barHeights(d.days);
  const last = d.days.length - 1;
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Последние 14 дней · всего {num(total14(d.days))}</div>
      <p className="text-sm text-tertiary">Сколько планировок вы отправляли в день.</p>
      <div className="mt-auto flex h-28 items-end gap-1.5 md:gap-2" role="img" aria-label={`Планировок по дням за 14 дней: ${d.days.map((x) => x.n).join(", ")}`}>
        {d.days.map((x, i) => (
          <div key={x.day} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1">
            {x.n > 0 && <span className="text-xs tabular-nums text-secondary">{x.n}</span>}
            <div className={`w-full rounded-full ${x.n > 0 ? "bg-brand-solid" : "bg-quaternary"}`} style={{ height: x.n > 0 ? `${barPercent(h[i]!, x.n)}%` : "2px" }} />
          </div>
        ))}
      </div>
      <div className="flex justify-between text-xs text-tertiary">
        <span>{shortDate(`${d.days[0]!.day}T12:00:00Z`)}</span>
        <span>Сегодня · {num(d.days[last]!.n)}</span>
      </div>
    </div>
  );
}

/** Тарифная сетка на месяц: показывает ступени, ту, по которой партнёр купит сейчас, и сколько осталось до следующей. Прошедшие ступени — серые, не нажимаются. */
function Prices({ d, onPick }: { d: LimitData; onPick: (qty: number) => void }) {
  const all = tiers();
  const cur = currentTier(d.monthBought);
  const next = all[cur + 1] ?? null;
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Тарифная сетка на {monthName()}</div>
      <p className="text-sm text-tertiary">
        Цена за планировку зависит от того, сколько вы купили с 1-го числа месяца (по Москве), вместе с новой покупкой. Чем больше — тем дешевле каждая.
        Счёт месяца начнётся заново {resetLabel(d.monthResetsOn)}.
      </p>
      <p className="text-sm font-semibold text-primary">
        В этом месяце куплено: {num(d.monthBought)}. Ваша цена сейчас — {all[cur]!.rub}&nbsp;₽ за планировку.
        {next ? <span className="font-normal text-tertiary"> До цены {next.rub}&nbsp;₽ осталось купить {num(next.from - d.monthBought)}.</span> : null}
      </p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
        {all.map((t, i) => {
          const passed = i < cur;
          return (
            <button
              key={t.from}
              type="button"
              disabled={passed}
              aria-pressed={i === cur}
              onClick={() => onPick(qtyForTier(i, d.monthBought))}
              className={`flex min-h-16 flex-col items-start justify-center rounded-lg border px-3 py-2 text-left outline-focus-ring focus-visible:outline-2 ${
                i === cur ? "cursor-pointer border-brand bg-primary ring-1 ring-brand" : passed ? "cursor-default border-secondary bg-secondary opacity-50" : "cursor-pointer border-secondary bg-secondary hover:bg-primary_hover"
              }`}
            >
              <span className="text-xs text-tertiary">{t.label} шт.{passed ? " · пройдена" : i === cur ? " · сейчас" : ""}</span>
              <span className="whitespace-nowrap text-md font-semibold text-primary">{t.rub}&nbsp;₽<span className="text-xs font-normal text-tertiary">/шт.</span></span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function LimitView() {
  const [d, setD] = useState<LimitData | null>(null);
  const [failed, setFailed] = useState(false);
  const [dialog, setDialog] = useState<number | null>(null);
  const load = useCallback(async () => {
    setFailed(false);
    try {
      const r = await fetch("/api/lk/limit", { cache: "no-store" });
      if (r.status === 401) {
        window.location.href = "/lk/vhod";
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      setD((await r.json()) as LimitData);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const header = (onTopup?: () => void) => (
    <div className="flex flex-col gap-3 border-b border-secondary pb-5 md:flex-row md:items-start md:justify-between">
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Лимит</div>
        <p className="mt-1 text-sm text-tertiary">Пакет планировок: сколько осталось</p>
      </div>
      {onTopup && (
        <Button size="md" color="primary" onPress={onTopup} className="hidden md:inline-flex">
          Пополнить
        </Button>
      )}
    </div>
  );

  if (failed && d === null) {
    return (
      <div className="flex flex-col gap-6">
        {header()}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить лимит</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load()}>
            Повторить
          </Button>
        </div>
      </div>
    );
  }
  if (d === null) {
    return (
      <div className="flex flex-col gap-6">
        {header()}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем лимит…" />
        </div>
      </div>
    );
  }

  const open = () => setDialog(qtyForTier(Math.min(currentTier(d.monthBought) + 1, tiers().length - 1), d.monthBought));
  const sent = (r: SentRequest) => {
    setDialog(null);
    setD({ ...d, request: { id: r.id, qty: r.qty, unit: r.unit, sum: r.sum, at: new Date().toISOString(), nomer: r.nomer } });
    void load();
  };
  const empty = d.size === 0;

  return (
    <div className="flex flex-col gap-6">
      {header(open)}
      <Banner d={d} onTopup={open} />

      <section className="card flex flex-col gap-4" aria-label="Пакет">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пакет «{PACK_NAME[d.pack]}»</div>
          <p className="mt-1 text-sm text-tertiary">
            {d.lowMail ? `Письмо придёт, когда останется ${num(d.lowAt)}` : "Письмо о малом остатке выключено"}
          </p>
        </div>
        {empty ? (
          <p className="note">Планировки ещё не выданы. Нажмите «Пополнить» — выставим счёт на оплату.</p>
        ) : (
          <>
            <Summary state={d.state} remaining={d.remaining} size={d.size} />
            <p className="text-xs text-tertiary">
              {d.issuedAt ? `Пакет выдан ${shortDate(d.issuedAt)} · ` : ""}
              {d.pack === "test" ? "тестовый" : "платный"}, {plan(d.size)}
              {d.remaining <= 0 ? " · использован полностью" : ""}
            </p>
          </>
        )}
        {d.request && (
          <div className="note flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between" role="status">
            <p>
              Счёт{d.request.nomer ? ` № ${d.request.nomer}` : ""} на {plan(d.request.qty)} ({num(d.request.sum)}&nbsp;₽) выставлен {shortDate(d.request.at)} — ждём оплату.
            </p>
            {d.request.nomer && <InvoiceLink id={d.request.id} />}
          </div>
        )}
      </section>

      <div className="grid gap-6 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:items-stretch">
        <Legend lowAt={d.lowAt} lowMail={d.lowMail} />
        <Days d={d} />
      </div>

      <Prices d={d} onPick={setDialog} />

      <Button size="md" color="primary" onPress={open} className="w-full md:hidden">
        Пополнить
      </Button>

      <TopupDialog open={dialog !== null} initialQty={dialog ?? 10} monthBought={d.monthBought} buyer={d.buyer} onClose={() => setDialog(null)} onSent={sent} />
    </div>
  );
}
