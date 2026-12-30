"use client";

// «Лимит» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 4, 4а, 4б, 4г, 4д): сколько осталось в пакете, цвет полосы, расход за 14 дней, цены пакетов.
// Состояния: загрузка, ошибка с «Повторить», обычный / «мало» (≤ 15 %) / «лимит истёк». «Пополнить» — окно «счёт на оплату»; после отправки — строка «Счёт … ждём оплату».

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { BUYER_TEXT } from "@/contracts/partner-api";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { num } from "@/lib/admin/partners-view";
import { fmtDate } from "@/lib/lk/dates";
import { NO_CONTRACT_TEXT, PACK_NAME, barHeights, plan, qtyForTier, shortDate, tiers, total14, barPercent, legendLow, limitNumbers, type LimitData, type LimitState, type PackageLeft } from "@/lib/lk/limit-view";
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

/** «Пополнить» — одна кнопка на все места экрана (шапка, полоса «мало/закончился», низ на телефоне). Нет договора — неактивна (Z177-n46): счёт по договору. */
export function TopupButton({ needContract, onPress, size = "md", className }: { needContract: boolean; onPress: () => void; size?: "sm" | "md"; className?: string }) {
  return (
    <Button size={size} color="primary" onPress={onPress} isDisabled={needContract} className={className}>
      Пополнить
    </Button>
  );
}

/** Подпись у неактивной «Пополнить»: почему нельзя и что делать. */
export function NoContractNote({ className = "" }: { className?: string }) {
  return <p role="status" className={`note ${className}`} data-testid="lk-nuzhen-dogovor">{NO_CONTRACT_TEXT.ru}</p>;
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
      <TopupButton size="sm" needContract={d.needContract} onPress={onTopup} className="w-full md:w-auto" />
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
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Что значит цвет полосы остатка</div>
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

/** Тарифная сетка: цена за планировку зависит от объёма пакета и фиксируется на весь пакет (п. 2.1–2.2 договора). Плитка — быстрый выбор объёма для счёта.
 * Плитка — кнопка дизайн-системы: она кладёт содержимое в один строчный <span data-text> и не переносит строки (whitespace-nowrap), поэтому
 * столбец объём / цена задаём ей самой (*:data-text:flex-col) и разрешаем перенос объёма; цена с «₽/шт.» — одной строкой (Z177-n47: было «1 000–1 999 шт.100 ₽/шт.» в строку за край). */
export function Prices({ onPick, disabled }: { onPick: (qty: number) => void; disabled: boolean }) {
  const all = tiers();
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Цены за планировку</div>
      <p className="text-sm text-tertiary">
        Цена за планировку зависит от объёма пакета, который вы покупаете: чем больше пакет — тем дешевле каждая планировка. Цена фиксируется на весь пакет.{" "}
        {disabled ? NO_CONTRACT_TEXT.ru : "Выберите объём — выставим счёт."}
      </p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
        {all.map((t, i) => (
          <Button key={t.from} size="md" color="secondary" className="min-h-16 min-w-0 justify-start whitespace-normal px-3 py-2 text-left *:data-text:flex *:data-text:w-full *:data-text:min-w-0 *:data-text:flex-col *:data-text:items-start *:data-text:gap-0.5" data-testid="tarif-plitka" isDisabled={disabled} onPress={() => onPick(qtyForTier(i))}>
            <span className="text-xs font-normal text-tertiary" data-testid="tarif-obem">{t.label}&nbsp;шт.</span>
            <span className="whitespace-nowrap text-md font-semibold text-primary" data-testid="tarif-cena">{t.rub}&nbsp;₽<span className="text-xs font-normal text-tertiary">/шт.</span></span>
          </Button>
        ))}
      </div>
    </div>
  );
}

const KIND_WORD: Record<PackageLeft["kind"], string> = { paid: "оплачен", test: "тестовый", comp: "компенсация по претензии" };

/** Пакеты по сроку: расход идёт с пакета, который сгорает раньше (п. 2.5 договора); срок — 12 месяцев с зачисления (п. 2.5.1). Один пакет без сгоревшего — строка лишняя. */
function Packages({ list }: { list: PackageLeft[] }) {
  if (list.length < 2 && !list.some((x) => x.burned > 0)) return null;
  return (
    <div className="card flex flex-col gap-3">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пакеты по очереди</div>
      <p className="text-sm text-tertiary">Планировки списываются с пакета, который сгорает раньше. Пакет действует 12 месяцев с зачисления, потом остаток сгорает.</p>
      <ul className="flex flex-col gap-2 text-sm">
        {list.map((x) => (
          <li key={x.id} className={`flex flex-wrap items-baseline justify-between gap-x-4 ${x.left === 0 ? "text-tertiary" : "text-primary"}`}>
            <span>
              {plan(x.qty)} · {KIND_WORD[x.kind]}{x.price !== null ? ` · ${x.price}\u00a0₽/шт.` : ""} · {shortDate(x.at)}
            </span>
            <span className="font-semibold tabular-nums">
              {x.burned > 0 ? `сгорело ${num(x.burned)}` : x.left === 0 ? "использован" : `осталось ${num(x.left)} · до ${fmtDate(x.expiresAt)}`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** `readOnly` — компания остановлена (Р2): остаток и тарифы видны, «Пополнить» и счёт скрыты. Нет договора (`needContract`) — «Пополнить» и плитки цен неактивны, подпись «Счёт выставим после договора» (Z177-n46). */
export function LimitView({ readOnly = false }: { readOnly?: boolean } = {}) {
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
      {onTopup && <TopupButton needContract={d?.needContract === true} onPress={onTopup} className="hidden md:inline-flex" />}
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

  const open = () => setDialog(100);
  const sent = (r: SentRequest) => {
    setDialog(null);
    setD({ ...d, request: { id: r.id, qty: r.qty, unit: r.unit, sum: r.sum, at: new Date().toISOString(), nomer: r.nomer } });
    void load();
  };
  const empty = d.size === 0;

  return (
    <div className="flex flex-col gap-6">
      {header(readOnly ? undefined : open)}
      {readOnly ? <p role="status" className="note" data-testid="lk-readonly">Работа с вашей компанией остановлена: остаток виден, пополнить лимит нельзя. Напишите менеджеру.</p> : <Banner d={d} onTopup={open} />}
      {!readOnly && d.needContract && <NoContractNote />}

      <section className="card flex flex-col gap-4" aria-label="Пакет">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пакет «{PACK_NAME[d.pack]}»</div>
          <p className="mt-1 text-sm text-tertiary">
            {d.lowMail ? "Письмо придёт, когда при вашем темпе остатка хватит менее чем на 14 дней" : "Письма об остатке выключены"}
          </p>
        </div>
        {empty ? (
          <p className="note">{readOnly ? "Планировки ещё не выданы." : d.needContract ? "Планировки ещё не выданы." : "Планировки ещё не выданы. Нажмите «Пополнить» — выставим счёт на оплату."}</p>
        ) : (
          <>
            <Summary state={d.state} remaining={d.remaining} size={d.size} />
            {d.nearest && (
              <p className="note" role="status" data-testid="srok-nearest">
                {plan(d.nearest.qty)} {d.nearest.qty === 1 ? "сгорит" : "сгорят"} {fmtDate(d.nearest.at)}. Пакет действует 12 месяцев с зачисления.
              </p>
            )}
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

      <Packages list={d.packages} />

      {!readOnly && (
        <>
          <Prices onPick={setDialog} disabled={d.needContract} />

          <TopupButton needContract={d.needContract} onPress={open} className="w-full md:hidden" />
          {d.needContract && <p className="-mt-3 text-sm text-tertiary md:hidden">{NO_CONTRACT_TEXT.ru}</p>}

          <TopupDialog open={dialog !== null} initialQty={dialog ?? 10} buyer={d.buyer} onClose={() => setDialog(null)} onSent={sent} />
        </>
      )}
    </div>
  );
}
