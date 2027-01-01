"use client";

// «Админ → карточка загрузки» (макет T-20261223-lk-dizajn, кадры 6 и 6б): ссылки (ключ агента — только по кнопке «Показать»), откуда и когда загружено,
// подтверждение, путь задания, журнал просмотров этой загрузки. Состояния: первая загрузка, ошибка с «Повторить», «нет такой загрузки», карточка.
// Кнопки «Показать» и «Копировать» пишут себя в журнал просмотров (сервер: показ; браузер сообщает о копировании и открытии).

import { useCallback, useEffect, useState } from "react";
import { ChevronLeft } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { ACT_COLOR, STATUS_COLOR, Pill, dash } from "@/components/lk/upload-bits";
import { ACTIVATION_LABEL, BUYER_NOT_ACTIVE, FREE_PROBE, STATUS_LABEL, fmtDateTime, ORIGIN_LABEL } from "@/lib/admin/uploads-view";
import { VIEW_LABEL, daysLeftLabel, fmtDate, type CardData, type ClientEvent } from "@/lib/admin/card-view";
import { UploadResult } from "@/components/lk/UploadResult";
import { cardResult } from "@/lib/admin/card-result";

const MASK = "••••••••••••";
const bare = (url: string): string => url.replace(/^https?:\/\//, "");

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5 text-sm">
      <dt className="text-tertiary">{label}</dt>
      <dd className="min-w-0 break-words text-right font-medium text-primary">{children}</dd>
    </div>
  );
}

function Section({ title, children, place = "" }: { title: string; children: React.ReactNode; place?: string }) {
  return (
    <section className={`card flex min-w-0 flex-col gap-3 ${place}`}>
      <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{title}</div>
      {children}
    </section>
  );
}

function LinkBox({ label, value, children }: { label: string; value: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-lg bg-secondary px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="text-xs font-medium text-tertiary">{label}</p>
        <p className="break-all font-mono text-sm text-primary">{value}</p>
      </div>
      {children && <div className="flex shrink-0 gap-2">{children}</div>}
    </div>
  );
}

export function UploadCard({ id, backHref = "/admin/uploads" }: { id: string; backHref?: string }) {
  const [card, setCard] = useState<CardData | null>(null);
  const [state, setState] = useState<"load" | "error" | "none" | "ok">("load");
  const [agentUrl, setAgentUrl] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { copy, copied, manual, closeManual } = useCopyText();   // «Скопировано ✓» две секунды на кнопке; не вышло — ссылка в выделенном поле (общее копирование, Z177-n81)

  const load = useCallback(async () => {
    setState("load");
    try {
      const r = await fetch(`/api/admin/uploads/${encodeURIComponent(id)}`, { cache: "no-store" });
      if (r.status === 404) return setState("none");
      if (!r.ok) throw new Error(String(r.status));
      setCard((await r.json()) as CardData);
      setState("ok");
    } catch {
      setState("error");
    }
  }, [id]);
  useEffect(() => {
    void load();
  }, [load]);

  const note = (action: ClientEvent) => {
    void fetch(`/api/admin/uploads/${encodeURIComponent(id)}/event`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }) })
      .then(() => load())
      .catch(() => undefined);
  };

  const mark = async (test: boolean) => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await fetch(`/api/admin/uploads/${encodeURIComponent(id)}/test`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ test }), cache: "no-store" });
      if (r.ok) await load();
      else setMsg("Не получилось поменять метку. Попробуйте ещё раз.");
    } catch {
      setMsg("Не получилось поменять метку. Попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  };

  const show = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await fetch(`/api/admin/uploads/${encodeURIComponent(id)}/link`, { method: "POST", cache: "no-store" });
      const j = (await r.json().catch(() => ({}))) as { agentUrl?: string; error?: string };
      if (r.ok && j.agentUrl) {
        setAgentUrl(j.agentUrl);
        await load();
      } else {
        setMsg(
          j.error === "not_saved" ? "Ссылка агента не сохранялась." : j.error === "gone" ? "Срок тура вышел — ссылки больше нет." : j.error === "no_secret" ? "Показать ссылку сейчас нельзя: на нашей стороне не включена защита ссылок. Напишите нам." : "Не получилось показать ссылку. Попробуйте ещё раз.",
        );
      }
    } catch {
      setMsg("Не получилось показать ссылку. Попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  };

  // Успех — на самой кнопке («Скопировано ✓» две секунды): плашка над карточками далеко от кнопки и на телефоне вне экрана; не вышло — поле со ссылкой под кнопками.
  const copyAgent = async () => {
    if (!agentUrl) return;
    if (await copy(agentUrl, "agent")) setMsg(null);
    note("copy_agent");
  };
  const copyBuyer = async () => {
    if (!card?.buyerUrl) return;
    if (await copy(card.buyerUrl, "buyer")) setMsg(null);
    note("copy_buyer");
  };

  // Блок «Результат» (№485): адрес тура — та же ссылка покупателя, в журнале просмотров это «скопировал ссылку покупателя». Адрес даёт сам блок (кнопка есть только при нём).
  const copyTour = async (tourUrl: string) => {
    if (await copy(tourUrl, "tour")) setMsg(null);
    note("copy_buyer");
  };

  const back = (
    <Button size="sm" color="link-color" iconLeading={ChevronLeft} href={backHref}>
      Все загрузки
    </Button>
  );

  if (state === "load" && !card) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Открываем карточку…" /></div>
      </div>
    );
  }
  if (state === "none") {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <div className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Такой загрузки нет</p>
          <p className="text-sm text-tertiary">Возможно, номер набран с ошибкой. Вернитесь к списку и найдите её по номеру или IP.</p>
        </div>
      </div>
    );
  }
  if (state === "error" && !card) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось открыть карточку</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (!card) return null;

  const c = card;
  const sub = [fmtDateTime(c.createdAt), c.partnerRef ? `объявление ${c.partnerRef}` : null].filter(Boolean).join(" · ");
  const left = daysLeftLabel(c.daysLeft);
  const buyerShown = c.buyerUrl ? bare(c.buyerUrl) : null;
  const agentMasked = c.agentLink === "saved" ? `${bare(c.origin)}/try/${c.id}?k=${MASK}` : null;

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-1 border-b border-secondary pb-5">
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Загрузка {c.short}</div>
        <p className="text-sm text-tertiary">{sub}</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <Pill color={STATUS_COLOR[c.status]}>{STATUS_LABEL[c.status]}</Pill>
        <Pill color={ACT_COLOR[c.activation]}>{ACTIVATION_LABEL[c.activation]}</Pill>
        {c.isTest && <Pill color="gray">тест</Pill>}
      </div>

      {state === "error" && (
        <p role="alert" className="note">
          Не удалось обновить карточку. <Button size="sm" color="link-color" onPress={() => void load()}>Повторить</Button>
        </p>
      )}
      {msg && <p role="status" className="note">{msg}</p>}

      {/* План Астры №485: автор, состояние и доступный результат — сверху, из настоящих данных карточки. */}
      <UploadResult r={cardResult(c)} copied={copied === "tour"} onCopy={(u) => void copyTour(u)} onOpen={() => note("open_buyer")} />

      {/* Карточки одного ряда — одной высоты (владелец, TG 5181): на ПК пять карточек стоят рядами по две, на телефоне — одним столбцом. */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="contents">
          <Section title="Ссылки" place="lg:col-start-1 lg:row-start-1">
            {c.agentLink === "saved" && (
              <>
                <LinkBox label="Ссылка агента (можно править тур)" value={agentUrl ? bare(agentUrl) : agentMasked}>
                  {agentUrl ? (
                    <>
                      <Button size="sm" color="secondary" onPress={() => void copyAgent()}>{copied === "agent" ? "Скопировано ✓" : "Копировать"}</Button>
                      <Button size="sm" color="secondary" onPress={() => setAgentUrl(null)}>Скрыть</Button>
                    </>
                  ) : c.keysReadable ? (
                    <Button size="sm" color="secondary" isLoading={busy} onPress={() => void show()}>Показать</Button>
                  ) : null}
                </LinkBox>
                <p className="text-xs text-tertiary">
                  {c.keysReadable ? "Показ ссылки запишется в журнал просмотров." : "Показать ссылку сейчас нельзя: на нашей стороне не включена защита ссылок. Напишите нам."}
                </p>
              </>
            )}
            {c.agentLink === "not_saved" && (
              <LinkBox label="Ссылка агента (можно править тур)" value="Не сохранялась — задание создано до 23 дек" />
            )}
            {c.agentLink === "open" && <LinkBox label="Ссылка агента" value="Нет — у этого задания ключа правки нет, тур открыт по номеру" />}
            {c.agentLink === "gone" && <LinkBox label="Ссылка агента" value="Срок тура вышел — ссылки больше нет" />}
            {c.buyerUrl && buyerShown && (
              <LinkBox label="Ссылка покупателя" value={buyerShown}>
                <Button size="sm" color="secondary" href={c.buyerUrl} target="_blank" rel="noopener noreferrer" onPress={() => note("open_buyer")}>Открыть</Button>
                <Button size="sm" color="secondary" onPress={() => void copyBuyer()}>{copied === "buyer" ? "Скопировано ✓" : "Копировать"}</Button>
              </LinkBox>
            )}
            {manual && <ManualCopyField text={manual.text} label={manual.key === "agent" ? "Ссылка агента" : manual.key === "tour" ? "Адрес тура" : "Ссылка покупателя"} onClose={closeManual} />}
            {c.buyerUrl && c.activation === "no" && (
              <p role="status" className="note">{BUYER_NOT_ACTIVE}</p>
            )}
          </Section>

          <Section title="Загрузка" place="lg:col-start-1 lg:row-start-2">
            <dl className="divide-y divide-secondary">
              <Row label="Дата и время">{fmtDateTime(c.createdAt)}</Row>
              <Row label="Партнёр">{c.partnerName ?? FREE_PROBE}</Row>
              <Row label="Автор">{c.author ?? "—"}</Row>
              <Row label="Откуда">{c.channel ? ORIGIN_LABEL[c.channel] : "—"}</Row>
              {c.keyId && <Row label="ID ключа"><span className="font-mono">{c.keyId}</span></Row>}
              <Row label="Метка «тест»">
                {c.isTest ? "Есть" : "Нет"}
                {c.testAuto ? " · стоит сама (тестовый партнёр или номер объявления)" : (
                  <Button size="sm" color="link-color" className="ml-2 max-w-full whitespace-normal text-right" isDisabled={busy} onPress={() => void mark(!c.isTest)} data-testid="card-test-mark">
                    {c.isTest ? "Снять метку" : "Это наша проверка — пометить «тест»"}
                  </Button>
                )}
              </Row>
              {c.partnerRef && <Row label="Объявление">{c.partnerRef}</Row>}
              <Row label="Адрес в интернете (загрузка)">{dash(c.uploadIp)}</Row>
              <Row label="Браузер">{dash(c.browser)}</Row>
              <Row label="Тур действует до">{c.expiresAt ? `${fmtDate(c.expiresAt)}${left ? ` · ${left}` : ""}` : "—"}</Row>
              <Row label="Адрес и браузер хранятся до">{c.accessUntil ? fmtDate(c.accessUntil) : "—"}</Row>
            </dl>
          </Section>

          <Section title="Подтверждение" place="lg:col-start-1 lg:row-start-3">
            <dl className="divide-y divide-secondary">
              <Row label="Активирована">{c.activation === "yes" ? "Да" : c.activation === "open" ? "Не требуется" : "Нет"}</Row>
              <Row label="Когда">{c.activation === "yes" && c.confirmAt ? fmtDateTime(c.confirmAt) : "—"}</Row>
              <Row label="С какого устройства подтвердили (адрес в интернете)">{dash(c.confirmIp)}</Row>
              <Row label="Браузер">{dash(c.confirmBrowser)}</Row>
            </dl>
          </Section>
        </div>

        <div className="contents">
          <Section title="Путь задания" place="lg:col-start-2 lg:row-start-1">
            <ol className="flex flex-col gap-3">
              {c.steps.map((s) => (
                <li key={s.label} className="flex items-center gap-3 text-sm text-primary">
                  <span aria-hidden className={`size-2.5 shrink-0 rounded-full ${s.tone === "ok" ? "bg-success-solid" : s.tone === "bad" ? "bg-error-solid" : "bg-quaternary"}`} />
                  <span>{s.label} · {new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit" }).format(new Date(s.at))}</span>
                </li>
              ))}
            </ol>
          </Section>

          <Section title="Журнал просмотров" place="lg:col-start-2 lg:row-start-2">
            <p className="text-sm text-tertiary">Кто и когда смотрел ссылки и ключи этой загрузки.</p>
            {c.views.length === 0 ? (
              <p className="text-sm text-tertiary">Записей пока нет.</p>
            ) : (
              <ul className="flex flex-col gap-3">
                {c.views.slice(0, 8).map((v, i) => (
                  <li key={`${v.at}-${i}`} className="flex flex-col">
                    <span className="text-sm font-semibold text-primary">Владелец · {VIEW_LABEL[v.action].charAt(0).toLowerCase() + VIEW_LABEL[v.action].slice(1)}</span>
                    <span className="text-xs text-tertiary">{fmtDateTime(v.at)}</span>
                  </li>
                ))}
              </ul>
            )}
            <Button size="sm" color="link-color" href={`/admin/journal?q=${encodeURIComponent(c.short)}`}>Весь журнал</Button>
          </Section>
        </div>
      </div>
    </div>
  );
}
