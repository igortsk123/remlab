"use client";

// «Админ → Подписки»: оформить подписку по письму клиента, изменить или отменить, загрузить выписку банка (1С), разобрать платежи, вернуть аванс.
// Все действия — одним запросом на /api/admin/podpiski; после каждого список перечитывается, сверху — строка о результате (что сделано и что дальше).

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { FileTrigger } from "react-aria-components";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { num, parseSize } from "@/lib/admin/partners-view";
import { chegoNeHvataetAdmin } from "@/lib/admin/podpiski-form";
import { moscowToday, ruDate } from "@/lib/subscription/calendar";
import { SUB_ERRORS, firstMonthOptions, shiftNote, subQuote } from "@/lib/subscription/view";
import type { AdminOverview, AdminSub } from "@/lib/subscription/admin";

const rub = (kop: number): string => `${new Intl.NumberFormat("ru-RU", { minimumFractionDigits: kop % 100 ? 2 : 0 }).format(kop / 100)}\u00a0₽`;
const ERR: Record<string, string> = { ...SUB_ERRORS, not_open: "Счёт не найден или уже оплачен.", not_1c: "Это не выписка 1С: первая строка должна быть «1CClientBankExchange».", too_big: "Файл больше 5 МБ.", empty: "Файл пустой.",
  nothing_paid: "По счёту ещё ничего не внесено.", too_little: "Внесённого не хватает даже на одну планировку.", no_advance: "Аванса нет.", bad_amount: "Сумма неверна.", no_partner: "Партнёр не найден.", bad_request: "Не хватает данных." };

async function post(body: unknown): Promise<{ ok: boolean; j: Record<string, unknown> }> {
  const r = await fetch("/api/admin/podpiski", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return { ok: r.ok, j: (await r.json().catch(() => ({}))) as Record<string, unknown> };
}

function CreateForm({ d, onDone }: { d: AdminOverview; onDone: (m: string) => void }) {
  const [f, setF] = useState({ partnerId: "", qty: "", day: "15", first: "", email: "", edoOperator: "", edoId: "", name: "", inn: "", kpp: "", contractNo: "", contractDate: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (v: string) => { setF((x) => ({ ...x, [k]: v })); setError(null); };
  const qty = parseSize(f.qty);
  const day = /^\d{1,2}$/.test(f.day.trim()) ? Number(f.day) : 0;
  const months = day ? firstMonthOptions(moscowToday(), day) : [];
  const first = months.some((m) => m.value === f.first) ? f.first : months[0]?.value ?? "";
  const nehvataet = chegoNeHvataetAdmin({ partner: !!f.partnerId, qtyOk: qty !== null, dayOk: !!day, firstOk: !!first });
  async function send() {
    setSaving(true);
    const r = await post({ action: "create", partnerId: f.partnerId, qty, day, firstMonth: first, invoiceEmail: f.email.trim(), edoOperator: f.edoOperator, edoId: f.edoId, name: f.name, inn: f.inn, kpp: f.kpp, contractNo: f.contractNo, contractDate: f.contractDate });
    setSaving(false);
    if (!r.ok) return setError(ERR[String(r.j.error)] ?? ERR.server!);
    onDone(`Подписка оформлена, первый счёт ${ruDate(String(r.j.firstInvoice))}. Подтверждение ${r.j.mailed ? "отправлено" : "НЕ отправилось — отправьте вручную"} на ${f.email.trim()}.`);
  }
  return (
    <form noValidate className="card flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <div className="text-md font-semibold text-primary">Оформить подписку по письму клиента</div>
      <NativeSelect label="Партнёр" selectClassName="w-full min-w-0 truncate pr-9" value={f.partnerId} onChange={(e) => set("partnerId")(e.target.value)} options={[{ label: "— выберите —", value: "" }, ...d.partners.map((p) => ({ label: p.name, value: p.id }))]} />
      <Input inputClassName="min-h-11 md:min-h-0" label="Планировок в месяц" inputMode="numeric" value={f.qty} onChange={set("qty")} hint={qty ? `${num(qty)} × ${subQuote(qty).unit} ₽ = ${num(subQuote(qty).sum)} ₽ в месяц` : undefined} />
      <Input inputClassName="min-h-11 md:min-h-0" label="Число месяца (1–28)" inputMode="numeric" value={f.day} onChange={set("day")} />
      <NativeSelect label="Месяц первого счёта" value={first} onChange={(e) => set("first")(e.target.value)} options={months.map((m) => ({ label: m.label, value: m.value }))} />
      {shiftNote(first, day) && <p className="-mt-1 text-sm text-tertiary" data-testid="perenos-scheta">{shiftNote(first, day)}</p>}
      <Input inputClassName="min-h-11 md:min-h-0" label="Почта для счетов" type="email" value={f.email} onChange={set("email")} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Input inputClassName="min-h-11 md:min-h-0" label="ЭДО: оператор" value={f.edoOperator} onChange={set("edoOperator")} hint="Не обязательно" />
        <Input inputClassName="min-h-11 md:min-h-0" label="ЭДО: номер участника у оператора" value={f.edoId} onChange={set("edoId")} hint="Не обязательно" />
        <Input inputClassName="min-h-11 md:min-h-0" label="Договор №" value={f.contractNo} onChange={set("contractNo")} hint="Идёт в счёт строкой «Основание»" />
        <Input inputClassName="min-h-11 md:min-h-0" label="Договор от" value={f.contractDate} onChange={set("contractDate")} hint="Год-месяц-день, например 2026-12-30" />
      </div>
      <div className="text-sm text-tertiary">Данные покупателя — только если у партнёра их ещё нет:</div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Input inputClassName="min-h-11 md:min-h-0" label="Организация" value={f.name} onChange={set("name")} />
        <Input inputClassName="min-h-11 md:min-h-0" label="ИНН" inputMode="numeric" value={f.inn} onChange={set("inn")} />
        <Input inputClassName="min-h-11 md:min-h-0" label="КПП" inputMode="numeric" value={f.kpp} onChange={set("kpp")} />
      </div>
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div><Button type="submit" size="md" color="primary" className="min-h-11 md:min-h-0" isLoading={saving} isDisabled={nehvataet !== null}>Оформить и отправить подтверждение</Button></div>
      {nehvataet && !saving && <p className="text-sm text-tertiary" data-testid="chego-ne-hvataet-admin">{nehvataet}</p>}
    </form>
  );
}

function SubCard({ s, onDone }: { s: AdminSub; onDone: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [qty, setQty] = useState("");
  const [day, setDay] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (body: Record<string, unknown>, ok: (j: Record<string, unknown>) => string) => {
    setBusy(true);
    const r = await post({ partnerId: s.partnerId, ...body });
    setBusy(false);
    onDone(r.ok ? ok(r.j) : ERR[String(r.j.error)] ?? ERR.server!);
  };
  const live = s.status === "active";
  return (
    <li className="card flex flex-col gap-2">
      <div className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between">
        <div className="text-md font-semibold text-primary">{s.partnerName}</div>
        <div className="font-mono text-sm text-tertiary">{s.code}</div>
      </div>
      {s.number ? (
        <p className="text-sm text-secondary">
          {s.number} · {live ? "действует" : "отменена"}{s.confirmed ? "" : " (не подтверждена)"} · {s.qty ? `${num(s.qty)} в месяц, число ${s.day}-е` : ""} · {s.email}{s.edo ? ` · ЭДО ${s.edo}` : ""}{s.contract ? ` · договор ${s.contract}` : ""}
        </p>
      ) : <p className="text-sm text-tertiary">Подписки нет{s.contract ? `, договор ${s.contract}` : ""}.</p>}
      {live && s.nextInvoice && (
        <p className="text-sm text-secondary" data-testid="blizhajshij-schet">Ближайший счёт {ruDate(s.nextInvoice)}{s.nextNote && <span className="text-tertiary"> · {s.nextNote}</span>}</p>
      )}
      {s.noContract && live && <p className="text-sm text-error-primary">❗ Договора нет — месячный счёт не выпишется. Внесите номер: «Партнёры → Пакет» или «Договор…» в карточке партнёра.</p>}
      {s.openInvoices.length > 0 && (
        <p className="text-sm text-secondary">Ждут оплату: {s.openInvoices.map((i, k) => (
          <span key={i.no}>{k ? "; " : ""}{`№ ${i.no} от ${ruDate(i.date)} — ${rub(i.sumKop)}${i.paidKop ? ` (внесено ${rub(i.paidKop)})` : ""}`}{!i.mailed && <span className="font-medium text-warning-primary" data-testid="pismo-ne-otpravleno"> · Письмо не отправлено</span>}</span>
        ))}</p>
      )}
      {s.advanceKop > 0 && <p className="text-sm text-secondary">Аванс: {rub(s.advanceKop)}</p>}
      <div className="flex flex-wrap gap-2">
        {live && <Button className="min-h-11 md:min-h-0" size="sm" color="secondary" onPress={() => setOpen(!open)} isDisabled={busy}>Изменить по письму</Button>}
        {live && <Button className="min-h-11 md:min-h-0" size="sm" color="secondary-destructive" isDisabled={busy} onPress={() => { if (window.confirm(`Отменить подписку ${s.partnerName}?`)) void act({ action: "change", cancel: true }, (j) => `Отменена: счета перестанут выставляться с ${ruDate(String(j.effectiveDate))}.`); }}>Отменить</Button>}
        {s.advanceKop > 0 && <Button className="min-h-11 md:min-h-0" size="sm" color="secondary" isDisabled={busy} onPress={() => { if (window.confirm(`Вернуть аванс ${rub(s.advanceKop)}? Деньги отправляет бухгалтер — здесь снимается строка аванса.`)) void act({ action: "refund" }, (j) => `Аванс ${rub(Number(j.refundedKop))} снят — переведите деньги клиенту.`); }}>Вернуть аванс</Button>}
      </div>
      {open && (
        <form noValidate className="flex flex-col gap-3 border-t border-secondary pt-3" onSubmit={(e) => { e.preventDefault(); const q = parseSize(qty); void act({ action: "change", ...(qty ? { qty: q } : {}), ...(day ? { day: Number(day) } : {}), ...(email ? { invoiceEmail: email } : {}) }, (j) => `Принято: действует со счёта от ${ruDate(String(j.effectiveDate))}.`); }}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Input inputClassName="min-h-11 md:min-h-0" label="Планировок в месяц" inputMode="numeric" value={qty} onChange={setQty} hint="Пусто — не менять" />
            <Input inputClassName="min-h-11 md:min-h-0" label="Число месяца" inputMode="numeric" value={day} onChange={setDay} hint="Пусто — не менять" />
            <Input inputClassName="min-h-11 md:min-h-0" label="Почта для счетов" type="email" value={email} onChange={setEmail} hint="Пусто — не менять" />
          </div>
          {/^\d{1,2}$/.test(day.trim()) && shiftNote(firstMonthOptions(moscowToday(), Number(day))[0]?.value ?? "", Number(day)) && <p className="-mt-1 text-sm text-tertiary" data-testid="perenos-scheta">{shiftNote(firstMonthOptions(moscowToday(), Number(day))[0]?.value ?? "", Number(day))}</p>}
          <div><Button type="submit" size="md" color="primary" className="min-h-11 md:min-h-0" isLoading={busy} isDisabled={!qty && !day && !email}>Сохранить</Button></div>
        </form>
      )}
    </li>
  );
}

export function PodpiskiAdmin() {
  const [d, setD] = useState<AdminOverview | null>(null);
  const [failed, setFailed] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [pick, setPick] = useState<Record<number, string>>({});
  const load = useCallback(async () => {
    setFailed(false);
    try {
      const r = await fetch("/api/admin/podpiski", { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      setD((await r.json()) as AdminOverview);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const done = (m: string) => { setNote(m); void load(); };

  async function upload(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    try {
      const r = await fetch("/api/admin/podpiski/vypiska", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
      const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
      done(r.ok ? `Выписка принята: платежей ${j.total}, повторов ${j.duplicates}, зачислено ${j.matched}, ждём доплату ${j.waiting}, без пары — ${j.unmatched} (найдите счёт вручную ниже), платежей другому получателю ${j.skipped}, писем клиентам ${j.mailed}.` : ERR[String(j.error)] ?? ERR.server!);
    } finally {
      setUploading(false);
    }
  }

  const header = <div className="border-b border-secondary pb-5"><div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Подписки</div><p className="mt-1 text-sm text-tertiary">Подписки партнёров, счета, выписка банка и платежи, которые не нашли счёт</p></div>;
  if (failed && !d) return <div className="flex flex-col gap-6">{header}<div role="alert" className="card flex flex-col items-start gap-3"><p className="text-md font-semibold text-primary">Не получилось загрузить</p><Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={() => void load()}>Повторить</Button></div></div>;
  if (!d) return <div className="flex flex-col gap-6">{header}<div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем…" /></div></div>;
  const openInvoices = d.subs.flatMap((s) => s.openInvoices.map((i) => ({ ...i, partner: s.partnerName })));

  return (
    <div className="flex flex-col gap-6">
      {header}
      {note && <p role="status" className="rounded-lg bg-secondary px-4 py-3 text-sm font-medium text-primary">{note}</p>}
      <CreateForm d={d} onDone={done} />

      <section className="card flex flex-col gap-3" aria-label="Выписка банка">
        <div className="text-md font-semibold text-primary">Выписка банка</div>
        <p className="text-sm text-tertiary">Загрузите файл выписки для 1С (kl_to_1c.txt). Его выгружает банк: «Выписка → для 1С». Оплаты найдут свои счета по номеру, коду партнёра или ИНН; повторная загрузка того же файла ничего не зачислит второй раз.</p>
        <FileTrigger acceptedFileTypes={[".txt", "text/plain"]} onSelect={(list) => { void upload(list?.[0]); }}>
          <Button size="md" color="secondary" isDisabled={uploading} aria-label="Файл выписки" className="self-start min-h-11 md:min-h-0">Выбрать файл выписки</Button>
        </FileTrigger>
      </section>

      <section className="card flex flex-col gap-3" aria-label="Платежи">
        <div className="text-md font-semibold text-primary">Разобрать платежи ({d.payments.length})</div>
        {d.payments.length === 0 ? <p className="text-sm text-tertiary">Всё разобрано.</p> : (
          <ul className="flex flex-col divide-y divide-secondary">
            {d.payments.map((p) => (
              <li key={p.id} className="flex flex-col gap-2 py-3">
                <div className="text-sm"><span className="font-semibold text-primary">{rub(p.amountKop)}</span> · {ruDate(p.docDate)} · № {p.docNo} · {p.payerName ?? "—"} (ИНН {p.payerInn})</div>
                <div className="text-sm text-tertiary">{p.purpose}</div>
                {p.status === "waiting" ? (
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-secondary">Ждём доплату по счёту № {p.invoiceNo}.</span>
                    <Button className="min-h-11 md:min-h-0" size="sm" color="secondary" onPress={async () => { const r = await post({ action: "largest", invoiceNo: p.invoiceNo }); done(r.ok ? `Зачтено ${r.j.qty} шт. по ${r.j.unit} ₽, остаток ${rub(Number(r.j.restKop))} — в аванс.` : ERR[String(r.j.error)] ?? ERR.server!); }}>Зачесть наибольшим целым</Button>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                    <NativeSelect aria-label="Счёт или аванс партнёру" size="sm" className="sm:w-auto" value={pick[p.id] ?? ""} onChange={(e) => setPick({ ...pick, [p.id]: e.target.value })}
                      options={[{ label: "— счёт или партнёр —", value: "" },
                        ...openInvoices.map((i) => ({ label: `Счёт № ${i.no} · ${i.partner} · ${rub(i.sumKop)}`, value: `i:${i.no}` })),
                        ...d.partners.map((x) => ({ label: `В аванс партнёру: ${x.name}`, value: `p:${x.id}` }))]} />
                    <Button className="min-h-11 md:min-h-0" size="sm" color="primary" isDisabled={!pick[p.id]} onPress={async () => {
                      const v = pick[p.id] ?? "";
                      const r = v.startsWith("i:") ? await post({ action: "assign", paymentId: p.id, invoiceNo: v.slice(2) }) : await post({ action: "to-advance", paymentId: p.id, partnerId: v.slice(2) });
                      done(r.ok ? (v.startsWith("i:") ? (r.j.outcome === "matched" ? "Платёж зачтён к счёту." : "Внесено не всё — ждём доплату.") : "Платёж ушёл в аванс.") : ERR[String(r.j.error)] ?? ERR.server!);
                    }}>Применить</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <ul className="flex flex-col gap-4" aria-label="Подписки">
        {d.subs.map((s) => <SubCard key={s.partnerId} s={s} onDone={done} />)}
      </ul>
    </div>
  );
}
