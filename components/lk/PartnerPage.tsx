"use client";

// «Админ → Партнёры → <партнёр>» (Z177-n56, макет v2 согласован владельцем 29.12, TG 656): шапка с одной главной кнопкой и «···»,
// 4 числа (каждое ведёт на свою вкладку), 8 вкладок в адресе `?tab=`, «Обзор» — список строк-переходов на общем Table/RowCard.
// Окна (пакет, вход, договор, пределы, остановка) — те же, что в «···» списка партнёров; данные — те же ручки, что у «Партнёров», «Подписок», «Загрузок»,
// и ручки партнёра: вход и сотрудники (…/access), пределы (…/predely), договор и сканы (…/dogovor). Вкладки «Доступ», «API», «Договор» — PartnerPanels.

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { Key } from "react-aria-components";
import { Button } from "@/components/base/buttons/button";
import { Badge, BadgeWithDot } from "@/components/base/badges/badges";
import { ProgressBarBase } from "@/components/base/progress-indicators/progress-indicators";
import { Dropdown } from "@/components/base/dropdown/dropdown";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { Tabs } from "@/components/application/tabs/tabs";
import { AccessDialog } from "@/components/lk/AccessDialog";
import { DogovorDialog } from "@/components/lk/DogovorDialog";
import { IssueInvoiceDialog } from "@/components/lk/IssueInvoiceDialog";
import { PartnerZhurnal } from "@/components/lk/PartnerZhurnal";
import { NachisleniyaView } from "@/components/lk/NachisleniyaView";
import { AccessDialog as StopDialog } from "@/components/lk/NachisleniyaDialogs";
import { PackageDialog, type Saved } from "@/components/lk/PackageDialog";
import { PredelyDialog } from "@/components/lk/PredelyDialog";
import { UploadsView } from "@/components/lk/UploadsView";
import { ApiPanel, DogovorPanel, DostupPanel, Fields, Pozzhe, Section, Soon, keysLine, tabBadge } from "@/components/lk/PartnerPanels";
import type { AccessInfo } from "@/lib/admin/login-access";
import type { PredelyInfo } from "@/lib/admin/predely";
import type { FajlItem } from "@/lib/partner/dogovor-repo";
import type { Tekushchee } from "@/lib/partner/dogovor-polya";
import type { PartnerItem } from "@/lib/admin/partners";
import { STATUS_LABEL, num, type PartnerStatus } from "@/lib/admin/partners-view";
import type { AdminSub } from "@/lib/subscription/admin";
import { PARTNER_TABS, partnerTab, ruDate, staffLine, toPay, type PartnerTab } from "@/lib/admin/partner-page";

const STATUS_COLOR: Record<PartnerStatus, "success" | "warning" | "error" | "gray"> = { active: "success", low: "warning", exhausted: "error", stopped: "gray" };

type Dogovor = { tekushchee: Tekushchee; faily: FajlItem[] };
/** Ручки партнёра; не ответила — `null`, вкладка показывает «не загрузилось», остальная страница работает. */
type Data = { p: PartnerItem; sub: AdminSub | null; uploads30: number | null; access: AccessInfo | null; predely: PredelyInfo | null; dogovor: Dogovor | null };

const json = async <T,>(r: Response): Promise<T | null> => (r.ok ? ((await r.json()) as T) : null);

/** Число шапки: подпись, число, ведёт на вкладку (правило Д: плитки — только числа-итоги). */
function Stat({ label, href, title, children }: { label: string; href: string; title?: string; children: ReactNode }) {
  return (
    <Link href={href} title={title} className="flex min-w-0 flex-col gap-1 rounded-xl bg-primary p-4 ring-1 ring-inset ring-secondary outline-focus-ring transition duration-100 ease-linear hover:bg-secondary focus-visible:outline-2 focus-visible:outline-offset-2">
      <span className="text-sm text-tertiary">{label}</span>
      {children}
    </Link>
  );
}


export function PartnerPage({ partnerId }: { partnerId: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const sp = useSearchParams();
  const tab = partnerTab(sp.get("tab"));
  const tabHref = (t: PartnerTab) => (t === "obzor" ? pathname : `${pathname}?tab=${t}`);

  const [data, setData] = useState<Data | null>(null);
  const [state, setState] = useState<"load" | "fail" | "none" | "ok">("load");
  const [reloadKey, setReloadKey] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [dlg, setDlg] = useState<null | "package" | "access" | "dogovor" | "predely" | "stop" | "invoice">(null);

  const load = useCallback(async () => {
    try {
      const id = encodeURIComponent(partnerId);
      const opt = { cache: "no-store" } as const;
      const [pr, sr, ur, ar, dr, gr] = await Promise.all([
        fetch("/api/admin/partners", opt),
        fetch("/api/admin/podpiski", opt),
        fetch(`/api/admin/uploads?partner=${id}&period=30d`, opt),
        fetch(`/api/admin/partners/${id}/access`, opt).catch(() => null),
        fetch(`/api/admin/partners/${id}/predely`, opt).catch(() => null),
        fetch(`/api/admin/partners/${id}/dogovor`, opt).catch(() => null),
      ]);
      if (!pr.ok) throw new Error(String(pr.status));
      const p = ((await pr.json()) as { partners: PartnerItem[] }).partners.find((x) => x.id === partnerId);
      if (!p) return setState("none");
      const sub = sr.ok ? (((await sr.json()) as { subs: AdminSub[] }).subs.find((s) => s.partnerId === partnerId && s.status === "active") ?? null) : null;
      const uploads30 = ur.ok ? ((await ur.json()) as { total: number }).total : null;
      const access = ar ? await json<AccessInfo>(ar).catch(() => null) : null;
      const predely = dr ? await json<PredelyInfo>(dr).catch(() => null) : null;
      const dogovor = gr ? await json<Dogovor>(gr).catch(() => null) : null;
      setData({ p, sub, uploads30, access, predely, dogovor: dogovor?.faily ? dogovor : null });
      setState("ok");
    } catch {
      setState((s) => (s === "ok" ? "ok" : "fail"));
    }
  }, [partnerId]);
  useEffect(() => {
    void load();
  }, [load, reloadKey]);
  // На 375 полоса вкладок шире экрана: выбранная (по ?tab= или после клика) должна быть видна — прокручиваем полосу к ней (кадры n56е, 29.12).
  const tabsBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Вкладки React Aria дорисовывает уже после этого эффекта (сборка коллекции) — ищем выбранную на следующих кадрах,
    // иначе на 375 лента стояла в начале и выбранной «Загрузки»/«Журнал» не было видно (замер d1 29.12: scrollLeft 0).
    let raf = 0;
    let tries = 0;
    const center = () => {
      const box = tabsBox.current;
      const el = box?.querySelector<HTMLElement>("[role=tab][aria-selected=true]");
      if (!box || !el) {
        if (++tries < 30) raf = requestAnimationFrame(center);
        return;
      }
      const b = box.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      if (r.left < b.left || r.right > b.right) box.scrollLeft += r.left + r.width / 2 - (b.left + b.width / 2);
    };
    raf = requestAnimationFrame(center);
    return () => cancelAnimationFrame(raf);
  }, [tab, state]);

  const changed = (m?: string) => {
    setDlg(null);
    if (m) setNotice(m);
    setReloadKey((k) => k + 1);
  };

  const back = <Link href="/admin/partners" className="inline-flex min-h-11 items-center self-start text-sm font-semibold text-tertiary hover:text-secondary md:min-h-0">‹ Партнёры</Link>;
  if (state !== "ok" || !data) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        {state === "load" && <div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем партнёра…" /></div>}
        {state === "none" && <div className="card"><p className="text-md font-semibold text-primary">Партнёр не найден</p></div>}
        {state === "fail" && (
          <div role="alert" className="card flex flex-col items-start gap-3">
            <p className="text-md font-semibold text-primary">Не получилось загрузить партнёра</p>
            <Button size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
          </div>
        )}
      </div>
    );
  }

  const { p, sub, uploads30, access, predely, dogovor } = data;
  const share = p.size > 0 ? Math.min(100, Math.round((p.remaining / p.size) * 100)) : 0;
  const open = p.invoices.filter((i) => i.status === "open");
  const subOpen = sub?.openInvoices.length ?? 0;
  const pay = toPay(open, subOpen, sub?.qty);
  const contract = p.contractNo ? `№ ${p.contractNo}${p.contractDate ? ` от ${ruDate(p.contractDate)}` : ""}` : "";

  const obzor: { t: PartnerTab; name: string; now: ReactNode }[] = [
    { t: "paket", name: "Пакет", now: `${num(p.remaining)} из ${num(p.size)}${p.left && p.left !== "—" ? ` · ${p.left}` : ""}` },
    { t: "scheta", name: "Счета и подписка", now: pay.invoices > 0 ? <Badge type="pill-color" size="sm" color="warning">{pay.invoices} к оплате</Badge> : sub ? `${num(sub.qty ?? 0)} в месяц` : "—" },
    { t: "dogovor", name: "Договор", now: contract || <Badge type="pill-color" size="sm" color="gray">нет</Badge> },
    { t: "dostup", name: "Доступ и сотрудники", now: access ? staffLine(access.staff) : p.phone ? (p.hasCode ? "телефон · код выдан" : "телефон · кода нет") : <Badge type="pill-color" size="sm" color="gray">телефона нет</Badge> },
    { t: "api", name: "Подключение сайта", now: predely ? `${keysLine(predely.activeKeys)} · одновременно до ${num(predely.now.concurrent)} загрузок` : "—" },
    { t: "zagruzki", name: "Загрузки", now: uploads30 === null ? "—" : `${num(uploads30)} за 30 дн.` },
    { t: "zhurnal", name: "Журнал", now: "кто что менял и кто открывал загрузки" },
  ];

  /** Счётчики вкладок, как в макете: «Счета 1», «Доступ 3», «API 2», «Загрузки 128» — те же числа, что в «Обзоре». */
  const counts: Partial<Record<PartnerTab, number | null>> = { scheta: pay.invoices, dostup: access?.staff.filter((s) => s.active).length ?? null, api: predely?.activeKeys ?? null, zagruzki: uploads30 };

  const stopBtn = (
    <Button size="md" color={p.stopped ? "secondary" : "secondary-destructive"} className="min-h-11 w-full md:min-h-0 md:w-auto" onPress={() => setDlg("stop")}>
      {p.stopped ? "Вернуть доступ" : "Остановить доступ…"}
    </Button>
  );

  const panels: Record<PartnerTab, ReactNode> = {
    obzor: (
      <div className="flex flex-col gap-4">
        <div className="hidden xl:block">
          <TableCard.Root size="sm">
            <Table aria-label="Обзор партнёра" size="sm">
              <Table.Header>
                <Table.Head id="name" isRowHeader label="Раздел" />
                <Table.Head id="now" label="Сейчас" className="px-3" />
              </Table.Header>
              <Table.Body items={obzor.map((o) => ({ ...o, id: o.t }))}>
                {(o) => (
                  <Table.Row id={o.t} href={tabHref(o.t)}>
                    <Table.Cell className="font-semibold text-primary">{o.name}</Table.Cell>
                    <Table.Cell className="px-3 text-secondary">{o.now}</Table.Cell>
                  </Table.Row>
                )}
              </Table.Body>
            </Table>
          </TableCard.Root>
        </div>
        <div className="flex flex-col gap-3 xl:hidden">
          {obzor.map((o) => (
            <RowCard key={o.t} label={o.name} href={tabHref(o.t)}>
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="font-semibold text-primary">{o.name}</span>
                <span className="text-right text-secondary">{o.now}</span>
              </div>
            </RowCard>
          ))}
        </div>
        <div>{stopBtn}</div>
      </div>
    ),
    paket: (
      <div className="flex flex-col gap-6">
        <Section title="Пакет" action={<Button size="sm" color="secondary" onPress={() => setDlg("package")}>Изменить</Button>}>
          <Fields rows={[["Вид", p.mode === "live" ? "Платный" : "Тестовый"], ["Размер", num(p.size)], ["Хватит на", p.left], ["Срок остатка", <Pozzhe key="srok" />], ["Письмо при 15 %", p.mail]]} />
        </Section>
        <NachisleniyaView partnerId={partnerId} embedded />
      </div>
    ),
    scheta: (
      <div className="flex flex-col gap-6">
        <Section title="Подписка" action={<Button size="sm" color="secondary" href="/admin/podpiski">Изменить</Button>}>
          {sub ? (
            <Fields rows={[["В месяц", num(sub.qty ?? 0)], ["Счёт", sub.day ? `${sub.day}-го числа` : "—"], ["Ближайший", sub.nextInvoice ? <span key="blizh" data-testid="blizhajshij">{ruDate(sub.nextInvoice)}{sub.nextNote ? <span className="block font-normal text-tertiary">{sub.nextNote}</span> : null}</span> : "—"], ["Почта", sub.email ?? "—"]]} />
          ) : (
            <p className="text-sm text-tertiary">Подписки нет.</p>
          )}
        </Section>
        <Section title="Ждут оплаты" action={<Button size="sm" color="secondary" onPress={() => setDlg("invoice")}>Выставить счёт</Button>}>
          {pay.invoices === 0 ? (
            <p className="text-sm text-tertiary">Неоплаченных счетов нет. <Link href="/admin/scheta" className="font-semibold text-brand-secondary hover:underline">Все счета</Link></p>
          ) : (
            <Fields
              rows={[
                ...open.map((i): [string, ReactNode] => [`№ ${i.nomer}`, `${num(i.qty)} · ${num(i.sum)} ₽`]),
                ...(sub?.openInvoices ?? []).map((i): [string, ReactNode] => [`№ ${i.no}`, `подписка · ${num(Math.round(i.sumKop / 100))} ₽`]),
              ]}
            />
          )}
        </Section>
        <Section title="Все счета партнёра">
          <Soon what="Таблица счетов партнёра: № · дата · вид · планировок · статус, с выбором «К оплате · Оплачены · Все» — пока все счета в разделе «Счета» общим списком." />
        </Section>
      </div>
    ),
    dogovor: <DogovorPanel partnerId={partnerId} tekushchee={dogovor?.tekushchee ?? null} faily={dogovor?.faily ?? null} fallback={{ no: p.contractNo, date: p.contractDate }} onEdit={() => setDlg("dogovor")} />,
    dostup: <DostupPanel phone={p.phone} hasCode={p.hasCode} tgBound={p.tgBound} staff={access?.staff ?? null} onIssue={() => setDlg("access")} />,
    api: <ApiPanel predely={predely} onEdit={() => setDlg("predely")} />,
    zagruzki: <UploadsView key={partnerId} cardBase="/admin/uploads/" partner={partnerId} />,   // key: другой партнёр без перезагрузки — заново, а не с фильтром прежнего (a8 MINOR)
    zhurnal: <PartnerZhurnal key={p.id} partnerId={p.id} />,
  };

  return (
    <div className="flex flex-col gap-6">
      <div>
        {back}
        <div className="mt-2 flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
          <div className="min-w-0">
            <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary [overflow-wrap:anywhere]">{p.name}</div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Badge type="pill-color" size="sm" color="gray">{p.mode === "live" ? "Платный" : "Тестовый"}</Badge>
              <BadgeWithDot type="pill-color" size="sm" color={STATUS_COLOR[p.status]}>{STATUS_LABEL[p.status]}</BadgeWithDot>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button size="md" color="primary" className="min-h-11 flex-1 md:min-h-0 md:flex-none" onPress={() => setDlg("package")}>Пополнить пакет</Button>
            <Dropdown.Root>
              <Dropdown.DotsButton className="flex size-11 items-center justify-center rounded-lg ring-1 ring-inset ring-primary md:size-10" />
              <Dropdown.Popover className="w-56" placement="bottom end">
                <Dropdown.Menu aria-label={`Действия: ${p.name}`}>
                  <Dropdown.Item onAction={() => setDlg("access")}>Вход в кабинет</Dropdown.Item>
                  <Dropdown.Item onAction={() => setDlg("invoice")}>Выставить счёт</Dropdown.Item>
                  <Dropdown.Item onAction={() => setDlg("stop")}>
                    <span className={p.stopped ? "" : "text-error-primary"}>{p.stopped ? "Вернуть доступ" : "Остановить доступ…"}</span>
                  </Dropdown.Item>
                </Dropdown.Menu>
              </Dropdown.Popover>
            </Dropdown.Root>
          </div>
        </div>
      </div>

      {notice && <p role="status" className="note">{notice}</p>}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="partner-stats">
        <Stat label="Осталось" href={tabHref("paket")} title={`хватит ${p.left}`}>
          <span className="text-display-xs font-semibold tabular-nums text-primary">{num(p.remaining)} <span className="text-md font-medium text-tertiary">/ {num(p.size)}</span></span>
          <ProgressBarBase value={share} className="h-1.5" progressClassName="bg-brand-solid" />
        </Stat>
        <Stat label="К оплате" href={tabHref("scheta")}>
          <span className="text-display-xs font-semibold tabular-nums text-primary">{num(pay.qty)}</span>
        </Stat>
        <Stat label="Подписка" href={tabHref("scheta")}>
          <span className="text-display-xs font-semibold tabular-nums text-primary">{sub ? <>{num(sub.qty ?? 0)} <span className="text-md font-medium text-tertiary">/ мес</span></> : "—"}</span>
        </Stat>
        <Stat label="Загрузок, 30 дн" href={tabHref("zagruzki")}>
          <span className="text-display-xs font-semibold tabular-nums text-primary">{uploads30 === null ? "—" : num(uploads30)}</span>
        </Stat>
      </div>

      <Tabs selectedKey={tab} onSelectionChange={(k: Key) => router.replace(tabHref(partnerTab(String(k))), { scroll: false })}>
        <div ref={tabsBox} className="-mx-4 overflow-x-auto px-4 md:mx-0 md:px-0" data-testid="partner-tabs">
          <Tabs.List type="underline" size="sm" aria-label="Разделы партнёра" className="min-w-max border-b border-secondary">
            {PARTNER_TABS.map((t) => (
              <Tabs.Item key={t.id} id={t.id} label={t.label} badge={tabBadge(counts[t.id])} className="min-h-11 md:min-h-0" />
            ))}
          </Tabs.List>
        </div>
        {PARTNER_TABS.map((t) => (
          <Tabs.Panel key={t.id} id={t.id} className="pt-6">
            {t.id === tab ? panels[t.id] : null}
          </Tabs.Panel>
        ))}
      </Tabs>

      <PackageDialog
        target={dlg === "package" ? { kind: "edit", partner: p } : null}
        onClose={() => setDlg(null)}
        onSaved={(s: Saved) => changed(`Пакет сохранён: осталось ${num(s.remaining)} из ${num(s.size)}.`)}
      />
      <AccessDialog partner={dlg === "access" ? p : null} onClose={() => setDlg(null)} onChanged={() => changed()} />
      <DogovorDialog partner={dlg === "dogovor" ? { id: p.id, name: p.name } : null} onClose={() => setDlg(null)} onChanged={() => changed()} />
      <PredelyDialog partner={dlg === "predely" ? p : null} onClose={() => setDlg(null)} onChanged={() => changed()} />
      <StopDialog target={dlg === "stop" ? { id: p.id, name: p.name, stopped: p.stopped } : null} onClose={() => setDlg(null)} onDone={(m) => changed(m)} />
      <IssueInvoiceDialog open={dlg === "invoice"} onClose={() => setDlg(null)} onDone={() => changed("Счёт выставлен.")} />
    </div>
  );
}
