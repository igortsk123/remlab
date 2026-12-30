"use client";

// «Подписка» кабинета партнёра (Приложение № 2 к договору): ежемесячный счёт на Пакет постоянного объёма. Подписка — удобство, не обязательство:
// неоплаченный счёт ничего не меняет, планировки зачисляет только оплата. Форма — по п. 1 (объём, число 1–28, месяц первого счёта, почта для счетов, ЭДО);
// после заявки тут же уходит письмо-подтверждение (п. 2). Изменение — за 5 рабочих дней до счёта с него, позже — со следующего (п. 4); отмена — той же заявкой.
// Код партнёра для платёжки — всегда на экране (п. 5). Справочные уведомления об остатке — переключатель (п. 9).

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { Checkbox } from "@/components/base/checkbox/checkbox";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { num, parseSize } from "@/lib/admin/partners-view";
import { checkBuyer } from "@/lib/lk/buyer";
import { moscowToday, ruDate } from "@/lib/subscription/calendar";
import { SUB_ERRORS, chegoNeHvataet, firstMonthOptions, shiftNote, subQuote } from "@/lib/subscription/view";
import { SUB_TERMS } from "@/lib/subscription/terms";
import type { SubView } from "@/lib/subscription/repo";
import { DLG_ACTIONS } from "@/components/lk/dialog-actions";

const rub = (n: number): string => `${num(Math.round(n))}\u00a0₽`;
const kopToRub = (k: number): string => `${new Intl.NumberFormat("ru-RU", { minimumFractionDigits: k % 100 ? 2 : 0 }).format(k / 100)}\u00a0₽`;

type Fields = { qty: string; day: string; first: string; email: string; edoOperator: string; edoId: string; name: string; inn: string; kpp: string };

function Form({ d, mode, onDone, onCancel }: { d: SubView; mode: "new" | "edit"; onDone: (msg: string) => void; onCancel?: () => void }) {
  const s = d.subscription;
  const today = moscowToday();
  const [f, setF] = useState<Fields>({
    qty: s ? String(s.qty) : "", day: s ? String(s.day) : "15", first: "", email: s ? s.invoice_email : d.defaultEmail,
    edoOperator: s?.edo_operator ?? "", edoId: s?.edo_id ?? "", name: d.buyer.name, inn: d.buyer.inn, kpp: d.buyer.kpp,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof Fields) => (v: string) => { setF((x) => ({ ...x, [k]: v })); setError(null); };
  const qty = parseSize(f.qty);
  const dayN = /^\d{1,2}$/.test(f.day.trim()) ? Number(f.day) : NaN;
  const dayOk = dayN >= SUB_TERMS.dayMin && dayN <= SUB_TERMS.dayMax;
  const months = dayOk ? firstMonthOptions(today, dayN) : [];
  const q = qty ? subQuote(qty) : null;
  const needBuyer = mode === "new" && !(d.buyer.name && d.buyer.inn);
  const buyer = needBuyer ? checkBuyer({ name: f.name, inn: f.inn, kpp: f.kpp }) : null;
  const first = months.some((m) => m.value === f.first) ? f.first : months[0]?.value ?? "";
  const nehvataet = chegoNeHvataet({ qtyOk: qty !== null, dayOk, firstOk: !!first, mode });

  async function send() {
    if (qty === null) return setError(SUB_ERRORS.bad_qty!);
    if (!dayOk) return setError(SUB_ERRORS.bad_day!);
    if (buyer && !buyer.ok) return setError(SUB_ERRORS[buyer.error] ?? SUB_ERRORS.server!);
    setSaving(true);
    try {
      const body = mode === "new"
        ? { qty, day: dayN, firstMonth: first, invoiceEmail: f.email.trim(), edoOperator: f.edoOperator.trim(), edoId: f.edoId.trim(), ...(needBuyer && buyer?.ok ? { name: buyer.buyer.name, inn: buyer.buyer.inn, kpp: buyer.buyer.kpp } : {}) }
        : { qty, day: dayN, invoiceEmail: f.email.trim() };
      const r = await fetch("/api/lk/podpiska", { method: mode === "new" ? "POST" : "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json().catch(() => ({}))) as { error?: string; firstInvoice?: string; effectiveDate?: string };
      if (!r.ok) {
        setError(SUB_ERRORS[j.error ?? "server"] ?? SUB_ERRORS.server!);
        setSaving(false);
        return;
      }
      onDone(mode === "new"
        ? `Подписка оформлена. Первый счёт — ${ruDate(j.firstInvoice ?? "")}. Подтверждение отправили на ${f.email.trim()}.`
        : `Изменение принято: действует со счёта от ${ruDate(j.effectiveDate ?? "")}. Подтверждение отправили на ${f.email.trim()}.`);
    } catch {
      setError(SUB_ERRORS.server!);
      setSaving(false);
    }
  }

  return (
    <form noValidate className="flex flex-col gap-4 md:max-w-2xl" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <Input label="Сколько планировок в месяц" inputMode="numeric" value={f.qty} onChange={set("qty")} hint="Чем больше планировок в месяц, тем дешевле каждая" />
      {q && (
        <p className="rounded-lg bg-secondary px-4 py-3 text-md font-semibold text-primary" aria-live="polite">
          {num(qty!)} × {q.unit}&nbsp;₽ = {rub(q.sum)} в месяц
        </p>
      )}
      <Input label={`Число месяца для счёта (${SUB_TERMS.dayMin}–${SUB_TERMS.dayMax})`} inputMode="numeric" value={f.day} onChange={set("day")} isInvalid={f.day !== "" && !dayOk}
        hint={dayOk ? "Если число выпало на выходной — счёт в ближайший рабочий день" : SUB_ERRORS.bad_day} />
      {mode === "new" && (
        <NativeSelect label="Месяц первого счёта" value={first} onChange={(e) => set("first")(e.target.value)} options={months.map((m) => ({ label: m.label, value: m.value }))} />
      )}
      {dayOk && shiftNote(mode === "new" ? first : months[0]?.value ?? "", dayN) && <p className="-mt-1 text-sm text-tertiary" data-testid="perenos-scheta">{shiftNote(mode === "new" ? first : months[0]?.value ?? "", dayN)}</p>}
      <Input label="Почта для счетов" type="email" value={f.email} onChange={set("email")} hint="Сюда придут счёт и подтверждение" />
      {mode === "new" && (
        <div className="flex flex-col gap-3">
          <Input label="ЭДО: оператор" placeholder="Например, Диадок" value={f.edoOperator} onChange={set("edoOperator")} hint="Если согласован. Не обязательно" />
          <Input label="ЭДО: ваш номер у оператора (ID участника)" value={f.edoId} onChange={set("edoId")} hint="Если подписываете счета в ЭДО. Не обязательно" />
        </div>
      )}
      {needBuyer && (
        <div className="flex flex-col gap-3 border-t border-secondary pt-4">
          <div className="text-sm font-semibold text-primary">Данные для счёта</div>
          <Input label="Организация или ИП" value={f.name} onChange={set("name")} />
          <Input label="ИНН" inputMode="numeric" placeholder="10 или 12 цифр" value={f.inn} onChange={set("inn")} />
          {f.inn.replace(/\D/g, "").length === 10 && <Input label="КПП" inputMode="numeric" placeholder="9 цифр" value={f.kpp} onChange={set("kpp")} hint="Не обязательно" />}
        </div>
      )}
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      {nehvataet && !saving && <p className="text-sm text-tertiary" data-testid="chego-ne-hvataet">{nehvataet}</p>}
      <div className={DLG_ACTIONS}>
        {onCancel && <Button type="button" size="md" color="secondary" onPress={onCancel} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>}
        <Button type="submit" size="md" color="primary" isLoading={saving} isDisabled={nehvataet !== null} className="w-full sm:w-auto">
          {mode === "new" ? "Оформить подписку" : "Сохранить изменения"}
        </Button>
      </div>
    </form>
  );
}

/** `readOnly` — компания остановлена (Р2): подписка видна, оформить, изменить и отменить нельзя. */
export function PodpiskaView({ readOnly = false }: { readOnly?: boolean } = {}) {
  const [d, setD] = useState<SubView | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setFailed(false);
    try {
      const r = await fetch("/api/lk/podpiska", { cache: "no-store" });
      if (r.status === 401) { window.location.href = "/lk/vhod"; return; }
      if (!r.ok) throw new Error(String(r.status));
      setD((await r.json()) as SubView);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const patch = async (body: unknown, ok: (j: { effectiveDate?: string }) => string) => {
    setBusy(true);
    try {
      const r = await fetch("/api/lk/podpiska", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json().catch(() => ({}))) as { error?: string; effectiveDate?: string };
      setNote(r.ok ? ok(j) : SUB_ERRORS[j.error ?? "server"] ?? SUB_ERRORS.server!);
      await load();
    } finally {
      setBusy(false);
    }
  };

  const header = (
    <div className="border-b border-secondary pb-5">
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Подписка</div>
      <p className="mt-1 text-sm text-tertiary">Ежемесячный счёт на Пакет одного объёма — чтобы не оформлять каждый раз заново</p>
    </div>
  );
  if (failed && d === null) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить подписку</p>
          <Button size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (d === null) return <div className="flex flex-col gap-6">{header}<div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем подписку…" /></div></div>;

  const s = d.subscription;
  const live = s !== null && s.status === "active";

  return (
    <div className="flex flex-col gap-6">
      {header}
      {note && <p role="status" className="rounded-lg bg-secondary px-4 py-3 text-sm font-medium text-primary">{note}</p>}

      <section className="card flex flex-col gap-4" aria-label="Подписка">
        {!live && !editing && readOnly && <p className="note" role="status" data-testid="lk-readonly">Работа с вашей компанией остановлена: оформить подписку нельзя.</p>}
        {!live && !editing && !readOnly && (
          <>
            <p className="text-sm text-tertiary">
              Подписка не обязывает платить: неоплаченный счёт ничего не меняет, планировки зачисляются только после оплаты. Отменить можно в любой момент.
              {s && s.status === "cancelled" ? " Прежняя подписка отменена — можно оформить новую." : ""}
            </p>
            <Form d={d} mode="new" onDone={(m) => { setNote(m); void load(); }} />
          </>
        )}
        {live && s && !editing && (
          <>
            <div className="flex flex-col gap-1">
              <div className="text-md font-semibold text-primary">Подписка {s.number}{s.confirmed_at ? "" : " (ждёт подтверждения)"}</div>
              <p className="text-sm text-tertiary">{readOnly ? "Действует. Компания остановлена — менять нельзя." : "Действует. Отменить или изменить можно ниже."}</p>
            </div>
            <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
              <div><dt className="text-tertiary">Пакет в месяц</dt><dd className="font-semibold text-primary">{num(s.qty)} × {s.unit}&nbsp;₽ = {rub(s.sum)}</dd></div>
              <div><dt className="text-tertiary">Число выставления</dt><dd className="font-semibold text-primary">{s.day}-е (нерабочее — ближайший рабочий)</dd></div>
              <div><dt className="text-tertiary">Ближайший счёт</dt><dd className="font-semibold text-primary">{s.nextInvoice ? ruDate(s.nextInvoice) : "—"}</dd></div>
              <div><dt className="text-tertiary">Почта для счетов</dt><dd className="font-semibold text-primary">{s.invoice_email}</dd></div>
              {(s.edo_operator || s.edo_id) && <div><dt className="text-tertiary">ЭДО</dt><dd className="font-semibold text-primary">{[s.edo_operator, s.edo_id].filter(Boolean).join(", ")}</dd></div>}
            </dl>
            {s.scheduled.length > 0 && (
              <ul className="rounded-lg bg-secondary px-4 py-3 text-sm text-secondary">
                {s.scheduled.map((c) => (
                  <li key={c.fromMonth}>С {ruDate(c.fromMonth)}: {c.cancel ? "подписка будет отменена" : [c.qty ? `${num(c.qty)} в месяц` : null, c.day ? `число ${c.day}-е` : null].filter(Boolean).join(", ")}</li>
                ))}
              </ul>
            )}
            {!readOnly && <div className="flex flex-col gap-3 sm:flex-row">
              <Button size="md" color="secondary" onPress={() => { setNote(null); setEditing(true); }} isDisabled={busy}>Изменить</Button>
              <Button size="md" color="secondary-destructive" isLoading={busy} onPress={() => { if (window.confirm("Отменить подписку? Новые счета выставляться не будут, оплаченные пакеты сохранятся.")) void patch({ cancel: true }, (j) => `Заявка принята: счета перестанут выставляться с ${ruDate(j.effectiveDate ?? "")}.`); }}>
                Отменить подписку
              </Button>
            </div>}
          </>
        )}
        {live && editing && (
          <Form d={d} mode="edit" onCancel={() => setEditing(false)} onDone={(m) => { setEditing(false); setNote(m); void load(); }} />
        )}
      </section>

      <section className="card flex flex-col gap-2" aria-label="Оплата">
        <div className="text-md font-semibold text-primary">Как оплатить</div>
        <p className="text-sm text-tertiary">В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.</p>
        <p className="text-md font-semibold text-primary">Код партнёра: <span className="select-all font-mono">{d.code}</span></p>
        {d.advanceKop > 0 && <p className="text-sm text-secondary">Аванс на вашем счёте: {kopToRub(d.advanceKop)} — он уменьшит следующий счёт. Вернуть — письмом.</p>}
      </section>

      <section className="card flex flex-col gap-3" aria-label="Счета">
        <div className="text-md font-semibold text-primary">Счета подписки</div>
        {d.invoices.length === 0 ? <p className="text-sm text-tertiary">Счетов пока нет.</p> : (
          <ul className="flex flex-col divide-y divide-secondary">
            {d.invoices.map((i) => (
              <li key={i.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="text-sm">
                  <span className="font-semibold text-primary">№ {i.no} от {ruDate(i.date)}</span>
                  <span className="text-tertiary"> · {num(i.qty)} шт. · {kopToRub(i.sumKop)}{i.advanceKop > 0 ? ` (с авансом ${kopToRub(i.advanceKop)})` : ""}</span>
                </div>
                <div className="flex items-center gap-3 text-sm">
                  <span className={i.status === "paid" ? "font-medium text-success-primary" : "text-tertiary"}>{i.status === "paid" ? `Оплачен, зачислено ${num(i.creditedQty)}` : "Ждём оплату"}</span>
                  <a href={`/api/lk/podpiska/invoice/${i.id}`} download className="inline-flex min-h-11 items-center rounded-lg border border-primary bg-primary px-3 text-sm font-semibold text-secondary hover:bg-primary_hover md:min-h-9">Скачать PDF</a>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card flex flex-col gap-2" aria-label="Уведомления">
        <Checkbox
          size="md"
          isSelected={d.lowMail}
          isDisabled={busy}
          onChange={(on) => void patch({ lowMail: on }, () => (on ? "Уведомления об остатке включены." : "Уведомления об остатке выключены."))}
          label="Письма, когда пакет кончается"
          hint={<span className="text-sm">Письмо, когда при вашем среднем расходе за {SUB_TERMS.paceWindowDays} дней остатка хватит менее чем на {SUB_TERMS.lowDays} дней, потом — менее чем на {SUB_TERMS.criticalDays} дня, и когда остаток исчерпан. Не больше {SUB_TERMS.mailsPerMonth} в месяц.</span>}
        />
      </section>
    </div>
  );
}
