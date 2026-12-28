"use client";

// Окна «Админа» по макетам r7 № 2, 3 и 5: «Оплата пришла» (счёт, дата, № платёжки — планировки считает система по цене счёта),
// «Корректировка» (± N с причиной — новая строка журнала) и «Остановить доступ» / «Вернуть». Всё — на ручки `/api/admin/partners/<id>/…`.

import { useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { num } from "@/lib/admin/partners-view";
import { REASON_MAX, REASON_MIN, rubles, ruDay } from "@/lib/lk/ledger-view";

export type PayInvoice = { id: number; nomer: string; qty: number; unit: number; sum: number; status: "open" | "cancelled"; at: string };

const ERRORS: Record<string, string> = {
  invoice_used: "Этот счёт уже зачтён. Обновите страницу.",
  invoice_not_found: "Такого счёта у партнёра нет. Обновите страницу.",
  bad_date: "Дата оплаты — настоящий день: не раньше даты счёта и не позже сегодняшнего.",
  bad_pay_no: "Укажите номер платёжки (до 40 знаков).",
  bad_qty: "Число — целое, не ноль и не больше 100 000.",
  bad_reason: `Причина — от ${REASON_MIN} до ${REASON_MAX} знаков.`,
  below_zero: "Остаток не может стать меньше нуля.",
  not_found: "Партнёра уже нет. Обновите страницу.",
  forbidden: "Откройте «Админ» заново и повторите.",
  server: "Не получилось. Попробуйте ещё раз.",
};

/** Суточный потолок ручных начислений (`lib/admin/porogi.json`): понятная надпись с числами. */
export const dailyText = (used?: number, max?: number): string =>
  `Суточный потолок ручных начислений: за последние 24 часа уже ${(used ?? 0).toLocaleString("ru-RU")} из ${(max ?? 0).toLocaleString("ru-RU")} планировок. Больше — только по слову владельца.`;

async function post(url: string, body: unknown): Promise<string | null> {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), cache: "no-store" });
    if (r.ok) return null;
    const j = (await r.json().catch(() => ({}))) as { error?: string; used?: number; max?: number };
    if (j.error === "daily_limit") return dailyText(j.used, j.max);
    return ERRORS[j.error ?? "server"] ?? ERRORS.server!;
  } catch {
    return ERRORS.server!;
  }
}

function Close({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" aria-label="Закрыть" onClick={onClick} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-tertiary outline-focus-ring hover:bg-primary_hover focus-visible:outline-2">
      <XClose className="size-5" />
    </button>
  );
}

function Shell({ open, label, onClose, children }: { open: boolean; label: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]"><Dialog aria-label={label}>{open && children}</Dialog></Modal>
    </ModalOverlay>
  );
}

function Actions({ onClose, saving, ok, disabled, danger = false }: { onClose: () => void; saving: boolean; ok: { label: string; go: () => void }; disabled?: boolean; danger?: boolean }) {
  return (
    <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
      <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
      <Button type="button" size="md" color={danger ? "primary-destructive" : "primary"} onPress={ok.go} isLoading={saving} isDisabled={disabled} className="w-full sm:w-auto">{ok.label}</Button>
    </div>
  );
}

const today = (): string => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(new Date());

// ───────── Оплата пришла ─────────

export function PayDialog({ open, partnerId, partnerName, invoices, preselect, onClose, onDone }: {
  open: boolean; partnerId: string; partnerName: string; invoices: PayInvoice[]; preselect?: number; onClose: () => void; onDone: (msg: string) => void;
}) {
  return (
    <Shell open={open} label="Оплата пришла" onClose={onClose}>
      <PayForm partnerId={partnerId} partnerName={partnerName} invoices={invoices} preselect={preselect} onClose={onClose} onDone={onDone} />
    </Shell>
  );
}

function PayForm({ partnerId, partnerName, invoices, preselect, onClose, onDone }: { partnerId: string; partnerName: string; invoices: PayInvoice[]; preselect?: number; onClose: () => void; onDone: (m: string) => void }) {
  const first = invoices.find((i) => i.id === preselect) ?? invoices.find((i) => i.status === "open") ?? invoices[0];
  const [pick, setPick] = useState<number | null>(first?.id ?? null);
  const [date, setDate] = useState(today());
  const [payNo, setPayNo] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inv = invoices.find((i) => i.id === pick) ?? null;

  async function go() {
    if (!inv || saving) return;
    setSaving(true);
    setError(null);
    const e = await post(`/api/admin/partners/${encodeURIComponent(partnerId)}/nachisleniya`, { action: "paid", invoiceId: inv.id, paidOn: date, payNo });
    if (e) {
      setError(e);
      setSaving(false);
      return;
    }
    onDone(`Счёт № ${inv.nomer} оплачен: ${partnerName} +${num(inv.qty)} планировок.`);
  }

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Оплата пришла</div>
          <p className="mt-1 text-sm text-tertiary">{partnerName}</p>
        </div>
        <Close onClick={onClose} />
      </div>
      {invoices.length === 0 ? (
        <p className="text-sm text-tertiary">Нет выставленных счетов к зачёту. Партнёр выставляет счёт на экране «Лимит» → «Пополнить».</p>
      ) : (
        <>
          <div role="radiogroup" aria-label="Счёт" className="flex flex-col gap-2">
            {invoices.map((i) => (
              <label key={i.id} className={`flex cursor-pointer items-start gap-3 rounded-xl p-3 ring-1 ring-inset ${pick === i.id ? "bg-brand-primary ring-brand" : "bg-primary ring-primary"}`}>
                <input type="radio" name="invoice" className="mt-1 size-4" checked={pick === i.id} onChange={() => setPick(i.id)} />
                <span className="min-w-0 text-sm">
                  <span className="block font-semibold text-primary">Счёт № {i.nomer} · {rubles(i.sum)}</span>
                  <span className="block text-tertiary">{num(i.qty)} × {num(i.unit)} ₽ · {i.status === "open" ? "ждёт оплаты" : "заменён новым счётом"}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Дата оплаты" type="date" value={date} onChange={setDate} />
            <Input label="№ платёжки" placeholder="Например, 481" value={payNo} onChange={setPayNo} isInvalid={error !== null && payNo.trim() === ""} />
          </div>
          {inv && <p className="text-sm text-tertiary">В пакет партнёра добавится {num(inv.qty)} по цене счёта ({num(inv.unit)} ₽). Дата {ruDay(date)} и № платёжки попадут в журнал.</p>}
        </>
      )}
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      {invoices.length > 0 && <Actions onClose={onClose} saving={saving} ok={{ label: inv ? `Оплата пришла — добавить ${num(inv.qty)}` : "Оплата пришла", go: () => void go() }} disabled={!inv || payNo.trim() === "" || date === ""} />}
    </div>
  );
}

// ───────── Корректировка ─────────

export function AdjustDialog({ open, partnerId, partnerName, remaining, onClose, onDone }: { open: boolean; partnerId: string; partnerName: string; remaining: number; onClose: () => void; onDone: (m: string) => void }) {
  return (
    <Shell open={open} label="Корректировка" onClose={onClose}>
      <AdjustForm partnerId={partnerId} partnerName={partnerName} remaining={remaining} onClose={onClose} onDone={onDone} />
    </Shell>
  );
}

function AdjustForm({ partnerId, partnerName, remaining, onClose, onDone }: { partnerId: string; partnerName: string; remaining: number; onClose: () => void; onDone: (m: string) => void }) {
  const [qtyText, setQtyText] = useState("");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const qty = /^[+\-\u2212]?\d{1,6}$/.test(qtyText.trim()) ? Number(qtyText.trim().replace("\u2212", "-")) : NaN;
  const okQty = Number.isInteger(qty) && qty !== 0;
  const okReason = reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX;

  async function go() {
    if (!okQty || !okReason || saving) return;
    setSaving(true);
    setError(null);
    const e = await post(`/api/admin/partners/${encodeURIComponent(partnerId)}/nachisleniya`, { action: "adjust", qty, reason });
    if (e) {
      setError(e);
      setSaving(false);
      return;
    }
    onDone(`Корректировка ${qty > 0 ? "+" : "\u2212"}${num(Math.abs(qty))} записана: ${partnerName}, теперь ${num(remaining + qty)}.`);
  }

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Корректировка</div>
          <p className="mt-1 text-sm text-tertiary">{partnerName} · сейчас {num(remaining)}</p>
        </div>
        <Close onClick={onClose} />
      </div>
      <p className="text-sm text-tertiary">Старые строки журнала не меняются: исправление — новая строка «Корректировка» с причиной. Партнёр увидит её в своей «Истории».</p>
      <Input label="На сколько планировок" inputMode="numeric" placeholder="Например, 5 или −3" value={qtyText} onChange={setQtyText} isInvalid={qtyText !== "" && !okQty} hint={okQty ? `Станет: ${num(remaining + qty)}` : "Плюс — добавить, минус — убрать"} autoFocus />
      <Input label="Причина (для журнала)" placeholder="Например, дубль загрузки по заданию G7xfbL" value={reason} onChange={setReason} isInvalid={reason !== "" && !okReason} hint={`${REASON_MIN}–${REASON_MAX} знаков`} />
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <Actions onClose={onClose} saving={saving} ok={{ label: "Записать", go: () => void go() }} disabled={!okQty || !okReason} />
    </div>
  );
}

// ───────── Остановить доступ / Вернуть ─────────

export type AccessTarget = { id: string; name: string; stopped: boolean };

export function AccessDialog({ target, onClose, onDone }: { target: AccessTarget | null; onClose: () => void; onDone: (m: string) => void }) {
  return (
    <Shell open={target !== null} label={target?.stopped ? "Вернуть доступ" : "Остановить доступ"} onClose={onClose}>
      {target && <AccessForm target={target} onClose={onClose} onDone={onDone} />}
    </Shell>
  );
}

function AccessForm({ target, onClose, onDone }: { target: AccessTarget; onClose: () => void; onDone: (m: string) => void }) {
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stopping = !target.stopped;
  const okReason = !stopping || (reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX);

  async function go() {
    if (!okReason || saving) return;
    setSaving(true);
    setError(null);
    const e = await post(`/api/admin/partners/${encodeURIComponent(target.id)}/dostup`, { stopped: stopping, reason });
    if (e) {
      setError(e);
      setSaving(false);
      return;
    }
    onDone(stopping ? `Доступ партнёра «${target.name}» остановлен.` : `Доступ партнёра «${target.name}» возвращён.`);
  }

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{stopping ? "Остановить доступ?" : "Вернуть доступ?"}</div>
        <Close onClick={onClose} />
      </div>
      <p className="text-sm font-semibold text-primary">{target.name}</p>
      {stopping ? (
        <>
          <p className="text-sm text-tertiary">Партнёр не войдёт в кабинет, API перестанет принимать новые планировки. Готовые планировки по ключу API он читает до конца срока. Туры покупателей остаются.</p>
          <Input label="Причина (для журнала)" placeholder="Например, договор расторгнут" value={reason} onChange={setReason} isInvalid={reason !== "" && !okReason} hint={`${REASON_MIN}–${REASON_MAX} знаков`} autoFocus />
        </>
      ) : (
        <p className="text-sm text-tertiary">Партнёр снова входит в кабинет и отправляет планировки; остаток в пакете прежний.</p>
      )}
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <Actions onClose={onClose} saving={saving} danger={stopping} ok={{ label: stopping ? "Остановить доступ" : "Вернуть доступ", go: () => void go() }} disabled={!okReason} />
    </div>
  );
}
