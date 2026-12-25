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
import { defaultDailyCap } from "@/lib/partner-api/daily-cap";
import { QUICK_SIZES, MAX_SIZE, VIDY, VID_LABEL, chargeOf, num, parseSize, remainingAfter, type Vid } from "@/lib/admin/partners-view";

export type PackageTarget = { kind: "add" } | { kind: "edit"; partner: PartnerItem };
export type Saved = { id: string; name: string; remaining: number; size: number; added: boolean };

const ERRORS: Record<string, string> = {
  bad_name: "Введите название: от 2 до 80 знаков.",
  bad_email: "Проверьте почту: не похоже на адрес.",
  bad_phone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  phone_taken: "Этот номер уже подключён к другому партнёру.",
  bad_size: `Введите размер пакета: целое число от 1 до ${num(MAX_SIZE)}.`,
  bad_cap: `Потолок в сутки: целое число от 1 до ${num(MAX_SIZE)} или пусто.`,
  name_taken: "Партнёр с таким названием уже есть.",
  bad_vid: "Выберите, что это за пополнение: оплачено, тест или компенсация.",
  bad_contract: "Проверьте договор: номер до 40 знаков, дата — настоящий день.",
  invoice_not_found: "Такого счёта у партнёра нет — обновите список.",
  invoice_used: "Этот счёт уже зачтён в пакет.",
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

/** Строка про деньги: ровно то, что запишет журнал — добавка (новый размер − выдано) по цене ступени для ЭТОЙ добавки (`chargeOf`), или цена из выбранного счёта. */
function chargeLine(size: number, issued: number, vid: Vid, invoice?: { qty: number; unit: number }): string {
  const c = chargeOf(size, issued, vid, invoice);
  if (c.delta === 0) return "Размер не меняется: ничего не добавится и не будет к оплате";
  if (vid === "test") return `Добавится ${num(c.delta)} планировок, тест бесплатный и в объём пакета для цены не входит`;
  if (vid === "comp") return `Добавится ${num(c.delta)} планировок бесплатно — компенсация по претензии, цены нет`;
  return `Добавится ${num(c.delta)} планировок × ${c.unit} ₽ = ${num(c.sum)} ₽ (${invoice ? "цена из выбранного счёта" : `цена по сетке для пакета в ${num(c.delta)}`})`;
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
  const [capText, setCapText] = useState(edit?.dailyCap != null ? String(edit.dailyCap) : "");   // пусто — по умолчанию
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameProblem, setNameProblem] = useState<string | null>(null);
  // Вид пополнения — только выбор админа. Новый партнёр — «Тест» по умолчанию (на экране виден и меняется); существующий — открытый счёт партнёра
  // сразу даёт «Оплачено», иначе пусто, пока размер не вырос (тогда без выбора не сохранить).
  const openInvoice = edit?.invoices.find((i) => i.status === "open") ?? null;
  const [vid, setVid] = useState<Vid | null>(edit ? (openInvoice ? "paid" : null) : "test");
  const [invoiceId, setInvoiceId] = useState<number | null>(openInvoice ? openInvoice.id : null);
  const [contractNo, setContractNo] = useState(edit ? edit.contractNo : "");
  const [contractDate, setContractDate] = useState(edit ? edit.contractDate : "");
  useEffect(() => {
    setError(null);
    setNameProblem(null);
  }, [name, email, phone, sizeText, capText, vid, invoiceId, contractNo, contractDate]);

  const size = parseSize(sizeText);
  const capClean = capText.trim();
  const cap = capClean === "" ? null : parseSize(capClean);
  const capProblem = capClean !== "" && cap === null ? ERRORS.bad_cap! : null;
  // По умолчанию — десятая часть пакета, не меньше 20: с новым размером пересчитывается тут же
  const capDefault = defaultDailyCap(size ?? edit?.size ?? 0);
  const tooSmall = edit !== null && size !== null && size < issued;
  const sizeProblem = sizeText.trim() === "" ? null : size === null ? ERRORS.bad_size : tooSmall ? `Нельзя поставить меньше уже выданного: сейчас ${num(issued)}.` : null;
  const delta = size === null ? 0 : Math.max(0, size - issued);
  const invoice = vid === "paid" && invoiceId !== null ? (edit?.invoices.find((i) => i.id === invoiceId) ?? null) : null;
  const invoiceMismatch = invoice !== null && delta > 0 && invoice.qty !== delta;
  const vidNeeded = delta > 0 && vid === null;
  // Кнопка «Добавить партнёра» всегда активна: без названия она не молчит, а говорит, чего не хватает (правка дизайнера C6).
  const canSave = size !== null && !tooSmall && capProblem === null && !vidNeeded && !invoiceMismatch && !saving;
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
        body: JSON.stringify(
          edit
            ? { size, lowMail, ...(delta > 0 ? { vid, invoiceId: vid === "paid" ? invoiceId : null } : {}), contractNo, contractDate, dailyCap: cap }
            : { name, email, phone, size, lowMail: mailOn, vid },
        ),
      });
      const j = (await r.json().catch(() => ({}))) as { error?: string; issued?: number; expected?: number; id?: string; remaining?: number };
      if (!r.ok) {
        if (j.error === "bad_name") setNameProblem(ERRORS.bad_name!);
        setError(
          j.error === "below_issued"
            ? `Нельзя поставить меньше уже выданного: сейчас ${num(j.issued ?? issued)}.`
            : j.error === "invoice_qty"
              ? `В выбранном счёте ${num(j.expected ?? 0)} планировок — добавка должна быть такой же.`
              : (ERRORS[j.error ?? "server"] ?? ERRORS.server!),
        );
        setSaving(false);
        return;
      }
      onSaved({ id: edit ? edit.id : (j.id ?? ""), name: edit ? edit.name : name.trim(), remaining: j.remaining ?? size, size, added: !edit });
    } catch {
      setError(ERRORS.server!);
      setSaving(false);
    }
  }

  const sizeHint = edit ? "Новый итог: разница с выданным добавится одной строкой. Вид пополнения выберите ниже." : "Сколько планировок выдать первым пакетом. Вид пополнения выберите ниже.";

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

      {edit && edit.invoices.length > 0 && (
        <fieldset className="flex flex-col gap-2 rounded-lg border border-brand bg-brand-primary px-4 py-3 text-sm">
          <legend className="px-1 font-semibold text-primary">Счета партнёра, ещё не зачтённые</legend>
          <p className="text-tertiary">Зачесть можно любой, в том числе отменённый: партнёр мог оплатить счёт, который потом заменили новым.</p>
          {edit.invoices.map((i) => (
            <label key={i.id} className="flex min-h-11 cursor-pointer items-center gap-3 md:min-h-8">
              <input
                type="radio"
                name="invoice"
                checked={vid === "paid" && invoiceId === i.id}
                onChange={() => {
                  setVid("paid");
                  setInvoiceId(i.id);
                  setSizeText(String(issued + i.qty));
                }}
              />
              <span className="text-primary">
                Счёт № {i.nomer}: {num(i.qty)} × {i.unit}&nbsp;₽ = {num(i.sum)}&nbsp;₽ · {i.status === "open" ? "открыт" : "отменён"}
              </span>
            </label>
          ))}
        </fieldset>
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

      <fieldset className="flex flex-col gap-2 text-sm" disabled={saving}>
        <legend className="mb-1 font-semibold text-primary">Что это за пополнение</legend>
        <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Вид пополнения">
          {VIDY.map((v) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={vid === v}
              onClick={() => {
                setVid(v);
                if (v !== "paid") setInvoiceId(null);
              }}
              className={`min-h-11 cursor-pointer rounded-full border px-3.5 text-sm font-medium outline-focus-ring focus-visible:outline-2 md:min-h-8 ${
                vid === v ? "border-transparent bg-brand-solid text-white" : "border-primary bg-primary text-secondary hover:bg-primary_hover"
              }`}
            >
              {VID_LABEL[v]}
            </button>
          ))}
        </div>
        {vid === "paid" && edit && edit.invoices.length > 0 && (
          <button type="button" className="self-start text-left text-sm text-tertiary underline outline-focus-ring focus-visible:outline-2" onClick={() => setInvoiceId(null)}>
            {invoiceId === null ? "Оплата вне счетов кабинета — цена по сетке" : "Снять выбор счёта: оплата вне кабинета"}
          </button>
        )}
        {vidNeeded && <p className="text-tertiary">Размер вырос — выберите вид пополнения, без него не сохранится.</p>}
        {invoiceMismatch && invoice && <p className="font-medium text-error-primary">В счёте № {invoice.nomer} {num(invoice.qty)} планировок, а добавка — {num(delta)}. Поставьте {num(issued + invoice.qty)}.</p>}
      </fieldset>

      {size !== null && !tooSmall && (
        <div className="rounded-lg bg-secondary px-4 py-3 text-sm" aria-live="polite">
          <p className="font-semibold text-primary">Вид: {vid ? VID_LABEL[vid] : delta === 0 ? "размер не меняется" : "не выбран"}</p>
          <p className="mt-0.5 text-primary">
            {edit ? "Станет" : "Будет"}: осталось {num(remainingAfter(size, used))} из {num(size)}
            {edit ? ` (${num(used)} уже использовано)` : ""}
          </p>
          {vid && <p className="mt-0.5 text-tertiary">{chargeLine(size, issued, vid, invoice ?? undefined)}</p>}
        </div>
      )}

      {edit && (
        <div className="flex flex-col gap-3 border-t border-secondary pt-4">
          <div className="text-sm font-semibold text-primary">Договор партнёра</div>
          <p className="text-sm text-tertiary">Попадёт в счёт строкой «Основание: Договор № … от …». Не заполнено — строки в счёте не будет.</p>
          <Input label="Номер договора" placeholder="Например, 12/2026" value={contractNo} onChange={setContractNo} />
          <Input label="Дата договора" type="date" value={contractDate} onChange={setContractDate} isDisabled={contractNo.trim() === ""} />
        </div>
      )}

      {edit && (
        <Input
          label="Потолок в сутки, планировок"
          inputMode="numeric"
          placeholder={String(capDefault)}
          value={capText}
          onChange={setCapText}
          isInvalid={capProblem !== null}
          hint={capProblem ?? `Пусто — ${num(capDefault)} (десятая часть пакета, не меньше 20). Больше за сутки по Москве не примем; на 80 % партнёру уйдёт письмо.`}
        />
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
