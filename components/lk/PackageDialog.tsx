"use client";

// Окна «Пакет партнёра» (макет, кадр 8б) и «Добавить партнёра» (8в). Размер — новый ИТОГ; остаток = размер − использовано.
// Меньше уже выданного поставить нельзя (❓28). Сохранение — один запрос; пока идёт, кнопки закрыты (двойной клик не нужен, сервер тоже защищён).

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Toggle } from "@/components/base/toggle/toggle";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import type { PartnerItem } from "@/lib/admin/partners";
import { KIND_LABEL, PAID_FROM, QUICK_SIZES, MAX_SIZE, chargeOf, num, parseSize, remainingAfter } from "@/lib/admin/partners-view";

export type PackageTarget = { kind: "add" } | { kind: "edit"; partner: PartnerItem };
export type Saved = { id: string; name: string; remaining: number; size: number; added: boolean };

const ERRORS: Record<string, string> = {
  bad_name: "Введите название: от 2 до 80 знаков.",
  bad_email: "Проверьте почту: не похоже на адрес.",
  bad_phone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  phone_taken: "Этот номер уже подключён к другому партнёру.",
  bad_size: `Введите размер пакета: целое число от 1 до ${num(MAX_SIZE)}.`,
  name_taken: "Партнёр с таким названием уже есть.",
  not_found: "Такого партнёра больше нет — обновите список.",
  server: "Не получилось сохранить. Попробуйте ещё раз.",
};

export function PackageDialog({ target, onClose, onSaved }: { target: PackageTarget | null; onClose: () => void; onSaved: (s: Saved) => void }) {
  return (
    <ModalOverlay isOpen={target !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label={target?.kind === "edit" ? "Пакет партнёра" : "Добавить партнёра"}>
          {target && <Form key={target.kind === "edit" ? target.partner.id : "add"} target={target} onClose={onClose} onSaved={onSaved} />}
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

/** Строка про деньги: ровно то, что спишет расчёт — разница с выданным по цене ступени КП (`chargeOf`). */
function chargeLine(size: number, issued: number, kind: "test" | "paid", invoiceUnit?: number): string {
  const c = chargeOf(size, issued, invoiceUnit);
  if (c.delta === 0) return "Размер не меняется: ничего не добавится и не будет к оплате";
  if (kind === "test") return `Добавится ${num(c.delta)} планировок, тестовый пакет бесплатный`;
  return `Добавится ${num(c.delta)} планировок × ${c.unit} ₽ = ${num(c.sum)} ₽ к оплате (${invoiceUnit !== undefined ? "цена из счёта партнёра" : `цена по сетке для ${num(size)}`})`;
}

function Form({ target, onClose, onSaved }: { target: PackageTarget; onClose: () => void; onSaved: (s: Saved) => void }) {
  const edit = target.kind === "edit" ? target.partner : null;
  const issued = edit ? edit.size : 0;
  const used = edit ? edit.size - edit.remaining : 0;
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [sizeText, setSizeText] = useState(edit ? String(edit.size) : "10");
  const [lowMail, setLowMail] = useState(edit ? edit.lowMail : true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameProblem, setNameProblem] = useState<string | null>(null);
  useEffect(() => {
    setError(null);
    setNameProblem(null);
  }, [name, email, phone, sizeText]);

  const size = parseSize(sizeText);
  const tooSmall = edit !== null && size !== null && size < issued;
  const sizeProblem = sizeText.trim() === "" ? null : size === null ? ERRORS.bad_size : tooSmall ? `Нельзя поставить меньше уже выданного: сейчас ${num(issued)}.` : null;
  const invoiceUnit = edit?.request && edit.request.qty > 0 ? Math.round(edit.request.sum / edit.request.qty) : undefined;
  const kind = size ? chargeOf(size, issued, invoiceUnit).kind : null;
  // Кнопка «Добавить партнёра» всегда активна: без названия она не молчит, а говорит, чего не хватает (правка дизайнера C6).
  const canSave = size !== null && !tooSmall && !saving;
  // Письмо без адреса уйдёт в никуда: у нового партнёра без почты переключатель выключен и недоступен (B5, C7).
  const hasEmail = edit !== null || email.trim() !== "";
  const mailOn = lowMail && hasEmail;

  async function save() {
    if (!edit && name.trim().length < 2) {
      setNameProblem(ERRORS.bad_name!);
      return;
    }
    if (!canSave || size === null) return;
    setSaving(true);
    setError(null);
    try {
      const r = await fetch(edit ? `/api/admin/partners/${encodeURIComponent(edit.id)}/package` : "/api/admin/partners", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(edit ? { size, lowMail } : { name, email, phone, size, lowMail: mailOn }),
      });
      const j = (await r.json().catch(() => ({}))) as { error?: string; issued?: number; id?: string; remaining?: number };
      if (!r.ok) {
        if (j.error === "bad_name") setNameProblem(ERRORS.bad_name!);
        setError(j.error === "below_issued" ? `Нельзя поставить меньше уже выданного: сейчас ${num(j.issued ?? issued)}.` : (ERRORS[j.error ?? "server"] ?? ERRORS.server!));
        setSaving(false);
        return;
      }
      onSaved({ id: edit ? edit.id : (j.id ?? ""), name: edit ? edit.name : name.trim(), remaining: j.remaining ?? size, size, added: !edit });
    } catch {
      setError(ERRORS.server!);
      setSaving(false);
    }
  }

  const sizeHint = edit ? `От ${PAID_FROM} планировок пакет считается платным, до ${PAID_FROM} — тестовым.` : `Тест — 10 планировок, платные — от ${PAID_FROM}.`;

  return (
    <form
      noValidate
      className="flex flex-col gap-4 p-5 sm:p-6"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{edit ? "Пакет партнёра" : "Добавить партнёра"}</div>
          <p className="mt-0.5 text-sm text-tertiary">{edit ? edit.name : "Название, телефон для входа, почта для писем и размер пакета"}</p>
        </div>
        <button type="button" aria-label="Закрыть" onClick={onClose} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-fg-quaternary outline-focus-ring hover:text-fg-quaternary_hover focus-visible:outline-2">
          <XClose className="size-5" />
        </button>
      </div>

      {edit && (
        <p className="note">
          Сейчас: осталось {num(edit.remaining)} из {num(edit.size)}, использовано {num(used)}. Если поставить новый размер, остаток пересчитывается.
        </p>
      )}

      {edit?.request && (
        <div className="flex flex-col gap-2 rounded-lg border border-brand bg-brand-primary px-4 py-3 text-sm">
          <p className="text-primary">
            <b className="font-semibold">Заявка партнёра:</b> {num(edit.request.qty)} × {num(Math.round(edit.request.sum / edit.request.qty))}&nbsp;₽ = {num(edit.request.sum)}&nbsp;₽
          </p>
          <Button type="button" size="sm" color="secondary" className="w-full sm:w-auto sm:self-start" onPress={() => setSizeText(String(issued + edit.request!.qty))}>
            Поставить {num(issued + edit.request.qty)}
          </Button>
        </div>
      )}

      {!edit && (
        <>
          <Input label="Название партнёра" placeholder="Например, Студия «Лофт»" hint={nameProblem ?? "Так партнёр будет называться в списке"} isInvalid={nameProblem !== null} value={name} onChange={setName} isRequired hideRequiredIndicator autoFocus />
          <Input label="Телефон для входа в кабинет" type="tel" inputMode="tel" placeholder="+7 900 123-45-67" hint="Не обязательно: можно указать позже в окне «Вход». По номеру партнёр получает код в Телеграм" value={phone} onChange={setPhone} />
          <Input label="Почта партнёра" type="email" placeholder="name@example.ru" hint="На неё уйдёт письмо, когда останется 15 % пакета" value={email} onChange={setEmail} />
        </>
      )}

      <Input label="Размер пакета, планировок" inputMode="numeric" value={sizeText} onChange={setSizeText} isInvalid={!!sizeProblem} hint={sizeProblem ?? sizeHint} autoFocus={!!edit} />

      <div className="flex flex-wrap gap-2" role="group" aria-label="Быстрый выбор размера">
        {QUICK_SIZES.map((s) => (
          <button
            key={s}
            type="button"
            aria-pressed={size === s}
            disabled={edit !== null && s < issued}
            onClick={() => setSizeText(String(s))}
            className={`min-h-11 cursor-pointer rounded-full border px-3.5 text-sm font-medium outline-focus-ring focus-visible:outline-2 disabled:cursor-not-allowed disabled:opacity-40 md:min-h-8 ${
              size === s ? "border-transparent bg-brand-solid text-white" : "border-primary bg-primary text-secondary hover:bg-primary_hover"
            }`}
          >
            {num(s)}
          </button>
        ))}
      </div>

      {size !== null && !tooSmall && kind && (
        <div className="rounded-lg bg-secondary px-4 py-3 text-sm" aria-live="polite">
          <p className="font-semibold text-primary">Тип пакета: {KIND_LABEL[kind]}</p>
          <p className="mt-0.5 text-primary">
            {edit ? "Станет" : "Будет"}: осталось {num(remainingAfter(size, used))} из {num(size)}
            {edit ? ` (${num(used)} уже использовано)` : ""}
          </p>
          <p className="mt-0.5 text-tertiary">{chargeLine(size, issued, kind, invoiceUnit)}</p>
        </div>
      )}

      <Toggle size="sm" isSelected={mailOn} isDisabled={!hasEmail} onChange={setLowMail} label="Написать партнёру, когда останется 15 %" hint={hasEmail ? "Письмо уйдёт один раз на почту партнёра из ЛК" : "Укажите почту, чтобы включить письмо"} />

      {error && (
        <p role="alert" className="text-sm font-medium text-error-primary">
          {error}
        </p>
      )}

      <div className="sticky bottom-0 -mx-5 -mb-5 mt-1 flex flex-col-reverse gap-3 border-t border-secondary bg-primary px-5 py-4 sm:-mx-6 sm:-mb-6 sm:flex-row sm:justify-end sm:px-6">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">
          Отмена
        </Button>
        <Button type="submit" size="md" color="primary" isDisabled={!canSave} isLoading={saving} className="w-full sm:w-auto">
          {edit ? "Сохранить пакет" : "Добавить партнёра"}
        </Button>
      </div>
    </form>
  );
}
