"use client";

// «Админ → Счета» (макет r7 № 2, вариант Б): кто что заказал и что оплачено. кнопка «Оплата пришла» открывает одноимённое окно (дата и № платёжки);
// планировки уходят в пакет партнёра сразу, строка — в его «Историю» и «Начисления». Счёт, заменённый новым, — серой меткой «заменён № N».

import { FilterGroup } from "@/components/lk/FilterGroup";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { ACT_BTN, ACT_CELL, ACT_ROW } from "@/components/lk/table-actions";
import { Badge } from "@/components/base/badges/badges";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { PayDialog } from "@/components/lk/NachisleniyaDialogs";
import { UpdDialog } from "@/components/lk/UpdDialog";
import { IssueInvoiceDialog, adminInvoiceUrl } from "@/components/lk/IssueInvoiceDialog";
import { InvoiceLink } from "@/components/lk/TopupDialog";
import { num } from "@/lib/admin/partners-view";
import type { InvoiceFilter, InvoiceRow, InvoicesResult } from "@/lib/admin/nachisleniya";
import { rubles, ruDay } from "@/lib/lk/ledger-view";

const TABS: { id: InvoiceFilter; label: string }[] = [{ id: "open", label: "Ждут оплаты" }, { id: "paid", label: "Оплачены" }, { id: "all", label: "Все" }];

const day = (iso: string): string => new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short" }).format(new Date(iso)).replace(/\./g, "");

/** Метка выгрузки УПД: «не выгружен» или «выгружен 21 дек» (последняя выгрузка; в ЭДО мы ничего не отправляем — «скачан»). */
function UpdState({ i }: { i: InvoiceRow }) {
  return i.updAt
    ? <Badge type="pill-color" size="sm" color="success">УПД выгружен {day(i.updAt)}</Badge>
    : <Badge type="pill-color" size="sm" color="warning">УПД не выгружен</Badge>;
}

function State({ i }: { i: InvoiceRow }) {
  if (i.state === "paid") return <Badge type="pill-color" size="sm" color="success">оплачен{i.paidOn ? ` ${ruDay(i.paidOn).slice(0, 5)}` : ""}</Badge>;
  if (i.state === "replaced") return <Badge type="pill-color" size="sm" color="gray">{i.replacedBy ? `заменён № ${i.replacedBy}` : "заменён"}</Badge>;
  return <Badge type="pill-color" size="sm" color="warning">ждёт оплаты</Badge>;
}

/** Строка счёта открывает страницу партнёра (Z177-n54 п.6: «как их ссылка сейчас» — имя партнёра вело туда же). */
const partnerHref = (i: InvoiceRow) => `/admin/partners/${encodeURIComponent(i.partnerId)}`;

export function SchetaView() {
  const [filter, setFilter] = useState<InvoiceFilter>("open");
  const [data, setData] = useState<InvoicesResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pay, setPay] = useState<InvoiceRow | null>(null);
  const [upd, setUpd] = useState<InvoiceRow | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [issue, setIssue] = useState(false);
  const [issued, setIssued] = useState<{ id: number; nomer: string } | null>(null);
  const seq = useRef(0);

  const load = useCallback(async (f: InvoiceFilter) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(`/api/admin/scheta?filter=${f}`, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as InvoicesResult;
      if (my === seq.current) setData(d);
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load(filter);
  }, [load, filter]);

  // «Выставить счёт» (Z177-n49) — над таблицей и на ПК, и на телефоне; окно то же, что «Пополнить» у партнёра (`IssueInvoiceDialog`)
  const header = (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Счета</div>
        <p className="mt-1 text-sm text-tertiary">Кто что заказал и что оплачено</p>
      </div>
      <Button size="md" color="primary" className="w-full sm:w-auto min-h-11 md:min-h-0" onPress={() => setIssue(true)} data-testid="vystavit-schet">Выставить счёт</Button>
    </div>
  );
  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить счета</p>
          <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={() => void load(filter)}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (!data) return <div className="flex flex-col gap-6">{header}<div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем счета…" /></div></div>;

  const items = data.items;
  const tabs = (
    <FilterGroup label="Какие счета" items={TABS.map((t) => ({ id: t.id, label: `${t.label}${t.id === "open" ? ` · ${num(data.counts.open)}` : ""}` }))} value={filter} onChange={setFilter} />
  );
  const paidBtn = (i: InvoiceRow, wide = false) =>
    i.state === "open" ? <Button size={wide ? "md" : "sm"} color="primary" className={wide ? "w-full min-h-11" : ACT_BTN} onPress={() => setPay(i)} aria-label={`Счёт № ${i.nomer}: оплата пришла`}>Оплата пришла</Button> : null;
  const updBtn = (i: InvoiceRow, wide = false) =>
    i.state === "paid" ? <Button size={wide ? "md" : "sm"} color={i.updAt ? "secondary" : "primary"} className={wide ? "w-full min-h-11" : ACT_BTN} onPress={() => setUpd(i)} aria-label={`УПД к счёту № ${i.nomer}`}>УПД</Button> : null;
  const paidTab = filter === "paid";

  return (
    <div className="flex flex-col gap-6">
      {header}
      {notice && <p role="status" className="note">{notice}</p>}
      {issued && (
        <div role="status" className="note flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between" data-testid="schet-vystavlen-plashka">
          <span>Счёт № {issued.nomer} выставлен — он в «Ждут оплаты».</span>
          <InvoiceLink id={issued.id} href={adminInvoiceUrl(issued.id)} />
        </div>
      )}
      {failed && <p role="alert" className="note">Не удалось обновить. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load(filter)}>Повторить</Button></p>}
      <div className={busy ? "flex flex-col gap-4 opacity-70 transition-opacity" : "flex flex-col gap-4 transition-opacity"} aria-busy={busy}>
        {tabs}
        {items.length === 0 ? (
          <div className="rounded-xl bg-primary p-5 text-sm text-tertiary ring-1 ring-inset ring-primary">{filter === "open" ? "Неоплаченных счетов нет." : "Счетов нет."}</div>
        ) : (
          <>
            <div className="hidden md:block">
              <TableCard.Root size="sm">
                <Table aria-label="Счета" size="sm">
                  <Table.Header>
                    <Table.Head id="no" isRowHeader label="№" />
                    <Table.Head id="p" label="Партнёр" className="px-3" />
                    <Table.Head id="sum" label="Сумма" className="px-3 text-right" />
                    <Table.Head id="at" label={paidTab ? "Оплачен" : "Выставлен"} className="px-3" />
                    <Table.Head id="st" label={paidTab ? "УПД" : ""} className="px-3 pr-5 text-right" />
                  </Table.Header>
                  <Table.Body items={items}>
                    {(i: InvoiceRow) => (
                      <Table.Row id={String(i.id)} href={partnerHref(i)}>
                        <Table.Cell className="font-semibold text-primary">{i.nomer}</Table.Cell>
                        <Table.Cell className="px-3 text-primary">
                          <Table.CellLink href={partnerHref(i)} className="font-semibold text-primary">{i.partnerName}</Table.CellLink>
                          <span className="block text-sm text-tertiary">{num(i.qty)} планировок</span>
                        </Table.Cell>
                        <Table.Cell className="whitespace-nowrap px-3 text-right font-semibold tabular-nums text-primary">{rubles(i.sum)}</Table.Cell>
                        <Table.Cell className="whitespace-nowrap px-3 text-secondary">{paidTab && i.paidOn ? ruDay(i.paidOn).slice(0, 5) : day(i.at)}{i.state === "paid" && i.payNo ? <span className="block text-sm text-tertiary">платёжка № {i.payNo}</span> : null}{i.byAdmin ? <span className="block text-sm text-tertiary">выставил администратор</span> : null}</Table.Cell>
                        <Table.Cell className={ACT_CELL}>
                          {i.state === "paid"
                            ? <span className={ACT_ROW}>{paidTab ? <UpdState i={i} /> : <State i={i} />}{updBtn(i)}</span>
                            : <span className={ACT_ROW}>{paidBtn(i) ?? <State i={i} />}</span>}
                        </Table.Cell>
                      </Table.Row>
                    )}
                  </Table.Body>
                </Table>
              </TableCard.Root>
            </div>
            <div className="flex flex-col gap-4 md:hidden">
              {items.map((i) => (
                <RowCard key={i.id} label={`Счёт № ${i.nomer}`} href={partnerHref(i)}>
                  <div className="flex items-center justify-between gap-3">
                    <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Счёт № {i.nomer}</div>
                    <State i={i} />
                  </div>
                  <div className="text-sm font-semibold text-primary">{i.partnerName}</div>
                  <p className="text-sm text-tertiary">{num(i.qty)} планировок · {rubles(i.sum)} · выставлен {day(i.at)}{i.byAdmin ? " администратором" : ""}{i.state === "paid" && i.payNo ? ` · платёжка № ${i.payNo}` : ""}</p>
                  {i.state === "paid" ? <div className="flex flex-wrap items-center gap-2"><UpdState i={i} /></div> : null}
                  {paidBtn(i, true)}
                  {updBtn(i, true)}
                </RowCard>
              ))}
            </div>
          </>
        )}
        <p className="text-sm text-tertiary">«Оплачен» — планировки сразу в пакет партнёра, дата и № платёжки в журнале.</p>
      </div>
      <IssueInvoiceDialog
        open={issue}
        onClose={() => setIssue(false)}
        onDone={(r) => { setIssue(false); setNotice(null); setIssued({ id: r.id, nomer: r.nomer }); if (filter === "open") void load(filter); else setFilter("open"); }}
      />
      <UpdDialog invoice={upd} onClose={() => setUpd(null)} onDone={() => void load(filter)} />
      {pay && (
        <PayDialog
          open
          partnerId={pay.partnerId}
          partnerName={pay.partnerName}
          invoices={[{ id: pay.id, nomer: pay.nomer, qty: pay.qty, unit: pay.unit, sum: pay.sum, status: pay.state === "open" ? "open" : "cancelled", at: pay.at }]}
          preselect={pay.id}
          onClose={() => setPay(null)}
          onDone={(m) => { setPay(null); setNotice(m); void load(filter); }}
        />
      )}
    </div>
  );
}
