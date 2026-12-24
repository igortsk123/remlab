"use client";

// «Лимит» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 4, 4а, 4б, 4г, 4д): сколько осталось в пакете, цвет полосы, расход за 14 дней, цены пакетов.
// Состояния: загрузка, ошибка с «Повторить», обычный / «мало» (≤ 15 %) / «лимит истёк». «Пополнить пакет» — окно заявки; после отправки — строка «Заявка … ждём подтверждения».

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { num } from "@/lib/admin/partners-view";
import { PACK_NAME, barHeights, currentTier, plan, shortDate, tiers, total14, usedLabel, usedPercent, type LimitData, type LimitState } from "@/lib/lk/limit-view";
import { TopupDialog, type SentRequest } from "@/components/lk/TopupDialog";

const FILL: Record<LimitState, string> = { active: "bg-brand-solid", low: "bg-[var(--color-bg-warning-solid)]", exhausted: "bg-error-solid" };

function Bar({ state, remaining, size }: { state: LimitState; remaining: number; size: number }) {
  const used = usedPercent(remaining, size);
  return (
    <div role="progressbar" aria-label="Израсходовано из пакета" aria-valuemin={0} aria-valuemax={100} aria-valuenow={used} className="h-2.5 w-full overflow-hidden rounded-full bg-quaternary">
      <div className={`h-full rounded-full ${FILL[state]}`} style={{ width: `${used}%` }} />
    </div>
  );
}

function Banner({ d, onTopup }: { d: LimitData; onTopup: () => void }) {
  if (d.state === "active") return null;
  const out = d.state === "exhausted";
  const tone = out ? "border-error_subtle bg-error-primary text-error-primary" : "border-[var(--color-yellow-300)] bg-[var(--color-bg-warning-primary)] text-warning-primary";
  return (
    <div role={out ? "alert" : "status"} className={`flex flex-col gap-3 rounded-xl border p-4 md:flex-row md:items-center md:gap-4 ${tone}`}>
      <AlertTriangle aria-hidden className="size-5 shrink-0" />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold">{out ? "Лимит истёк" : "Пакет почти закончился"}</p>
        <p className="mt-0.5">
          {out
            ? `Пакет «${PACK_NAME[d.pack]}» (${plan(d.size)}) закончился: новые планировки не принимаются, принятые обрабатываются. Чтобы продолжить, пополните пакет.`
            : `Осталось ${num(d.remaining)} из ${num(d.size)}. ${d.mailSent ? "Мы написали вам на почту. " : ""}Чтобы приём не остановился, пополните пакет.`}
        </p>
      </div>
      <Button size="sm" color="primary" onPress={onTopup} className="w-full md:w-auto">
        Пополнить пакет
      </Button>
    </div>
  );
}

function Legend() {
  const rows: { color: string; title: string; text: string }[] = [
    { color: "bg-brand-solid", title: "Норма", text: "пакет расходуется спокойно" },
    { color: "bg-[var(--color-bg-warning-solid)]", title: "Мало", text: "осталось 15 % и меньше, мы пишем письмо на почту" },
    { color: "bg-error-solid", title: "Пакет кончился", text: "новые планировки не принимаются" },
  ];
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Когда пакет заканчивается</div>
      <p className="text-sm text-tertiary">Цвет полосы выше подскажет, сколько осталось.</p>
      <ul className="flex flex-col gap-3">
        {rows.map((r) => (
          <li key={r.title} className="flex items-start gap-3 text-sm text-secondary">
            <span aria-hidden className={`mt-1.5 h-2 w-9 shrink-0 rounded-full ${r.color}`} />
            <span>
              <b className="font-semibold text-primary">{r.title}</b> — {r.text}
            </span>
          </li>
        ))}
      </ul>
      <p className="note flex items-start gap-3">
        <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>Покупатели на вашем сайте, когда пакет закончится, увидят: «Сейчас не получится сделать 3D-тур».</span>
      </p>
    </div>
  );
}

function Days({ d }: { d: LimitData }) {
  const h = barHeights(d.days);
  const last = d.days.length - 1;
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Последние 14 дней · всего {num(total14(d.days))}</div>
      <p className="text-sm text-tertiary">Сколько планировок вы отправляли в день.</p>
      <div className="mt-auto flex h-24 items-end gap-1.5 md:gap-2" role="img" aria-label={`Планировок по дням за 14 дней: ${d.days.map((x) => x.n).join(", ")}`}>
        {d.days.map((x, i) => (
          <div key={x.day} className="flex h-full min-w-0 flex-1 items-end">
            <div className={`w-full rounded-full ${i === last ? "bg-brand-solid" : "bg-quaternary"}`} style={{ height: x.n > 0 ? `${Math.max(14, Math.round(h[i]! * 100))}%` : "4px" }} />
          </div>
        ))}
      </div>
      <div className="flex justify-between text-xs text-tertiary">
        <span>{shortDate(`${d.days[0]!.day}T12:00:00Z`)}</span>
        <span>Сегодня · {num(d.days[last]!.n)}</span>
      </div>
    </div>
  );
}

function Prices({ d, onPick }: { d: LimitData; onPick: (qty: number) => void }) {
  const all = tiers();
  const cur = currentTier(d.size);
  return (
    <div className="card flex flex-col gap-4">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пополнить пакет</div>
      <p className="text-sm text-tertiary">
        Пакеты оплачиваются заранее. Цена зависит от объёма. Нажмите на ступень — откроется заявка на пополнение. Ваш размер сейчас — «{all[cur]!.label}».
      </p>
      <div className="grid grid-cols-3 gap-3 md:grid-cols-9">
        {all.map((t, i) => (
          <button
            key={t.from}
            type="button"
            aria-pressed={i === cur}
            onClick={() => onPick(t.qty)}
            className={`flex min-h-16 cursor-pointer flex-col items-start justify-center rounded-lg border px-3 py-2 text-left outline-focus-ring focus-visible:outline-2 ${
              i === cur ? "border-brand bg-primary ring-1 ring-brand" : "border-secondary bg-secondary hover:bg-primary_hover"
            }`}
          >
            <span className="text-xs text-tertiary">{t.label}</span>
            <span className="whitespace-nowrap text-md font-semibold text-primary">{t.rub}&nbsp;₽<span className="text-xs font-normal text-tertiary">/шт.</span></span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function LimitView() {
  const [d, setD] = useState<LimitData | null>(null);
  const [failed, setFailed] = useState(false);
  const [dialog, setDialog] = useState<number | null>(null);
  const load = useCallback(async () => {
    setFailed(false);
    try {
      const r = await fetch("/api/lk/limit", { cache: "no-store" });
      if (r.status === 401) {
        window.location.href = "/lk/vhod";
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      setD((await r.json()) as LimitData);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const header = (onTopup?: () => void) => (
    <div className="flex flex-col gap-3 border-b border-secondary pb-5 md:flex-row md:items-start md:justify-between">
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Лимит</div>
        <p className="mt-1 text-sm text-tertiary">Пакет планировок: сколько осталось</p>
      </div>
      {onTopup && (
        <Button size="md" color="primary" onPress={onTopup} className="hidden md:inline-flex">
          Пополнить пакет
        </Button>
      )}
    </div>
  );

  if (failed && d === null) {
    return (
      <div className="flex flex-col gap-6">
        {header()}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить лимит</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load()}>
            Повторить
          </Button>
        </div>
      </div>
    );
  }
  if (d === null) {
    return (
      <div className="flex flex-col gap-6">
        {header()}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем лимит…" />
        </div>
      </div>
    );
  }

  const open = () => setDialog(tiers()[Math.min(currentTier(d.size) + 1, tiers().length - 1)]!.qty);
  const sent = (r: SentRequest) => {
    setDialog(null);
    setD({ ...d, request: { qty: r.qty, sum: r.sum, at: new Date().toISOString() } });
    void load();
  };
  const empty = d.size === 0;

  return (
    <div className="flex flex-col gap-6">
      {header(open)}
      <Banner d={d} onTopup={open} />

      <section className="card flex flex-col gap-4" aria-label="Пакет">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пакет «{PACK_NAME[d.pack]}»</div>
          <p className="mt-1 text-sm text-tertiary">
            Размер пакета задаёт администратор RemLab. Каждая отправленная планировка уменьшает остаток.{" "}
            {d.lowMail ? `Письмо придёт, когда останется ${plan(d.lowAt)} (порог 15 %).` : "Письмо о малом остатке выключено."}
          </p>
        </div>
        {empty ? (
          <p className="note">Пакет ещё не выдан. Нажмите «Пополнить пакет» — отправим заявку администратору.</p>
        ) : (
          <>
            <div className="flex flex-col gap-1 text-sm sm:flex-row sm:items-baseline sm:justify-between sm:gap-3">
              <span className="whitespace-nowrap text-md font-semibold text-primary">Осталось {num(d.remaining)} из {num(d.size)}</span>
              <span className="text-tertiary">{usedLabel(d.remaining, d.size, d.state)}</span>
            </div>
            <Bar state={d.state} remaining={d.remaining} size={d.size} />
            <p className="text-xs text-tertiary">
              {d.issuedAt ? `Пакет выдан ${shortDate(d.issuedAt)} · ` : ""}
              {d.pack === "test" ? "тестовый" : "платный"}, {plan(d.size)}
              {d.remaining <= 0 ? " · использован полностью" : ""}
            </p>
          </>
        )}
        {d.request && (
          <p className="note" role="status">
            Заявка на {plan(d.request.qty)} ({num(d.request.sum)}&nbsp;₽) отправлена {shortDate(d.request.at)} — ждём подтверждения.
          </p>
        )}
      </section>

      <div className="grid gap-6 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:items-stretch">
        <Legend />
        <Days d={d} />
      </div>

      <Prices d={d} onPick={setDialog} />

      <Button size="md" color="primary" onPress={open} className="w-full md:hidden">
        Пополнить пакет
      </Button>

      <TopupDialog open={dialog !== null} initialQty={dialog ?? 250} onClose={() => setDialog(null)} onSent={sent} />
    </div>
  );
}
