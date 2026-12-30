"use client";

// «Админ → Партнёры → <партнёр> → Начисления» (макет r7 № 5): остаток, куплено, ждёт оплаты и журнал с остатком после каждой строки; «Оплата пришла»,
// «Корректировка», «Выгрузить в Excel», «Остановить доступ» / «Вернуть». Исправление — только новой строкой «Корректировка» с причиной: старые не меняются.

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { BadgeWithDot } from "@/components/base/badges/badges";
import { LedgerFilters, LedgerList, LedgerStates, useLedger } from "@/components/lk/LedgerTable";
import { AccessDialog, AdjustDialog, PayDialog } from "@/components/lk/NachisleniyaDialogs";
import { num } from "@/lib/admin/partners-view";
import type { Summary } from "@/lib/admin/nachisleniya";
import { ledgerParams, rubles, type LedgerResult } from "@/lib/lk/ledger-view";

type Load = { summary: Summary; ledger: LedgerResult };

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl bg-primary p-4 ring-1 ring-inset ring-primary">
      <p className="text-sm text-tertiary">{label}</p>
      <p className="mt-1 text-display-xs font-semibold tabular-nums text-primary">{value}</p>
      {sub && <p className="mt-0.5 text-sm text-tertiary">{sub}</p>}
    </div>
  );
}

/** `embedded` — внутри вкладки «Пакет» страницы партнёра (Z177-n56): шапку с «‹ Партнёры», именем и видом пакета показывает страница, здесь — только кнопки. */
export function NachisleniyaView({ partnerId, embedded = false }: { partnerId: string; embedded?: boolean }) {
  const url = `/api/admin/partners/${encodeURIComponent(partnerId)}/nachisleniya`;
  const load = useLedger<Load>(url);
  const [pay, setPay] = useState(false);
  const [adjust, setAdjust] = useState(false);
  const [access, setAccess] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const done = (m: string) => {
    setPay(false);
    setAdjust(false);
    setAccess(false);
    setNotice(m);
    load.reload();
  };
  const s = load.data?.summary;
  const csv = `${url}?${new URLSearchParams({ ...Object.fromEntries(ledgerParams({ ...load.query, limit: 100 })), format: "csv" }).toString()}`;

  return (
    <div className="flex flex-col gap-6">
      <div>
        {!embedded && <Link href="/admin/partners" className="text-sm font-semibold text-tertiary hover:text-secondary">‹ Партнёры</Link>}
        <div className={embedded ? "flex flex-col gap-4 md:flex-row md:items-start md:justify-between" : "mt-2 flex flex-col gap-4 md:flex-row md:items-start md:justify-between"}>
          {embedded ? (
            <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Начисления</div>
          ) : (
          <div>
            <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{s?.name ?? "Начисления"}</div>
            {s && (
              <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-tertiary">
                {s.mode === "live" ? "Платный пакет" : "Тестовый пакет"} ·
                <BadgeWithDot type="pill-color" size="sm" color={s.stopped ? "gray" : "success"}>{s.stopped ? "Остановлен" : "Активен"}</BadgeWithDot>
              </p>
            )}
            {s?.accessNote && <p className="mt-1 text-sm text-secondary" data-testid="prichina-ostanovki">{s.accessNote}</p>}
          </div>
          )}
          {s && (
            <div className="flex flex-col gap-2 md:flex-row">
              <Button size="md" color={embedded ? "secondary" : "primary"} className="w-full md:w-auto" onPress={() => setPay(true)}>Оплата пришла</Button>
              <Button size="md" color="secondary" className="w-full md:w-auto" onPress={() => setAdjust(true)}>Корректировка</Button>
            </div>
          )}
        </div>
      </div>
      {notice && <p role="status" className="note">{notice}</p>}
      <LedgerStates load={load}>
        {load.data && s && (
          <div className={load.busy ? "flex flex-col gap-4 opacity-70 transition-opacity" : "flex flex-col gap-4 transition-opacity"} aria-busy={load.busy}>
            {load.failed && <p role="alert" className="note">Не удалось обновить. <Button size="sm" color="link-color" onPress={load.reload}>Повторить</Button></p>}
            {embedded ? (
              <p className="text-sm text-tertiary" data-testid="kupleno">Куплено {num(s.bought)}{s.boughtRub > 0 ? ` на ${rubles(s.boughtRub)}` : " · оплаченных нет"}</p>
            ) : (
            <div className="grid gap-3 md:grid-cols-3">
              <Tile label="Остаток" value={s.credited > 0 ? `${num(s.remaining)} из ${num(s.credited)}` : "—"} />
              <Tile label="Куплено" value={num(s.paidQty)} sub={s.boughtRub > 0 ? `на ${rubles(s.boughtRub)}` : "оплаченных нет"} />
              <Tile label="Ждёт оплаты" value={num(s.waitingQty)} sub={s.waiting > 0 ? `счетов: ${s.waiting}` : "счетов нет"} />
            </div>
            )}
            <LedgerFilters ledger={load.data.ledger} query={load.query} set={load.set} />
            <LedgerList ledger={load.data.ledger} admin onMore={load.more} />
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <p className="text-sm text-tertiary">Исправление: только новой строкой «Корректировка» с причиной — старые не меняются.</p>
              <div className="flex flex-col gap-2 md:flex-row">
                <Button size="md" color="secondary" href={csv} download className="w-full md:w-auto">Выгрузить в Excel</Button>
                {!embedded && <Button size="md" color={s.stopped ? "secondary" : "secondary-destructive"} className="w-full md:w-auto" onPress={() => setAccess(true)}>{s.stopped ? "Вернуть доступ" : "Остановить доступ…"}</Button>}
              </div>
            </div>
          </div>
        )}
      </LedgerStates>
      {s && (
        <>
          <PayDialog open={pay} partnerId={partnerId} partnerName={s.name} invoices={s.invoices} onClose={() => setPay(false)} onDone={done} />
          <AdjustDialog open={adjust} partnerId={partnerId} partnerName={s.name} remaining={s.remaining} onClose={() => setAdjust(false)} onDone={done} />
          <AccessDialog target={access ? { id: partnerId, name: s.name, stopped: s.stopped } : null} onClose={() => setAccess(false)} onDone={done} />
        </>
      )}
    </div>
  );
}
