"use client";

// Окно «Пополнить пакет» (кадр 4г) и «Заявка отправлена» (4д): партнёр выбирает размер, видит расчёт «штук × цена = сумма» и отправляет заявку админу.
// Ничего не списывается и не добавляется — пакет ставит администратор. Расчёт на экране и на сервере один и тот же (`quote`).

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { num, parseSize } from "@/lib/admin/partners-view";
import { MAX_SIZE, QUICK, plan, quote, tiers } from "@/lib/lk/limit-view";

export type SentRequest = { qty: number; sum: number };

const ERRORS: Record<string, string> = {
  bad_qty: `Введите размер пакета: целое число от 1 до ${num(MAX_SIZE)}.`,
  rate: "Слишком много заявок подряд. Подождите несколько минут.",
  unauthorized: "Сессия закончилась — войдите снова.",
  server: "Не получилось отправить заявку. Попробуйте ещё раз.",
};

export function TopupDialog({ open, initialQty, onClose, onSent }: { open: boolean; initialQty: number; onClose: () => void; onSent: (r: SentRequest) => void }) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Пополнить пакет">{open && <Form initialQty={initialQty} onClose={onClose} onSent={onSent} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ initialQty, onClose, onSent }: { initialQty: number; onClose: () => void; onSent: (r: SentRequest) => void }) {
  const [text, setText] = useState(String(initialQty));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<SentRequest | null>(null);
  useEffect(() => setError(null), [text]);

  const qty = parseSize(text);
  const q = qty ? quote(qty) : null;
  const problem = text.trim() === "" ? null : qty === null ? ERRORS.bad_qty! : null;

  async function send() {
    if (qty === null) {
      setError(ERRORS.bad_qty!);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const r = await fetch("/api/lk/limit/request", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ qty }) });
      const j = (await r.json().catch(() => ({}))) as { error?: string; qty?: number; sum?: number };
      if (!r.ok) {
        setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
        setSaving(false);
        return;
      }
      setSent({ qty: j.qty ?? qty, sum: j.sum ?? quote(qty).sum });
      setSaving(false);
    } catch {
      setError(ERRORS.server!);
      setSaving(false);
    }
  }

  const close = (
    <button type="button" aria-label="Закрыть" onClick={() => (sent ? onSent(sent) : onClose())} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-fg-quaternary outline-focus-ring hover:text-fg-quaternary_hover focus-visible:outline-2">
      <XClose className="size-5" />
    </button>
  );

  if (sent) {
    return (
      <div className="flex flex-col gap-4 p-5 sm:p-6">
        <div className="flex items-start justify-between gap-4">
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Заявка отправлена</div>
          {close}
        </div>
        <p className="text-sm text-tertiary">
          Свяжемся с вами в течение дня. Размер пакета выставляет администратор RemLab — остаток обновится здесь, как только он подтвердит.
        </p>
        <p className="text-sm font-semibold text-primary">
          Заявка: пакет на {plan(sent.qty)}, {num(sent.sum)}&nbsp;₽
        </p>
        <div className="flex sm:justify-end">
          <Button size="md" color="primary" onPress={() => onSent(sent)} className="w-full sm:w-auto">
            Понятно
          </Button>
        </div>
      </div>
    );
  }

  return (
    <form
      noValidate
      className="flex flex-col gap-4 p-5 sm:p-6"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пополнить пакет</div>
        {close}
      </div>
      <p className="text-sm text-tertiary">Размер пакета выдаёт администратор RemLab. Отправьте заявку — мы свяжемся с вами в течение дня.</p>

      <div className="flex flex-col gap-2">
        <div className="text-sm font-semibold text-primary">Быстрый выбор</div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Быстрый выбор размера">
          {QUICK.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={qty === s}
              onClick={() => setText(String(s))}
              className={`min-h-11 cursor-pointer rounded-full border px-3.5 text-sm font-medium outline-focus-ring focus-visible:outline-2 md:min-h-8 ${
                qty === s ? "border-transparent bg-brand-solid text-white" : "border-primary bg-primary text-secondary hover:bg-primary_hover"
              }`}
            >
              {num(s)}
            </button>
          ))}
        </div>
      </div>

      <Input label="Размер пакета, планировок" inputMode="numeric" value={text} onChange={setText} isInvalid={!!problem} hint={problem ?? "Можно ввести своё число."} />

      {q && (
        <div className="rounded-lg bg-secondary px-4 py-3 text-sm" aria-live="polite">
          <p className="text-md font-semibold text-primary">
            {num(q.qty)} × {q.unit}&nbsp;₽ = {num(q.sum)}&nbsp;₽
          </p>
          <p className="mt-0.5 text-tertiary">Цена за планировку — по коммерческому предложению (от {num(stepFrom(q.qty))} — {q.unit}&nbsp;₽).</p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm font-medium text-error-primary">
          {error}
        </p>
      )}

      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">
          Отмена
        </Button>
        <Button type="submit" size="md" color="primary" isDisabled={qty === null} isLoading={saving} className="w-full sm:w-auto">
          Отправить заявку
        </Button>
      </div>
    </form>
  );
}

/** С какого числа действует цена ступени, в которую попал размер. */
function stepFrom(qty: number): number {
  return tiers().filter((t) => t.from <= qty).at(-1)?.from ?? 1;
}
