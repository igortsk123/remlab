"use client";

// Общая часть экранов «История» (партнёр) и «Начисления» (админ), макеты r7 № 4 и № 5: фильтры, месяц, таблица на ПК и карточки на телефоне,
// «остаток после каждой строки», «Показать ещё». Данные тянет `useLedger` из ручки своего экрана; строка журнала сама не правится (только новая «Корректировка»).

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/base/buttons/button";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Table, TableCard } from "@/components/application/table/table";
import { num } from "@/lib/admin/partners-view";
import {
  DEFAULT_LEDGER_QUERY, LEDGER_FILTERS, LEDGER_FILTER_LABEL, PAGE_STEP, ledgerParams, monthLabel, signed, whenMsk,
  type LedgerQuery, type LedgerResult, type LedgerRow,
} from "@/lib/lk/ledger-view";

export type LedgerLoad<T extends { ledger: LedgerResult } | LedgerResult> = {
  data: T | null; failed: boolean; busy: boolean; query: LedgerQuery; set: (p: Partial<LedgerQuery>) => void; more: () => void; reload: () => void;
};

/** Загрузка журнала с фильтрами. `url` — ручка экрана без строки запроса; ответ — `LedgerResult` или объект с полем `ledger`. */
export function useLedger<T extends { ledger: LedgerResult } | LedgerResult>(url: string): LedgerLoad<T> {
  const [query, setQuery] = useState<LedgerQuery>(DEFAULT_LEDGER_QUERY);
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  const load = useCallback(async (q: LedgerQuery) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const qs = ledgerParams(q).toString();
      const r = await fetch(`${url}${qs ? `?${qs}` : ""}`, { cache: "no-store" });
      if (r.status === 401 || r.status === 404) {
        if (r.status === 401) window.location.assign("/lk/vhod");
        throw new Error(String(r.status));
      }
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as T;
      if (my === seq.current) setData(d);
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, [url]);
  useEffect(() => {
    void load(query);
  }, [load, query]);
  return {
    data, failed, busy, query,
    set: (p) => setQuery((q) => ({ ...q, ...p, limit: PAGE_STEP })),
    more: () => setQuery((q) => ({ ...q, limit: q.limit + PAGE_STEP })),
    reload: () => void load(query),
  };
}

const chip = (on: boolean) =>
  `flex min-h-11 shrink-0 cursor-pointer items-center rounded-full px-4 text-sm font-semibold ring-1 ring-inset outline-focus-ring focus-visible:outline-2 md:min-h-10 ${
    on ? "bg-brand-solid text-white ring-transparent" : "bg-primary text-secondary ring-primary hover:bg-primary_hover"
  }`;

export function LedgerFilters({ ledger, query, set }: { ledger: LedgerResult; query: LedgerQuery; set: (p: Partial<LedgerQuery>) => void }) {
  const options = [{ label: "Все месяцы", value: "" }, ...ledger.months.map((m) => ({ label: monthLabel(m), value: m }))];
  return (
    <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
      <div role="group" aria-label="Что показать" className="flex gap-2 overflow-x-auto pb-1 md:flex-wrap md:overflow-visible md:pb-0">
        {LEDGER_FILTERS.map((f) => (
          <button key={f} type="button" aria-pressed={query.filter === f} onClick={() => set({ filter: f })} className={chip(query.filter === f)}>{LEDGER_FILTER_LABEL[f]}</button>
        ))}
      </div>
      <div className="md:w-52"><NativeSelect selectClassName="pr-9" aria-label="Месяц" size="md" value={query.month} onChange={(e) => set({ month: e.target.value })} options={options} /></div>
    </div>
  );
}

const plus = (n: number): string => (n > 0 ? "text-success-primary" : "text-primary");

export function LedgerList({ ledger, admin, onMore }: { ledger: LedgerResult; admin: boolean; onMore: () => void }) {
  const { rows } = ledger;
  const more = ledger.total > rows.length;
  const foot = (
    <>
      <p className="text-sm text-tertiary">{rows.length ? `Показано ${num(rows.length)} из ${num(ledger.total)}` : ""}</p>
      {more && <Button size="md" color="secondary" onPress={onMore} className="w-full md:w-auto">Показать ещё</Button>}
    </>
  );
  if (rows.length === 0) {
    return <div className="rounded-xl bg-primary p-5 text-sm text-tertiary ring-1 ring-inset ring-primary">Строк нет — измените фильтр или месяц.</div>;
  }
  return (
    <>
      {/* ПК: таблица */}
      <div className="hidden md:block">
        <TableCard.Root size="sm">
          <Table aria-label={admin ? "Начисления" : "История"} size="sm">
            <Table.Header>
              <Table.Head id="at" isRowHeader label="Когда (МСК)" />
              <Table.Head id="what" label="Что" className="px-3" />
              {admin && <Table.Head id="basis" label="Основание" className="px-3" />}
              {admin && <Table.Head id="who" label="Кто" className="px-3" />}
              <Table.Head id="qty" label={admin ? "±" : "Планировок"} className="px-3 text-right" />
              <Table.Head id="bal" label="Остаток" className="px-3 pr-5 text-right" />
            </Table.Header>
            <Table.Body items={rows}>
              {(r: LedgerRow) => (
                <Table.Row id={String(r.id)}>
                  <Table.Cell className="whitespace-nowrap text-secondary">{whenMsk(r.at)}</Table.Cell>
                  <Table.Cell className="px-3 text-primary">
                    <span className={admin ? "font-semibold" : ""}>{admin ? r.label : r.title}</span>
                    {!admin && r.sub && <span className="block text-sm text-tertiary">{r.sub}</span>}
                  </Table.Cell>
                  {admin && <Table.Cell className="px-3 text-secondary">{r.basis}</Table.Cell>}
                  {admin && <Table.Cell className="whitespace-nowrap px-3 text-tertiary">{r.who}</Table.Cell>}
                  <Table.Cell className={`whitespace-nowrap px-3 text-right font-semibold tabular-nums ${plus(r.qty)}`}>{signed(r.qty)}</Table.Cell>
                  <Table.Cell className="whitespace-nowrap px-3 pr-5 text-right tabular-nums text-primary">{num(r.balance)}</Table.Cell>
                </Table.Row>
              )}
            </Table.Body>
          </Table>
        </TableCard.Root>
      </div>
      {/* Телефон: карточки по строкам */}
      <div className="md:hidden">
        <div className="rounded-xl bg-primary p-4 ring-1 ring-inset ring-primary">
          {rows.map((r, i) => (
            <div key={r.id} className={`flex flex-col gap-1 py-3 ${i === 0 ? "pt-0" : "border-t border-secondary"} ${i === rows.length - 1 ? "pb-0" : ""}`}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 break-words text-sm font-semibold text-primary">{admin ? `${r.label}${r.basis ? ` · ${r.basis}` : ""}` : r.title}</span>
                <span className={`shrink-0 text-md font-semibold tabular-nums ${plus(r.qty)}`}>{signed(r.qty)}</span>
              </div>
              <div className="flex items-baseline justify-between gap-3 text-sm text-tertiary">
                <span className="min-w-0 break-words">{[admin ? "" : r.sub, admin ? r.who : "", whenMsk(r.at)].filter(Boolean).join(" · ")}</span>
                <span className="shrink-0 whitespace-nowrap tabular-nums">ост. {num(r.balance)}</span>
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">{foot}</div>
    </>
  );
}

export function LedgerStates({ load, children }: { load: LedgerLoad<{ ledger: LedgerResult } | LedgerResult>; children: ReactNode }) {
  if (load.failed && !load.data) {
    return (
      <div role="alert" className="card flex flex-col items-start gap-3">
        <p className="text-md font-semibold text-primary">Не получилось загрузить</p>
        <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
        <Button size="md" color="secondary" onPress={load.reload}>Повторить</Button>
      </div>
    );
  }
  if (!load.data) {
    return <div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем…" /></div>;
  }
  return <>{children}</>;
}
