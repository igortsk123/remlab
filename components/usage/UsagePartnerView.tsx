"use client";

// «Использование» в кабинете компании (Z177, зона З): сколько планировок сделано, сколько ссылок опубликовано, смотрят ли их покупатели и переходят ли в магазин.
// Телефон 375 — карточки вместо таблиц, без горизонтальной прокрутки; ПК — таблицы. Данные — `GET /api/usage/partner`; можно передать готовый ответ (`initial`) — для макета и тестов.
// Агент видит только свои задания, бухгалтер — итоги без списка заданий; решает сервер, экран только показывает то, что пришло.

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import type { PartnerUsage } from "@/lib/usage/partner-report";

const STATUS: Record<string, string> = { done: "Готово", failed: "Ошибка", cancelled: "Отменено", expired: "Срок вышел", queued: "В очереди", running: "В работе" };
const PERIODS: [string, number][] = [["7 дней", 7], ["30 дней", 30], ["90 дней", 90]];
const TZ = "Europe/London";

const when = (iso: string) => new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TZ });
const day = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString("ru-RU", { day: "numeric", month: "short", timeZone: "UTC" });
const pct = (v: number | null) => (v === null ? "—" : `${String(v).replace(".", ",")}%`);
const sec = (s: number | null) => (s === null ? "—" : s < 60 ? `${s} с` : `${Math.round(s / 60)} мин`);
const ymd = (d: Date) => d.toISOString().slice(0, 10);

function Card({ title, value, note }: { title: string; value: string | number; note?: string }) {
  return (
    <div className="rounded-xl border border-secondary bg-primary p-3 md:p-4">
      <p className="text-xs text-tertiary md:text-sm">{title}</p>
      <p className="mt-1 text-display-xs font-semibold text-primary md:text-display-sm">{value}</p>
      {note ? <p className="mt-0.5 text-xs text-tertiary">{note}</p> : null}
    </div>
  );
}

function Days({ days }: { days: PartnerUsage["days"] }) {
  const max = Math.max(1, ...days.flatMap((d) => [d.created, d.visits]));
  const total = days.reduce((a, d) => a + d.created, 0);
  return (
    <div className="rounded-xl border border-secondary bg-primary p-3 md:p-4" role="img" aria-label={`За 14 дней создано заданий: ${total}`}>
      <div className="flex h-24 items-end gap-1 md:h-32">
        {days.map((d) => (
          <div key={d.day} className="flex h-full min-w-0 flex-1 items-end justify-center gap-px" title={`${day(d.day)}: заданий ${d.created}, визитов ${d.visits}`}>
            <div className="w-1/2 rounded-t-sm bg-brand-solid" style={{ height: `${Math.round((d.created / max) * 100)}%`, minHeight: d.created ? 2 : 0 }} />
            <div className="w-1/2 rounded-t-sm bg-quaternary" style={{ height: `${Math.round((d.visits / max) * 100)}%`, minHeight: d.visits ? 2 : 0 }} />
          </div>
        ))}
      </div>
      <div className="mt-2 flex justify-between text-xs text-tertiary"><span>{day(days[0]!.day)}</span><span>{day(days.at(-1)!.day)}</span></div>
      <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-tertiary">
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm bg-brand-solid" />задания</span>
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm bg-quaternary" />визиты покупателей</span>
      </p>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="flex flex-col gap-3"><h2 className="text-md font-semibold text-primary md:text-lg">{title}</h2>{children}</section>;
}

export function UsagePartnerView({ initial }: { initial?: PartnerUsage }) {
  const [data, setData] = useState<PartnerUsage | null>(initial ?? null);
  const [err, setErr] = useState(false);
  const [days, setDays] = useState(30);
  const [agent, setAgent] = useState("");
  const query = useCallback(() => {
    const to = new Date(), from = new Date(to.getTime() - (days - 1) * 86_400_000);
    return `from=${ymd(from)}&to=${ymd(to)}${agent ? `&agent=${agent}` : ""}`;
  }, [days, agent]);
  const load = useCallback(async () => {
    setErr(false);
    try {
      const r = await fetch(`/api/usage/partner?${query()}`, { credentials: "same-origin" });
      if (!r.ok) throw new Error(String(r.status));
      setData((await r.json()) as PartnerUsage);
    } catch { setErr(true); }
  }, [query]);
  useEffect(() => { if (!initial) void load(); }, [initial, load]);

  if (err) return <div className="flex flex-col items-start gap-3"><p className="text-sm text-error-primary">Не удалось загрузить отчёт.</p><Button size="sm" color="secondary" onPress={() => void load()}>Повторить</Button></div>;
  if (!data) return <div className="flex justify-center py-10"><LoadingIndicator size="md" /></div>;
  const s = data.summary, m = data.money, agentRole = data.role === "agent";
  return (
    <div className="flex flex-col gap-6" data-testid="usage-partner">
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-lg font-semibold text-primary md:text-display-xs">Использование</h1>
          <p className="text-sm text-tertiary">{agentRole ? "Ваши задания" : "Задания вашей компании"} с {day(data.window.from)} по {day(data.window.to)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {PERIODS.map(([t, n]) => (
            <button key={n} type="button" aria-pressed={days === n} onClick={() => setDays(n)}
              className={`rounded-full border px-3 py-1.5 text-sm ${days === n ? "border-brand bg-brand-primary text-brand-secondary" : "border-secondary text-secondary"}`}>{t}</button>
          ))}
          {data.agentOptions.length > 0 ? (
            <select aria-label="Сотрудник" value={agent} onChange={(e) => setAgent(e.target.value)} className="rounded-lg border border-secondary bg-primary px-2.5 py-1.5 text-sm text-primary">
              <option value="">Все сотрудники</option>
              {data.agentOptions.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
            </select>
          ) : null}
          <Button size="sm" color="secondary" href={`/api/usage/partner?${query()}&format=csv`}>Скачать таблицу</Button>
        </div>
      </div>

      {s.fewData ? <p role="status" className="rounded-lg bg-secondary px-3 py-2 text-sm text-tertiary">Пока мало данных: меньше 30 заданий или визитов — проценты могут сильно прыгать.</p> : null}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 md:gap-3">
        <Card title="Создано заданий" value={s.created} note={`готово ${s.done}${s.failed ? `, ошибок ${s.failed}` : ""}`} />
        <Card title="Ссылок опубликовано" value={s.published} note={`доля от готовых: ${pct(s.efficiency.published)}`} />
        <Card title="Визитов покупателей" value={s.visits} note={`повторных ${s.repeatVisits} · середина ${sec(s.medianActiveSec)}`} />
        <Card title="Переходов в магазин" value={s.withShop} note={`заданий с переходом · от опубликованных ${pct(s.efficiency.shop)}`} />
      </div>

      <Section title="Лимит">
        <div className="rounded-xl border border-secondary bg-primary p-3 text-sm text-secondary md:p-4">
          {agentRole
            ? <p className="text-md font-semibold text-primary">{m.available ? "Лимит доступен" : "Лимит исчерпан"}</p>
            : <p><span className="text-md font-semibold text-primary">Осталось {m.remaining}</span> планировок</p>}
          <p className="mt-1 text-tertiary">за период: взято в работу {m.reserved} · списано {m.used} · возвращено {m.refunded}{m.open ? ` · сейчас в работе ${m.open}` : ""}</p>
        </div>
      </Section>

      <Section title="За 14 дней"><Days days={data.days} /></Section>

      <Section title="Что дальше со ссылкой">
        <div className="grid grid-cols-1 gap-2 md:grid-cols-3 md:gap-3">
          <Card title="Готовых → опубликовано" value={pct(s.efficiency.published)} />
          <Card title="Опубликованных → покупатель открыл" value={pct(s.efficiency.visited)} />
          <Card title="Опубликованных → был переход в магазин" value={pct(s.efficiency.shop)} />
        </div>
      </Section>

      {data.agents.length > 0 ? (
        <Section title="По сотрудникам">
          <div className="hidden overflow-hidden rounded-xl border border-secondary md:block">
            <table className="w-full text-sm">
              <thead className="bg-secondary text-left text-xs text-tertiary"><tr>{["Сотрудник", "Создано", "Готово", "Ошибки", "Возвраты", "Опубликовано"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{data.agents.map((a) => (
                <tr key={a.staffId ?? "none"} className="border-t border-secondary text-primary"><td className="px-3 py-2">{a.label}</td><td className="px-3 py-2">{a.created}</td><td className="px-3 py-2">{a.done}</td><td className="px-3 py-2">{a.failed}</td><td className="px-3 py-2">{a.refunded}</td><td className="px-3 py-2">{a.published}</td></tr>
              ))}</tbody>
            </table>
          </div>
          <ul className="m-0 flex list-none flex-col gap-2 p-0 md:hidden">
            {data.agents.map((a) => (
              <li key={a.staffId ?? "none"} className="list-none rounded-xl border border-secondary bg-primary p-3 text-sm">
                <p className="font-semibold text-primary">{a.label}</p>
                <p className="mt-1 text-tertiary">создано {a.created} · готово {a.done}{a.failed ? ` · ошибок ${a.failed}` : ""}{a.refunded ? ` · возвратов ${a.refunded}` : ""} · опубликовано {a.published}</p>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {data.jobs ? (
        <Section title="Задания">
          {data.jobs.length === 0 ? <p className="text-sm text-tertiary">За этот период заданий нет.</p> : (
            <>
              <div className="hidden overflow-hidden rounded-xl border border-secondary md:block">
                <table className="w-full text-sm">
                  <thead className="bg-secondary text-left text-xs text-tertiary"><tr>{["Создано", "Автор", "Канал", "Статус", "Ссылка", "Визитов", "В магазин"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
                  <tbody>{data.jobs.map((j) => (
                    <tr key={j.id} className="border-t border-secondary text-primary">
                      <td className="px-3 py-2 whitespace-nowrap">{when(j.createdAt)}</td><td className="px-3 py-2">{j.agent}</td><td className="px-3 py-2">{j.channel}</td><td className="px-3 py-2">{STATUS[j.status] ?? j.status}</td>
                      <td className="px-3 py-2">{j.link ? <a className="text-brand-secondary underline" href={j.link} target="_blank" rel="noreferrer">до {j.expiresAt ? day(j.expiresAt.slice(0, 10)) : "—"}</a> : "—"}</td>
                      <td className="px-3 py-2">{j.visits}</td><td className="px-3 py-2">{j.shop}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <ul className="m-0 flex list-none flex-col gap-2 p-0 md:hidden">
                {data.jobs.map((j) => (
                  <li key={j.id} className="list-none rounded-xl border border-secondary bg-primary p-3 text-sm">
                    <div className="flex items-baseline justify-between gap-2"><p className="font-semibold text-primary">{STATUS[j.status] ?? j.status}</p><p className="text-xs text-tertiary">{when(j.createdAt)}</p></div>
                    <p className="mt-1 text-tertiary">{j.agent} · {j.channel}</p>
                    <p className="mt-1 text-tertiary">визитов {j.visits} · в магазин {j.shop}{j.link ? <> · <a className="text-brand-secondary underline" href={j.link} target="_blank" rel="noreferrer">открыть ссылку</a></> : null}</p>
                  </li>
                ))}
              </ul>
              {data.jobsMore ? <p className="text-xs text-tertiary">Показаны последние {data.jobs.length}, ещё {data.jobsMore} — в таблице («Скачать таблицу»).</p> : null}
            </>
          )}
        </Section>
      ) : null}

      {data.products.length > 0 ? (
        <Section title="Товары, которые смотрели">
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {data.products.map((p) => (
              <li key={p.itemId} className="flex list-none flex-wrap items-baseline justify-between gap-x-4 gap-y-1 rounded-xl border border-secondary bg-primary p-3 text-sm">
                <span className="font-medium text-primary">{p.itemId}</span>
                <span className="text-tertiary">открыли {p.opens} · переходов в магазин {p.clicks}{p.replaces ? ` · замен ${p.replaces}` : ""}{p.hosts.length ? ` · ${p.hosts.join(", ")}` : ""}</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <p className="text-xs text-tertiary">{data.caption}</p>
    </div>
  );
}
