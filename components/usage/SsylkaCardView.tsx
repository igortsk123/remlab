"use client";

// «Админ → Ссылки покупателей → карточка ссылки» (Z149 шаг 5, макет состояния 11–14). Свойства строками; визиты лентой, новые сверху — ТОЛЬКО если сервер их отдал (владелец).
// Сотруднику Админа ручка присылает `visitsHidden: true` — вместо ленты строка «Подробную историю визитов видит только владелец». IP покупателя нигде нет.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import type { LinkCard } from "@/lib/usage/admin-report";
import { eventLine, fmtDayTime, fmtNum, visitHead } from "@/lib/usage/admin-view";
import { Empty } from "@/components/usage/SsylkiView";

const LIST = "/admin/ssylki-pokupatelej";
const plural = (n: number): string => (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? "раза" : "раз");
const STATUS: Record<string, string> = { published: "опубликована", revoked: "снята", expired: "срок вышел" };

export function Back() {
  return <Button className="min-h-11 self-start" size="md" color="link-color" href={LIST}>← Ссылки покупателей</Button>;
}

export function Props({ c }: { c: LinkCard }) {
  const revoked = c.status === "revoked" || c.revokedAt !== null;
  const rows: [string, string][] = [
    ["Опубликована", c.publishedAt ? fmtDayTime(c.publishedAt) : "—"],
    revoked ? ["Снята", `${c.revokedAt ? fmtDayTime(c.revokedAt) : "—"} — покупатель по ссылке больше не попадает`] : ["Действует до", c.expiresAt ? fmtDayTime(c.expiresAt) : "—"],
    ["Ссылку копировали", c.copiedTotal === 0 ? "нет" : `${c.copiedTotal} ${plural(c.copiedTotal)}${c.copiedAt[0] ? ` · последний ${fmtDayTime(c.copiedAt[0])}` : ""}`],
    ["Визитов", String(c.visitsTotal)],
  ];
  return (
    <div className="card flex flex-col gap-4">
      <dl className="grid grid-cols-1 md:grid-cols-[12.5rem_minmax(0,1fr)]">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="pb-0 pt-2.5 text-sm text-tertiary md:border-b md:border-secondary md:py-2.5 md:text-md">{k}</dt>
            <dd className="pb-2.5 pt-0.5 tabular-nums md:border-b md:border-secondary md:py-2.5">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-3 md:flex-row md:flex-wrap">
        <Button className="min-h-11" size="md" color="secondary" href={`/admin/uploads/${c.id}`}>Открыть загрузку</Button>
      </div>
    </div>
  );
}

export function Visits({ c }: { c: LinkCard }) {
  if (c.visitsHidden) {
    return (
      <div className="card flex flex-col gap-2">
        <h2 className="text-lg font-semibold text-primary">Визиты</h2>
        <p role="status" className="note">Подробную историю визитов — что смотрели, что меняли, когда копировали — видит только владелец. Число визитов выше — для всех.</p>
      </div>
    );
  }
  if (c.visits.length === 0) {
    return <div className="card flex flex-col gap-2"><h2 className="text-lg font-semibold text-primary">Визиты</h2><p className="text-sm text-tertiary">По ссылке ещё не заходили. Визит появится, как только покупатель откроет тур.</p></div>;
  }
  const list = [...c.visits].sort((a, b) => b.n - a.n);
  return (
    <div className="card flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold text-primary">Визиты</h2><span className="text-sm text-quaternary">новые сверху · {c.visitsMore > 0 ? `показаны ${fmtNum(list.length)} из ${fmtNum(c.visitsTotal)}` : `все ${fmtNum(c.visitsTotal)}`}</span></div>
      <div className="flex flex-col gap-3">
        {list.map((v) => (
          <div key={v.n} className="min-w-0 rounded-xl border border-secondary bg-white">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-secondary px-4 py-3">
              <b className="text-md">Визит {v.n}</b>
              {visitHead(v).map((h) => <span key={h} className="text-sm tabular-nums text-tertiary">{h}</span>)}
            </div>
            <ul className="flex flex-col px-3 py-2 md:px-4">
              {v.events.map((e, i) => {
                const l = eventLine(e);
                return (
                  <li key={i} className="grid grid-cols-[2.75rem_minmax(0,1fr)] gap-2.5 py-1.5 text-sm md:grid-cols-[3.25rem_minmax(0,1fr)] md:gap-3">
                    <span className="text-right tabular-nums text-quaternary">{l.time}</span>
                    <span>{l.what}{l.detail && <span className="text-tertiary"> {l.detail}</span>}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}

export function CardBody({ c }: { c: LinkCard }) {
  const revoked = c.status === "revoked" || c.revokedAt !== null;
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <div role="heading" aria-level={1} className="flex flex-wrap items-center gap-2 text-display-xs font-semibold text-primary">
            Ссылка <span className="font-mono">{c.id.slice(0, 8)}</span>
            <Badge type="pill-color" color={revoked ? "gray" : "success"} size="sm">{STATUS[revoked ? "revoked" : c.status] ?? (c.published ? "опубликована" : c.status)}</Badge>
            {c.test && <Badge type="modern" color="gray" size="sm">тест</Badge>}
          </div>
          <p className="text-sm text-tertiary">{c.partner.name ?? "—"} · {c.agent} · {c.channel}</p>
        </div>
      </div>
      <Props c={c} />
      <Visits c={c} />
    </>
  );
}

export function SsylkaCardView({ id }: { id: string }) {
  const [card, setCard] = useState<LinkCard | null>(null);
  const [state, setState] = useState<"load" | "ok" | "none" | "fail">("load");
  const seq = useRef(0);
  const load = useCallback(async () => {
    const my = ++seq.current;
    setState("load");
    try {
      const r = await fetch(`/api/usage/admin?job=${encodeURIComponent(id)}`, { cache: "no-store" });
      if (my !== seq.current) return;
      if (r.status === 404) return setState("none");
      if (!r.ok) throw new Error(String(r.status));
      setCard((await r.json()) as LinkCard);
      setState("ok");
    } catch {
      if (my === seq.current) setState("fail");
    }
  }, [id]);
  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <Back />
      {state === "load" && <div className="card flex justify-center py-14"><LoadingIndicator type="line-spinner" size="md" label="Загружаем ссылку…" /></div>}
      {state === "fail" && (
        <div role="alert" className="flex flex-wrap items-start gap-3 rounded-xl bg-error-primary p-4">
          <div className="flex flex-col gap-0.5"><span className="text-md font-bold text-error-primary">Не получилось загрузить</span><p className="text-sm text-primary">Данные не пропали — попробуйте ещё раз.</p></div>
          <Button className="min-h-11 w-full md:ml-auto md:w-auto" size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      )}
      {state === "none" && <Empty icon="?" title="Такой ссылки нет" text="Номер не найден: ссылку могли удалить вместе с загрузкой, или в адресе опечатка." action={<Button className="min-h-11" size="md" color="secondary" href={LIST}>К списку ссылок</Button>} />}
      {state === "ok" && card && <CardBody c={card} />}
    </div>
  );
}
