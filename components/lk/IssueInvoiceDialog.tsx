"use client";

// «Админ → Счета → Выставить счёт» (Z177-n49, ❓1 владельца «да»): выбрать партнёра (поиск по названию, «Договор № … от …» или «договор не внесён»), число планировок,
// данные покупателя (из карточки партнёра) → «Выставить» → «Счёт № … выставлен» + «Скачать счёт (PDF)». Тот же счёт, что «Пополнить» у партнёра:
// расчёт на экране — та же `quote`, проверка — те же `isQty`/`checkBuyer`, условие договора — сервер (`dogovorOf`), прежний открытый счёт сервер закрывает сам.

import { useEffect, useMemo, useState } from "react";
import { CloseButton } from "@/components/base/buttons/close-button";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { InvoiceLink, TOPUP_ERRORS, type SentRequest } from "@/components/lk/TopupDialog";
import { num, parseSize } from "@/lib/admin/partners-view";
import { MAX_SIZE, plan, quote } from "@/lib/lk/limit-view";
import { checkBuyer, digits } from "@/lib/lk/buyer";
import type { IssueOption } from "@/lib/lk/limit";

/** Подпись под неактивной «Выставить»: договора нет — счёт не выставляется (то же правило, что «Пополнить» у партнёра). */
export const NO_CONTRACT_ADMIN = "Сначала внесите договор: Партнёры → карточка → Пакет";
export const adminInvoiceUrl = (id: number): string => `/api/admin/scheta/${id}/pdf`;

const ERRORS: Record<string, string> = {
  ...TOPUP_ERRORS,
  bad_qty: `Введите число планировок: целое от 1 до ${num(MAX_SIZE)}.`,
  bad_partner: "Выберите партнёра.",
  not_found: "Такого партнёра нет — обновите страницу.",
  no_contract: `У партнёра нет договора. ${NO_CONTRACT_ADMIN}.`,
  rate: "Слишком много счетов этому партнёру подряд. Подождите несколько минут.",
  forbidden: "Вход в «Админ» закончился — войдите снова.",
};

type Props = { open: boolean; onClose: () => void; onDone: (r: SentRequest) => void };

export function IssueInvoiceDialog({ open, ...rest }: Props) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && rest.onClose()}>
      <Modal className="max-w-[560px]">
        <Dialog aria-label="Выставить счёт">{open && <Form {...rest} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ onClose, onDone }: Omit<Props, "open">) {
  const [partners, setPartners] = useState<IssueOption[] | null>(null);
  const [loadFail, setLoadFail] = useState(false);
  const [search, setSearch] = useState("");
  const [pid, setPid] = useState("");
  const [text, setText] = useState("100");
  const [name, setName] = useState("");
  const [inn, setInn] = useState("");
  const [kpp, setKpp] = useState("");
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<SentRequest | null>(null);

  async function loadPartners() {
    setLoadFail(false);
    try {
      const r = await fetch("/api/admin/scheta/issue", { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      setPartners(((await r.json()) as { partners: IssueOption[] }).partners);
    } catch {
      setLoadFail(true);
    }
  }
  useEffect(() => {
    void loadPartners();
  }, []);
  useEffect(() => setError(null), [pid, text, name, inn, kpp]);

  const p = partners?.find((x) => x.id === pid) ?? null;
  // Выбрали партнёра — данные покупателя из его карточки (что уже есть); дальше их можно поправить
  useEffect(() => {
    if (!p) return;
    setName(p.buyer.name);
    setInn(p.buyer.inn);
    setKpp(p.buyer.kpp);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const shown = useMemo(() => {
    const s = search.trim().toLowerCase();
    const list = partners ?? [];
    const hit = s ? list.filter((x) => x.name.toLowerCase().includes(s) || x.id.toLowerCase().includes(s)) : list;
    return p && !hit.includes(p) ? [p, ...hit] : hit;   // выбранный не пропадает из списка, пока человек меняет поиск
  }, [partners, search, p]);

  const qty = parseSize(text);
  const q = qty ? quote(qty) : null;
  const qtyProblem = text.trim() === "" ? null : qty === null ? ERRORS.bad_qty! : null;
  const b = checkBuyer({ name, inn, kpp });
  const innDigits = digits(inn);
  const innProblem = !b.ok && b.error === "bad_inn" && innDigits !== "" && (touched || innDigits.length === 10 || innDigits.length === 12) ? ERRORS.bad_inn! : null;
  const nameProblem = touched && !b.ok && b.error === "bad_name" ? ERRORS.bad_name! : null;
  const kppProblem = !b.ok && b.error === "bad_kpp" ? ERRORS.bad_kpp! : null;
  useEffect(() => {
    if (innDigits.length === 12) setKpp("");
  }, [innDigits.length]);
  const showKpp = innDigits.length === 10 || (innDigits.length !== 12 && digits(kpp) !== "");
  const noContract = p !== null && p.dogovor === null;

  async function send() {
    setTouched(true);
    if (!p) return setError(ERRORS.bad_partner!);
    if (noContract) return;
    if (qty === null) return setError(ERRORS.bad_qty!);
    if (!b.ok) return;   // причина уже под своим полем
    setSaving(true);
    setError(null);
    try {
      const r = await fetch("/api/admin/scheta/issue", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ partnerId: p.id, qty, name: b.buyer.name, inn: b.buyer.inn, kpp: b.buyer.kpp }),
      });
      const j = (await r.json().catch(() => ({}))) as { error?: string } & Partial<SentRequest>;
      if (!r.ok || j.id === undefined || j.nomer === undefined) {
        setError(ERRORS[j.error ?? (r.status === 404 ? "forbidden" : "server")] ?? ERRORS.server!);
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

  const close = <CloseButton size="md" label="Закрыть" slot={null} onPress={() => (sent ? onDone(sent) : onClose())} className="-mr-2 -mt-2 shrink-0" />;

  if (sent) {
    return (
      <div className="flex flex-col gap-4 p-5 sm:p-6" data-testid="schet-vystavlen">
        <div className="flex items-start justify-between gap-4">
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Счёт № {sent.nomer} выставлен</div>
          {close}
        </div>
        <p className="text-md font-semibold text-primary">{p?.name}: {plan(sent.qty)} × {sent.unit}&nbsp;₽ = {num(sent.sum)}&nbsp;₽</p>
        <p className="text-sm text-tertiary">Счёт — в «Ждут оплаты». Когда оплата придёт, нажмите «Оплачен»: планировки уйдут в пакет партнёра.</p>
        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <Button size="md" color="secondary" onPress={() => onDone(sent)} className="w-full sm:w-auto">Закрыть</Button>
          <InvoiceLink id={sent.id} href={adminInvoiceUrl(sent.id)} primary />
        </div>
      </div>
    );
  }

  return (
    <form noValidate className="flex flex-col gap-4 p-5 sm:p-6" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Выставить счёт</div>
        {close}
      </div>
      <p className="text-sm text-tertiary">Счёт на оплату от имени партнёра — такой же, как по кнопке «Пополнить» в его кабинете.</p>

      {!partners ? (
        loadFail ? (
          <div role="alert" className="flex flex-col items-start gap-2">
            <p className="text-sm font-medium text-error-primary">Не получилось загрузить партнёров.</p>
            <Button size="sm" color="secondary" onPress={() => void loadPartners()}>Повторить</Button>
          </div>
        ) : (
          <div className="flex justify-center py-6"><LoadingIndicator type="line-spinner" size="md" label="Загружаем партнёров…" /></div>
        )
      ) : (
        <div className="flex flex-col gap-3">
          <Input label="Найти партнёра" placeholder="Название" value={search} onChange={setSearch} data-testid="vystavit-poisk" />
          <NativeSelect label="Партнёр" size="md" data-testid="vystavit-partner" value={pid} selectClassName="w-full min-w-0 truncate pr-9"
            onChange={(e) => setPid(e.target.value)}
            options={[{ label: shown.length ? "— выберите —" : "— никого не нашли —", value: "" }, ...shown.map((x) => ({ label: x.name, value: x.id }))]} />
          {p && (
            <div className="flex flex-col gap-1 text-sm" data-testid="vystavit-dogovor">
              <p className={p.dogovor ? "break-words text-secondary" : "font-medium text-warning-primary"}>{p.dogovor ?? "Договор не внесён"}</p>
              {p.openNo && <p role="status" className="note" data-testid="vystavit-prezhnij">У партнёра уже есть неоплаченный счёт № {p.openNo} — новый заменит его.</p>}
            </div>
          )}
        </div>
      )}

      <Input label="Сколько планировок" inputMode="numeric" value={text} onChange={setText} isInvalid={!!qtyProblem} hint={qtyProblem ?? `Целое число от 1 до ${num(MAX_SIZE)}.`} />
      {q && (
        <p className="rounded-lg bg-secondary px-4 py-3 text-sm text-secondary" aria-live="polite" data-testid="vystavit-cena">
          Цена: <b className="text-primary">{q.unit}&nbsp;₽/шт.</b>, итого <b className="text-primary">{num(q.sum)}&nbsp;₽</b> — считает сервер по ступени объёма.
        </p>
      )}

      <div className="flex flex-col gap-3 border-t border-secondary pt-4">
        <div className="text-sm font-semibold text-primary">Данные покупателя</div>
        <Input label="Организация или ИП" value={name} onChange={setName} isInvalid={!!nameProblem} hint={nameProblem ?? "Как в договоре и банке"} />
        <Input label="ИНН" inputMode="numeric" placeholder="10 или 12 цифр" value={inn} onChange={setInn} isInvalid={!!innProblem} hint={innProblem ?? "10 цифр у организации, 12 у ИП"} />
        {showKpp && <Input label="КПП" inputMode="numeric" placeholder="9 цифр" value={kpp} onChange={setKpp} isInvalid={!!kppProblem} hint={kppProblem ?? "Если организация. Не обязательно"} />}
      </div>

      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}

      <div className="flex flex-col gap-2">
        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
          <Button type="submit" size="md" color="primary" isDisabled={!p || noContract || qty === null} isLoading={saving} className="w-full sm:w-auto" data-testid="vystavit-knopka">Выставить</Button>
        </div>
        {noContract && <p className="text-sm text-tertiary sm:text-right" data-testid="vystavit-net-dogovora">{NO_CONTRACT_ADMIN}</p>}
      </div>
    </form>
  );
}
