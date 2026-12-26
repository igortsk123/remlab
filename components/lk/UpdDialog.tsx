"use client";

// Окно «УПД к счёту» в «Админ → Счета → Оплачены» (Z139, макет z139/maket-3): номер и дата УПД, что в документе, проверка реквизитов, скачать XML (ФНС 5.03) или PDF.
// В ЭДО ничего не отправляем: файл загружает оператор ЭДО. Каждое скачивание пишется в журнал (ручка `/api/admin/scheta/<id>/upd`). Не хватает реквизитов — скачать нельзя, видно, чего именно.

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import type { InvoiceRow } from "@/lib/admin/nachisleniya";
import type { UpdPreview } from "@/lib/admin/upd";
import { rubles, ruDay, whenMsk } from "@/lib/lk/ledger-view";

const ERRORS: Record<string, string> = {
  bad_no: "Номер: до 40 знаков — буквы, цифры и / _ . -.",
  bad_date: "Дата: ДД.ММ.ГГГГ, не раньше дня оплаты и не позже сегодня.",
  not_paid: "Счёт ещё не оплачен — УПД выписывают после оплаты.",
  not_found: "Такого счёта больше нет — обновите список.",
  not_ready: "Не хватает реквизитов — список выше.",
  forbidden: "Не получилось: обновите страницу и войдите заново.",
  server: "Не получилось. Попробуйте ещё раз.",
};

/** «26.12.2026» → «2026-12-26»; не дата → null. */
export const isoFromRu = (s: string): string | null => {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(s.trim());
  return m ? `${m[3]}-${m[2]}-${m[1]}` : null;
};
/** Чего нет у покупателя, без слова «покупатель:» — «ОГРН, адрес». */
const bezPodpisi = (l: string[]): string => l.map((x) => x.replace(/^[^:]+: /, "")).join(", ");

export function UpdDialog({ invoice, onClose, onDone }: { invoice: InvoiceRow | null; onClose: () => void; onDone: () => void }) {
  return (
    <ModalOverlay isOpen={invoice !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[560px]">
        <Dialog aria-label="УПД к счёту">{invoice && <Form key={invoice.id} invoice={invoice} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ invoice, onClose, onDone }: { invoice: InvoiceRow; onClose: () => void; onDone: () => void }) {
  const url = `/api/admin/scheta/${invoice.id}/upd`;
  const [p, setP] = useState<UpdPreview | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [nomer, setNomer] = useState("");
  const [data, setData] = useState("");
  const [busy, setBusy] = useState<"xml" | "pdf" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function load() {
    setLoadError(false);
    try {
      const r = await fetch(url, { cache: "no-store" });
      if (!r.ok) throw new Error();
      const j = (await r.json()) as UpdPreview;
      setP(j);
      setNomer((v) => v || j.nomer);
      setData((v) => v || ruDay(j.data));
    } catch {
      setLoadError(true);
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function download(format: "xml" | "pdf") {
    if (busy || !p) return;
    const iso = isoFromRu(data);
    if (iso === null) return setError(ERRORS.bad_date!);
    setBusy(format);
    setError(null);
    setDone(null);
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ nomer, data: iso, format }) });
      if (!r.ok) {
        const j = (await r.json().catch(() => ({}))) as { error?: string };
        setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
        if (j.error === "not_ready") void load();
      } else {
        const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? `upd.${format}`;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(await r.blob());
        a.download = name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
        setDone(`Скачано: ${name}`);
        void load();
        onDone();
      }
    } catch {
      setError(ERRORS.server!);
    }
    setBusy(null);
  }

  const ready = p?.ready === true;
  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">УПД к счёту № {invoice.nomer}</div>
          <p className="mt-0.5 text-sm text-tertiary">{invoice.partnerName} · {rubles(invoice.sum)}{invoice.paidOn ? ` · оплачен ${ruDay(invoice.paidOn).slice(0, 5)}` : ""}</p>
        </div>
        <button type="button" aria-label="Закрыть" onClick={onClose} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-fg-quaternary outline-focus-ring hover:bg-primary_hover hover:text-fg-quaternary_hover focus-visible:outline-2">
          <XClose className="size-5" />
        </button>
      </div>

      {!p && !loadError && (
        <div className="flex items-center justify-center py-8">
          <LoadingIndicator type="line-simple" size="md" label="Загружаем…" />
        </div>
      )}
      {loadError && (
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="note">Не получилось загрузить. Проверьте соединение.</p>
          <Button type="button" size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      )}

      {p && (
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3">
            <Input label="Номер УПД" value={nomer} onChange={(v) => { setNomer(v); setError(null); }} />
            <Input label="Дата УПД" inputMode="numeric" placeholder="ДД.ММ.ГГГГ" value={data} onChange={(v) => { setData(v); setError(null); }}
              hint={p.minData ? `от ${ruDay(p.minData)}` : undefined} />
          </div>

          <div className="rounded-lg bg-secondary px-4 py-3">
            <div className="text-xs font-semibold text-tertiary">Что в документе</div>
            <p className="mt-1 text-sm text-primary">{p.line}</p>
            <p className="mt-1 text-xs text-tertiary">Статус 2 — только передаточный документ (продавец на УСН, без НДС).</p>
          </div>

          <div className="flex flex-col gap-1">
            <div className="text-xs font-semibold text-tertiary">Проверка перед выгрузкой</div>
            {p.missingSeller.length === 0
              ? <p className="text-sm font-semibold text-success-primary">✓ Реквизиты продавца: ИП, ИНН, адрес</p>
              : <p role="alert" className="text-sm font-semibold text-error-primary">✗ У продавца нет: {bezPodpisi(p.missingSeller)}</p>}
            {p.missingBuyer.length === 0
              ? <p className="text-sm font-semibold text-success-primary">✓ Реквизиты покупателя: название, ИНН, КПП, ОГРН, адрес</p>
              : <p role="alert" className="text-sm font-semibold text-error-primary">✗ У покупателя нет: {bezPodpisi(p.missingBuyer)}</p>}
            {p.missingBuyer.length > 0 && (
              <p className="text-sm text-tertiary">
                Партнёр заполняет их в кабинете, в разделе «Компания». Пока их нет, выгрузка закрыта: оператор ЭДО такой файл не примет.{" "}
                <a className="font-semibold underline" href={`/admin/partners/${encodeURIComponent(p.partnerId)}`}>Открыть партнёра</a>
              </p>
            )}
            <p className="text-sm font-semibold text-success-primary">✓ Формат ФНС 5.03; образцы сверены со схемой ФНС</p>
          </div>

          {p.history.length > 0 && (
            <p className="text-sm text-tertiary">
              Выгружали: {p.history.slice(0, 3).map((h) => `${h.format.toUpperCase()} № ${h.nomer} от ${ruDay(h.date)} (${whenMsk(h.at)})`).join("; ")}
            </p>
          )}
          {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
          {done && <p role="status" className="text-sm font-medium text-success-primary">{done}</p>}
          <div className="flex flex-col-reverse gap-3 sm:flex-row sm:flex-wrap">
            <Button type="button" size="md" color="primary" isLoading={busy === "xml"} isDisabled={!ready || busy !== null} onPress={() => void download("xml")} className="w-full sm:w-auto">
              {ready ? "Скачать XML (ФНС 5.03)" : "Скачать XML (недоступно)"}
            </Button>
            <Button type="button" size="md" color="secondary" isLoading={busy === "pdf"} isDisabled={!ready || busy !== null} onPress={() => void download("pdf")} className="w-full sm:w-auto">
              {ready ? "Скачать PDF" : "Скачать PDF (недоступно)"}
            </Button>
            <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Закрыть</Button>
          </div>
          <p className="text-xs text-tertiary">Мы ничего не отправляем в ЭДО: файл загружает оператор ЭДО. Каждая выгрузка пишется в журнал.</p>
        </div>
      )}
    </div>
  );
}
