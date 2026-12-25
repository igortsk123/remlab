"use client";

// «История» партнёра (макет r7 № 4): что куплено, списано и возвращено по пакету — каждая строка с остатком после неё; «Скачать в Excel» (CSV с разделителем «;»).
// Партнёр сверяет свой расход с нашим: остаток после последней строки равен остатку на экране «Лимит». Исправлений здесь нет — только чтение.

import { Button } from "@/components/base/buttons/button";
import { LedgerFilters, LedgerList, LedgerStates, useLedger } from "@/components/lk/LedgerTable";
import { ledgerParams, type LedgerResult } from "@/lib/lk/ledger-view";

export function IstoriyaView() {
  const load = useLedger<LedgerResult>("/api/lk/istoriya");
  const csv = `/api/lk/istoriya?${new URLSearchParams({ ...Object.fromEntries(ledgerParams({ ...load.query, limit: 100 })), format: "csv" }).toString()}`;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">История</div>
          <p className="mt-1 text-sm text-tertiary">Что куплено, списано и возвращено по вашему пакету</p>
        </div>
        <Button size="md" color="secondary" href={csv} download className="w-full md:w-auto">Скачать в Excel</Button>
      </div>
      <LedgerStates load={load}>
        {load.data && (
          <div className={load.busy ? "flex flex-col gap-4 opacity-70 transition-opacity" : "flex flex-col gap-4 transition-opacity"} aria-busy={load.busy}>
            {load.failed && (
              <p role="alert" className="note">Не удалось обновить. <button type="button" className="font-semibold underline" onClick={load.reload}>Повторить</button></p>
            )}
            <LedgerFilters ledger={load.data} query={load.query} set={load.set} />
            <LedgerList ledger={load.data} admin={false} onMore={load.more} />
            <p className="text-sm text-tertiary">Остаток после каждой строки. Сверьте с вашей выгрузкой — должно сходиться. Сейчас в пакете: {load.data.balance}.</p>
          </div>
        )}
      </LedgerStates>
    </div>
  );
}
