"use client";

// «Отчёт» кабинета партнёра (Z134, договор): сколько планировок списано за период по офисам и ключам — для сверки и акта. Период — даты по Москве, по умолчанию
// текущий месяц. Кнопка «Скачать для акта» отдаёт CSV (открывается в Excel). Считаются готовые планировки (списание) и продления тура — по одной планировке из пакета.

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { NO_OFFICE, keyTitle, periodLabel, validPeriod, defaultPeriod, type Report } from "@/lib/lk/otchet-view";

const query = (from: string, to: string): string => `from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`;

export function OtchetView() {
  const [{ from: f0, to: t0 }] = useState(() => defaultPeriod());
  const [from, setFrom] = useState(f0);
  const [to, setTo] = useState(t0);
  const [rep, setRep] = useState<Report | null>(null);
  const [state, setState] = useState<"load" | "fail" | "ok">("load");
  const period = validPeriod(from, to);

  const load = useCallback(async (a: string, b: string) => {
    setState("load");
    try {
      const r = await fetch(`/api/lk/otchet?${query(a, b)}`, { cache: "no-store" });
      if (r.status === 401) {
        window.location.assign("/lk/vhod");
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      setRep((await r.json()) as Report);
      setState("ok");
    } catch {
      setState("fail");
    }
  }, []);
  useEffect(() => {
    void load(f0, t0);
  }, [load, f0, t0]);

  return (
    <div className="flex flex-col gap-6">
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Отчёт для акта</div>

      <section aria-label="Период" className="card flex flex-col gap-4">
        <p className="max-w-[65ch] text-sm text-tertiary">Сколько планировок списано из пакета за период: готовые планировки и продления тура (каждое — одна планировка). Сутки — по Москве.</p>
        <form
          noValidate
          className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (period) void load(period.from, period.to);
          }}
        >
          <Input label="С" type="date" value={from} onChange={setFrom} />
          <Input label="По" type="date" value={to} onChange={setTo} />
          <Button type="submit" size="md" color="primary" isDisabled={!period} className="w-full sm:w-auto">Показать</Button>
        </form>
        {!period && <p role="alert" className="text-sm font-medium text-error-primary">Проверьте даты: «С» не позже «По», период — не больше года.</p>}
      </section>

      {state === "load" && <div className="flex justify-center py-12"><LoadingIndicator type="line-spinner" size="md" label="Считаем…" /></div>}
      {state === "fail" && (
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось посчитать</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load(from, to)}>Повторить</Button>
        </div>
      )}
      {state === "ok" && rep && (
        <section aria-label="Итоги" className="card flex flex-col gap-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{periodLabel(rep.from, rep.to)}</div>
              <p className="mt-0.5 text-sm text-tertiary">Планировок {rep.totalPlans}, продлений {rep.totalExtends}, списано из пакета {rep.totalPlans + rep.totalExtends}.</p>
            </div>
            <a href={`/api/lk/otchet?${query(rep.from, rep.to)}&format=csv`} download className="inline-flex min-h-11 items-center justify-center rounded-lg px-4 text-sm font-semibold text-brand-secondary ring-1 ring-inset ring-primary hover:bg-primary_hover">Скачать для акта</a>
          </div>
          {rep.rows.length === 0 ? (
            <div className="rounded-lg bg-secondary p-4">
              <p className="text-sm font-semibold text-primary">За этот период планировок нет</p>
              <p className="mt-0.5 text-sm text-tertiary">Выберите другие даты.</p>
            </div>
          ) : (
            <ul className="flex flex-col divide-y divide-secondary rounded-lg border border-secondary">
              {rep.rows.map((r, i) => (
                <li key={`${r.office}|${r.key}|${i}`} className="flex flex-col gap-1 p-4 sm:flex-row sm:items-center sm:gap-4">
                  <div className="min-w-0 flex-1">
                    <p className="break-words text-sm font-semibold text-primary">{r.office || NO_OFFICE}</p>
                    <p className="break-words text-sm text-tertiary">{keyTitle(r)}</p>
                  </div>
                  <p className="text-sm text-primary sm:w-72 sm:text-right">
                    Планировок <b className="font-semibold">{r.plans}</b>{r.extends > 0 && <> · продлений <b className="font-semibold">{r.extends}</b></>}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
