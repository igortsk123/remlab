"use client";

// «Админ → Ссылки покупателей» (Z149 шаг 5; макет d1 `T-20261230-z177/ssylki-pokupatelej-maket/`, ответ Astra 30.12 п.3): сотруднику Админа — сводка, фильтры, таблица ссылок.
// Подробная история визитов — только в карточке и только владельцу (режет ручка, `forStaff`). IP покупателя нигде не показываем.
// Данные — GET /api/usage/admin. Состояния макета: загрузка, ошибка + «Повторить», пусто впервые, ничего не найдено, мало данных, больше потолка визитов, таблица обрезана.
// Разметка вынесена в чистые `SsylkiBody` / `Funnel` / `DaysChart` — их проверяют тесты на готовой разметке без сети.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { Checkbox } from "@/components/base/checkbox/checkbox";
import { HintPopover } from "@/components/base/hint/hint-popover";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import type { AdminUsage, LinkLine } from "@/lib/usage/admin-report";
import {
  DEFAULT_FILTERS, FUNNEL_NAME, PERIODS, canShowMore, chipsOf, dayOfMonth, fmtDay, fmtDayTime, fmtNum, fmtPct, fmtSec, footOf, modeOf, queryOf, tilesOf,
  PAGE_LIMITS, type Chip, type Filters,
} from "@/lib/usage/admin-view";

const CARD = "/admin/ssylki-pokupatelej/";
const plural = (n: number, w: [string, string, string]): string => {
  const a = Math.abs(n) % 100, b = a % 10;
  return a > 10 && a < 20 ? w[2] : b === 1 ? w[0] : b >= 2 && b <= 4 ? w[1] : w[2];
};
const links = (n: number): string => `${fmtNum(n)} ${plural(n, ["ссылка", "ссылки", "ссылок"])}`;

export function Head({ at, caption }: { at: Date | null; caption: string }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex flex-col gap-1">
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Ссылки покупателей</div>
        <p className="text-sm text-tertiary">
          Что покупатели делали в турах по ссылкам: открыли, смотрели, меняли мебель, ушли в магазин
          <HintPopover hint={caption} className="ml-1 -my-1 align-middle"><span className="inline-flex size-5 items-center justify-center rounded-full text-xs font-semibold ring-1 ring-inset ring-current">i</span></HintPopover>
        </p>
      </div>
      {at && <span className="whitespace-nowrap pt-1 text-sm text-quaternary">данные на {fmtDayTime(at.toISOString())}</span>}
    </div>
  );
}

function Filter({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-1.5 md:w-56"><span className="text-sm font-semibold text-secondary">{label}</span>{children}</div>;
}

export function Filters_({ data, f, set, reset, count }: { data: AdminUsage | null; f: Filters; set: (p: Partial<Filters>) => void; reset: () => void; count: string }) {
  const partners = data?.partnerOptions ?? [], agents = data?.agentOptions ?? [];
  const pName = partners.find((p) => p.id === f.partner)?.name ?? null;
  const aLabel = agents.find((a) => String(a.id) === f.agent)?.label ?? null;
  const chips: Chip[] = chipsOf(f, pName, aLabel);
  const off = (c: Chip["key"]): Partial<Filters> => (c === "partner" ? { partner: "", agent: "" } : c === "agent" ? { agent: "" } : c === "days" ? { days: DEFAULT_FILTERS.days } : { test: false });
  return (
    <div className="card flex flex-col gap-4">
      <div className="flex flex-col gap-3 md:flex-row md:flex-wrap md:items-end">
        <Filter label="Компания">
          <NativeSelect selectClassName="pr-9" aria-label="Компания" size="md" value={f.partner} onChange={(e) => set({ partner: e.target.value, agent: "" })}
            options={[{ label: "Все компании", value: "" }, ...partners.map((p) => ({ label: p.name, value: p.id }))]} />
        </Filter>
        <Filter label="Агент">
          <NativeSelect selectClassName="pr-9" aria-label="Агент" size="md" value={f.agent} disabled={!f.partner} onChange={(e) => set({ agent: e.target.value })}
            options={[{ label: f.partner ? "Все агенты" : "сначала компания", value: "" }, ...(f.partner ? agents.map((a) => ({ label: a.label, value: String(a.id) })) : [])]} />
        </Filter>
        <Filter label="Период">
          <NativeSelect selectClassName="pr-9" aria-label="Период" size="md" value={String(f.days)} onChange={(e) => set({ days: Number(e.target.value) })}
            options={PERIODS.map((p) => ({ label: p.label, value: String(p.days) }))} />
        </Filter>
        <div className="flex min-h-11 items-center"><Checkbox size="md" label="Считать тестовые" isSelected={f.test} onChange={(v) => set({ test: v })} /></div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm text-tertiary">
        <span>{count}</span>
        {chips.map((c) => (
          <span key={c.key} className="inline-flex min-h-8 items-center gap-0.5 rounded-full bg-brand-secondary pl-3 text-sm font-semibold text-brand-secondary">
            {c.label}
            <button type="button" aria-label={`Убрать фильтр ${c.label}`} className="inline-flex min-h-11 min-w-11 items-center justify-center" onClick={() => set(off(c.key))}>×</button>
          </span>
        ))}
        {chips.length > 0 && <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={reset}>Сбросить</Button>}
      </div>
    </div>
  );
}

export function Plashka({ title, text }: { title: string; text: string }) {
  return <p role="status" className="note flex gap-2"><span aria-hidden>!</span><span><b>{title}</b> {text}</span></p>;
}

export function Tiles({ data }: { data: AdminUsage }) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
      {tilesOf(data).map((t) => (
        <div key={t.key} className="flex min-w-0 flex-col gap-1.5 rounded-2xl border border-secondary bg-primary p-3.5 md:px-5 md:py-4.5">
          <span className="text-sm font-semibold text-tertiary">{t.label}</span>
          <span className="whitespace-nowrap text-xl font-bold tabular-nums text-primary md:text-display-xs">{t.value}</span>
        </div>
      ))}
    </div>
  );
}

/** Воронка: полосы — доля от «опубликовано»; справа число и два процента ТЕКСТОМ («от прошлой · от опубликованных»), не только цветом. */
export function Funnel({ data, grey }: { data: AdminUsage; grey: boolean }) {
  const max = Math.max(1, data.funnel[0]?.n ?? 1);
  return (
    <ul className="flex flex-col gap-3" aria-label="Воронка">
      {data.funnel.map((s, i) => (
        <li key={s.key} className="grid grid-cols-[minmax(0,1fr)_3rem_6rem] items-center gap-x-3 gap-y-1 md:grid-cols-[9rem_minmax(0,1fr)_4rem_7.5rem]">
          <span className="col-span-3 font-semibold text-secondary md:col-span-1">{FUNNEL_NAME[s.key]}</span>
          <span className="col-span-1 block h-3 rounded-r bg-tertiary md:col-span-1">
            <span className={`block h-3 rounded-r ${grey ? "bg-quaternary" : "bg-brand-solid"}`} style={{ width: `${s.n === 0 ? 0 : Math.max(1, Math.round((s.n / max) * 100))}%`, minWidth: s.n ? 2 : 0 }} />
          </span>
          <span className="text-right text-md font-bold tabular-nums text-primary">{fmtNum(s.n)}</span>
          <span className="whitespace-nowrap text-right text-xs tabular-nums text-tertiary">{i === 0 ? "—" : `${fmtPct(s.ofPrev)} · ${fmtPct(s.ofPublished)}`}</span>
        </li>
      ))}
    </ul>
  );
}

/** Визиты по дням, 14 дней: один цвет, подписи через день. */
export function DaysChart({ data }: { data: AdminUsage }) {
  const d = data.days, max = Math.max(1, ...d.map((x) => x.visits));
  return (
    <div className="flex flex-col gap-2">
      <div role="img" aria-label={`Визиты по дням за ${d.length} дней: ${d.reduce((a, x) => a + x.visits, 0)}`} className="flex h-32 items-end gap-0.5 border-b border-secondary">
        {d.map((x) => <i key={x.day} title={`${fmtDay(`${x.day}T12:00:00Z`)}: ${x.visits}`} className="block min-w-0 flex-1 rounded-t bg-brand-solid" style={{ height: `${Math.round((x.visits / max) * 100)}%`, minHeight: x.visits ? 2 : 0 }} />)}
      </div>
      <div className="flex gap-0.5 text-xs tabular-nums text-quaternary">{d.map((x, i) => <span key={x.day} className={`min-w-0 flex-1 text-center ${i % 2 ? "invisible" : ""}`}>{dayOfMonth(x.day)}</span>)}</div>
    </div>
  );
}

const lastVisit = (l: LinkLine): string => (l.lastVisitAt ? fmtDayTime(l.lastVisitAt) : "—");
const TestBadge = () => <Badge type="modern" color="gray" size="sm">тест</Badge>;

export function LinksTable({ data, test, f, more }: { data: AdminUsage; test: boolean; f: Filters; more: () => void }) {
  const rows = data.table;
  const foot = (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-secondary px-5 py-3 text-sm text-tertiary">
      <span>{footOf(data)}</span>
      {canShowMore(data, f) && <Button className="min-h-11 w-full md:min-h-0 md:w-auto" size="md" color="secondary" onPress={more}>Показать {PAGE_LIMITS.more}</Button>}
    </div>
  );
  return (
    <>
      <div className="hidden md:block">
        <TableCard.Root size="sm">
          <div className="flex items-center justify-between gap-3 border-b border-secondary px-5 py-4">
            <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Ссылки</div>
            <span className="text-sm text-quaternary">нажмите на номер — карточка ссылки</span>
          </div>
          <Table aria-label="Ссылки покупателей" size="sm">
            <Table.Header>
              <Table.Head id="id" isRowHeader label="Ссылка" />
              <Table.Head id="partner" label="Компания" />
              <Table.Head id="agent" label="Агент" />
              <Table.Head id="pub" label="Опубликована" className="max-[1500px]:hidden" />
              <Table.Head id="visits" label="Визитов" className="text-right" />
              <Table.Head id="time" label="Акт. время" className="text-right" />
              <Table.Head id="rooms" label="Комнат" className="text-right" />
              <Table.Head id="rep" label="Замен" className="text-right" />
              <Table.Head id="shop" label="В магазин" className="text-right" />
              <Table.Head id="last" label="Последний визит ↓" />
              <Table.Head id="copied" label="Копировали" />
            </Table.Header>
            <Table.Body items={rows}>
              {(l) => (
                <Table.Row id={l.id} href={`${CARD}${l.id}`}>
                  <Table.Cell className="whitespace-nowrap"><Table.CellLink href={`${CARD}${l.id}`}><span className="font-mono">{l.id.slice(0, 8)}</span></Table.CellLink><span className="block text-xs text-quaternary">{l.channel}</span></Table.Cell>
                  <Table.Cell>{l.partner}{test && l.test && <span className="block"><TestBadge /></span>}</Table.Cell>
                  <Table.Cell className="whitespace-nowrap">{l.agent}</Table.Cell>
                  <Table.Cell className="whitespace-nowrap max-[1500px]:hidden">{fmtDay(l.createdAt)}</Table.Cell>
                  <Table.Cell className="whitespace-nowrap text-right tabular-nums">{l.visits}{l.repeatVisits > 0 && <span className="block text-xs text-quaternary">{l.repeatVisits} повт.</span>}</Table.Cell>
                  <Table.Cell className={`whitespace-nowrap text-right tabular-nums ${l.activeSec ? "" : "text-quaternary"}`}>{l.activeSec ? fmtSec(l.activeSec) : "—"}</Table.Cell>
                  <Table.Cell className="text-right tabular-nums">{l.rooms}</Table.Cell>
                  <Table.Cell className="text-right tabular-nums">{l.replaces}</Table.Cell>
                  <Table.Cell className="text-right tabular-nums">{l.shop}</Table.Cell>
                  <Table.Cell className={`whitespace-nowrap ${l.lastVisitAt ? "" : "text-quaternary"}`}>{lastVisit(l)}</Table.Cell>
                  <Table.Cell>{l.copied ? "да" : <span className="text-quaternary">—</span>}</Table.Cell>
                </Table.Row>
              )}
            </Table.Body>
          </Table>
          {foot}
        </TableCard.Root>
      </div>
      <div className="flex flex-col gap-3 md:hidden">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Ссылки</div>
        {rows.map((l) => (
          <RowCard key={l.id} href={`${CARD}${l.id}`} label={`Ссылка ${l.id.slice(0, 8)}, ${l.partner}`} className="gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-sm font-semibold text-brand-secondary underline">{l.id.slice(0, 8)}</span>
              {test && l.test ? <TestBadge /> : l.visits > 0 ? <Badge type="pill-color" color="success" size="sm">открывали</Badge> : <Badge type="modern" color="gray" size="sm">не открывали</Badge>}
            </div>
            <span className="text-sm text-secondary">{l.partner} · {l.agent} · {l.channel}</span>
            <div className="flex flex-wrap gap-x-3.5 gap-y-0.5 text-sm text-tertiary">
              <span>Визитов <b className="tabular-nums text-primary">{l.visits}</b></span>
              <span>Время <b className="tabular-nums text-primary">{l.activeSec ? fmtSec(l.activeSec) : "—"}</b></span>
              <span>В магазин <b className="tabular-nums text-primary">{l.shop}</b></span>
            </div>
            <span className="text-sm text-tertiary">Последний визит: {lastVisit(l)}</span>
          </RowCard>
        ))}
        <div className="flex flex-col gap-3 text-sm text-tertiary"><span>{footOf(data)}</span>{canShowMore(data, f) && <Button className="min-h-11 w-full" size="md" color="secondary" onPress={more}>Показать {PAGE_LIMITS.more}</Button>}</div>
      </div>
    </>
  );
}

export function Empty({ icon, title, text, action }: { icon: string; title: string; text: string; action: React.ReactNode }) {
  return (
    <div className="card flex flex-col items-center gap-2.5 px-6 py-12 text-center">
      <div aria-hidden className="flex size-12 items-center justify-center rounded-xl bg-brand-secondary text-xl text-brand-secondary">{icon}</div>
      <h2 className="text-lg font-semibold text-primary">{title}</h2>
      <p className="max-w-lg text-tertiary">{text}</p>
      {action}
    </div>
  );
}

/** Содержимое экрана при готовом ответе: плашки, плитки, воронка + дни, таблица — или пустое состояние. */
export function SsylkiBody({ data, f, set, reset, more }: { data: AdminUsage; f: Filters; set: (p: Partial<Filters>) => void; reset: () => void; more: () => void }) {
  const mode = modeOf(data, f);
  const pName = data.partnerOptions.find((p) => p.id === f.partner)?.name;
  if (mode === "first-empty") {
    return <Empty icon="↗" title="Здесь появятся визиты покупателей" text="Пока пусто: сбор включается кнопкой владельца, и данные идут только с этого момента — задним числом не посчитать. Ссылки туров уже есть в «Все загрузки»."
      action={<Button className="min-h-11" size="md" color="secondary" href="/admin/uploads">Открыть «Все загрузки»</Button>} />;
  }
  if (mode === "nothing-found") {
    return <Empty icon="⌕" title="Ничего не нашлось" text={`${pName ? `У «${pName}» за ${f.days} дней` : `За ${f.days} дней`} нет опубликованных ссылок.${f.test ? "" : " Тестовые не считаются."}`}
      action={<Button className="min-h-11" size="md" color="secondary" onPress={reset}>Сбросить фильтры</Button>} />;
  }
  return (
    <>
      {data.truncated.visits && <Plashka title="Визитов больше 20 000" text="— сводка посчитана по первым 20 000. Сузьте период или выберите компанию, чтобы цифры были полными." />}
      {data.truncated.links && <Plashka title="Ссылок больше 5 000" text="— в расчёт вошли не все. Сузьте период или выберите компанию." />}
      {data.summary.fewData && <Plashka title="Данных пока мало" text="— меньше 30 ссылок и визитов. Проценты могут сильно меняться от одной ссылки." />}
      <Tiles data={data} />
      <div className="grid gap-4 min-[1100px]:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <div className="card flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold text-primary">Воронка</h2><span className="text-sm text-quaternary">% от прошлой ступени · от опубликованных</span></div>
          <Funnel data={data} grey={data.summary.fewData} />
        </div>
        <div className="card flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold text-primary">Визиты по дням</h2><span className="text-sm text-quaternary">14 дней</span></div>
          <DaysChart data={data} />
        </div>
      </div>
      <LinksTable data={data} test={f.test} f={f} more={more} />
    </>
  );
}

export function SsylkiView() {
  const [f, setF] = useState<Filters>(DEFAULT_FILTERS);
  const [data, setData] = useState<AdminUsage | null>(null);
  const [at, setAt] = useState<Date | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async (q: Filters) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(`/api/usage/admin?${queryOf(q)}`, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as AdminUsage;
      if (my !== seq.current) return;
      setData(d);
      setAt(new Date());
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load(f);
  }, [load, f]);

  const set = (p: Partial<Filters>) => setF((c) => ({ ...c, limit: PAGE_LIMITS.first, ...p }));
  const reset = () => setF(DEFAULT_FILTERS);
  const caption = data?.caption ?? "Считаем ссылки и визиты, а не людей. Переход в магазин — не покупка.";
  const count = busy && !data ? "считаем…" : failed && !data ? "—" : links(data?.summary.links ?? 0);

  return (
    <div className="flex flex-col gap-6">
      <Head at={failed && !data ? null : at} caption={caption} />
      <Filters_ data={data} f={f} set={set} reset={reset} count={count} />
      {failed && !data ? (
        <div role="alert" className="flex flex-wrap items-start gap-3 rounded-xl bg-error-primary p-4">
          <div className="flex flex-col gap-0.5"><span className="text-md font-bold text-error-primary">Не получилось загрузить</span><p className="text-sm text-primary">Сервер не ответил. Данные не пропали — попробуйте ещё раз; повторится — сузьте период.</p></div>
          <Button className="min-h-11 w-full md:ml-auto md:w-auto" size="md" color="secondary" onPress={() => void load(f)}>Повторить</Button>
        </div>
      ) : !data ? (
        <div className="card flex flex-col items-center gap-3 py-14 text-tertiary"><LoadingIndicator type="line-spinner" size="md" label={`Считаем визиты за ${f.days} дней…`} /></div>
      ) : (
        <div className={`flex flex-col gap-6 transition-opacity ${busy ? "opacity-70" : ""}`} aria-busy={busy}>
          {failed && <p role="alert" className="note">Не удалось обновить. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load(f)}>Повторить</Button></p>}
          <SsylkiBody data={data} f={f} set={set} reset={reset} more={() => set({ limit: PAGE_LIMITS.more })} />
        </div>
      )}
    </div>
  );
}
