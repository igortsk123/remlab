"use client";

// Окно «Пополнить» (правки 5 и 6 владельца): любое число планировок → расчёт по сетке → данные для счёта → «Получить счёт» → «Скачать счёт (PDF)».
// Цена за штуку — по ступени объёма этого пакета (п. 2.1–2.2 договора); расчёт на экране и на сервере один и тот же (`quote`). Ничего не списывается и не добавляется:
// планировки зачисляются, когда придёт оплата (администратор подтверждает).

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { num, parseSize } from "@/lib/admin/partners-view";
import USLOVIYA from "@/lib/lk/usloviya.json";
import { MAX_SIZE, QUICK, plan, quote } from "@/lib/lk/limit-view";
import { checkBuyer, digits, type Buyer } from "@/lib/lk/buyer";

export type SentRequest = { id: number; nomer: string; qty: number; unit: number; sum: number };

const ERRORS: Record<string, string> = {
  bad_qty: `Введите число планировок: целое от 1 до ${num(MAX_SIZE)}.`,
  bad_name: "Введите название организации или ИП (от 2 знаков).",
  bad_inn: "Проверьте ИНН: 10 цифр у организации, 12 у ИП.",
  bad_kpp: "КПП — 9 цифр, и только у организации.",
  no_contract: "Нет договора — обратитесь к менеджеру: счёт выставляется по договору.",
  rate: "Слишком много счетов подряд. Подождите несколько минут.",
  unauthorized: "Сессия закончилась — войдите снова.",
  server: "Не получилось выставить счёт. Попробуйте ещё раз.",
};

export const invoiceUrl = (id: number): string => `/api/lk/limit/invoice/${id}`;

/** Ссылка-кнопка «Скачать счёт»: настоящая ссылка на файл (не переход по сайту), поэтому не `Button`. */
export function InvoiceLink({ id, nomer, primary = false }: { id: number; nomer?: string | null; primary?: boolean }) {
  return (
    <a
      href={invoiceUrl(id)}
      download
      className={`inline-flex min-h-11 items-center justify-center rounded-lg px-4 text-sm font-semibold outline-focus-ring focus-visible:outline-2 md:min-h-9 ${
        primary ? "bg-brand-solid text-white hover:bg-brand-solid_hover" : "border border-primary bg-primary text-secondary hover:bg-primary_hover"
      }`}
    >
      Скачать счёт{nomer ? ` № ${nomer}` : ""} (PDF)
    </a>
  );
}

type Props = { open: boolean; initialQty: number; buyer: Buyer; onClose: () => void; onSent: (r: SentRequest) => void };

export function TopupDialog({ open, ...rest }: Props) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && rest.onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Пополнить">{open && <Form {...rest} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ initialQty, buyer, onClose, onSent }: Omit<Props, "open">) {
  const [text, setText] = useState(String(initialQty));
  const [name, setName] = useState(buyer.name);
  const [inn, setInn] = useState(buyer.inn);
  const [kpp, setKpp] = useState(buyer.kpp);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [sent, setSent] = useState<SentRequest | null>(null);
  useEffect(() => setError(null), [text, name, inn, kpp]);

  const qty = parseSize(text);
  const q = qty ? quote(qty) : null;
  const qtyProblem = text.trim() === "" ? null : qty === null ? ERRORS.bad_qty! : null;
  const b = checkBuyer({ name, inn, kpp });
  // Подсказку по полю показываем, когда человек с ним поработал: ИНН — как только введены все цифры, остальное — после попытки отправить.
  const innDigits = digits(inn);
  const innProblem = !b.ok && b.error === "bad_inn" && innDigits !== "" && (touched || innDigits.length === 10 || innDigits.length === 12) ? ERRORS.bad_inn! : null;
  const nameProblem = touched && !b.ok && b.error === "bad_name" ? ERRORS.bad_name! : null;
  const kppProblem = !b.ok && b.error === "bad_kpp" ? ERRORS.bad_kpp! : null;
  // У ИП (12 цифр) КПП не бывает: перешли с организации на ИП — прежний КПП убираем сами, чтобы он не мешал отправке
  useEffect(() => {
    if (innDigits.length === 12) setKpp("");
  }, [innDigits.length]);
  const showKpp = innDigits.length === 10 || (innDigits.length !== 12 && digits(kpp) !== "");

  async function send() {
    setTouched(true);
    if (qty === null) {
      setError(ERRORS.bad_qty!);
      return;
    }
    if (!b.ok) return;   // причина уже написана под своим полем (touched включил подсказки) — внизу не дублируем
    setSaving(true);
    setError(null);
    try {
      const r = await fetch("/api/lk/limit/request", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ qty, name: b.buyer.name, inn: b.buyer.inn, kpp: b.buyer.kpp }) });
      const j = (await r.json().catch(() => ({}))) as { error?: string } & Partial<SentRequest>;
      if (!r.ok || j.id === undefined || j.nomer === undefined) {
        setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
        setSaving(false);
        return;
      }
      setSent({ id: j.id, nomer: j.nomer, qty: j.qty ?? qty, unit: j.unit ?? 0, sum: j.sum ?? 0 });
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
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Счёт № {sent.nomer} выставлен</div>
          {close}
        </div>
        <p className="text-md font-semibold text-primary">
          {plan(sent.qty)} × {sent.unit}&nbsp;₽ = {num(sent.sum)}&nbsp;₽
        </p>
        <p className="text-sm text-tertiary">
          Оплатите по реквизитам из счёта в течение {USLOVIYA.oplataRabDnej} рабочих дней. В назначении платежа укажите номер счёта. Планировки появятся в лимите, как только оплата придёт.
        </p>
        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <Button size="md" color="secondary" onPress={() => onSent(sent)} className="w-full sm:w-auto">
            Закрыть
          </Button>
          <InvoiceLink id={sent.id} primary />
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
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пополнить</div>
        {close}
      </div>
      <p className="text-sm text-tertiary">Выберите, сколько планировок нужно, — сразу выставим счёт на оплату.</p>

      <div className="flex flex-col gap-2">
        <div className="text-sm font-semibold text-primary">Быстрый выбор</div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Быстрый выбор количества">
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

      <Input label="Сколько планировок" inputMode="numeric" value={text} onChange={setText} isInvalid={!!qtyProblem} hint={qtyProblem ?? "Можно ввести любое число."} />

      {q && (
        <div className="rounded-lg bg-secondary px-4 py-3 text-sm" aria-live="polite">
          <p className="text-md font-semibold text-primary">
            {num(q.qty)} × {q.unit}&nbsp;₽ = {num(q.sum)}&nbsp;₽
          </p>
          <p className="mt-0.5 text-tertiary">
            Цена за планировку — по ступени «от {num(q.from)}» и остаётся такой на весь этот пакет.
          </p>
          {q.toNext !== null && q.nextRub !== null && (
            <p className="mt-0.5 text-tertiary">
              Если взять ещё {num(q.toNext)}, цена за каждую упадёт до {q.nextRub}&nbsp;₽.
            </p>
          )}
        </div>
      )}

      <div className="flex flex-col gap-3 border-t border-secondary pt-4">
        <div className="text-sm font-semibold text-primary">Данные для счёта</div>
        <Input label="Организация или ИП" placeholder="ИП Иванов Иван Иванович" value={name} onChange={setName} isInvalid={!!nameProblem} hint={nameProblem ?? "Как в договоре и банке"} autoComplete="organization" />
        <Input label="ИНН" inputMode="numeric" placeholder="10 или 12 цифр" value={inn} onChange={setInn} isInvalid={!!innProblem} hint={innProblem ?? "10 цифр у организации, 12 у ИП"} />
        {showKpp && <Input label="КПП" inputMode="numeric" placeholder="9 цифр" value={kpp} onChange={setKpp} isInvalid={!!kppProblem} hint={kppProblem ?? "Если у вас организация. Не обязательно"} />}
      </div>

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
          Получить счёт
        </Button>
      </div>
    </form>
  );
}
