"use client";

// «Задания» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 2, 2а, 2б, 2в, 2г; правки владельца 2 и 3, TG 5225): таблица на ПК и карточки на телефоне,
// «Номер задания» (наш), «Ваш номер» (свой, правится здесь), «Тур действует до ДД.ММ.ГГГГ · осталось N дней», «Снять публикацию».
// Остановленный партнёр видит только «Смотреть/SVG/JSON» (без правок и продления). Состояния: загрузка, ошибка с «Повторить», заданий нет, ничего не найдено, список; при исчерпанном лимите — красная полоса с кнопкой «Пополнить».

import { FilterGroup } from "@/components/lk/FilterGroup";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Copy01, Plus, SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { ACT_BTN, ACT_LINK } from "@/components/lk/table-actions";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { PaginationPageDefault, PaginationPageMinimalCenter } from "@/components/application/pagination/pagination";
import { Table, TableCard } from "@/components/application/table/table";
import { ExtendDialog, LabelDialog, RevokeDialog } from "@/components/lk/PlanDialogs";
import { UploadPlanDialog, VectorDialog, type VectorTarget } from "@/components/lk/PlanUploadDialogs";
import { Pill, type Color } from "@/components/lk/upload-bits";
import { PlanProgress, type PlanPipeline } from "@/components/lk/PlanProgress";
import { num } from "@/lib/admin/partners-view";
import { NO_CONTRACT_TEXT } from "@/lib/lk/limit-view";
import type { Perm } from "@/lib/access/roles";
import type { PlanItem as PlanItemBase, PlansResult as PlansResultBase } from "@/lib/lk/plans";
import { DEFAULT_QUERY, FILTERS, FILTER_LABEL, STATUS_LABEL, authorText, bannerAction, canUploadHere, channelText, editorHref, fmtCreated, fmtDate, isFiltered, leftText, rowActions, showWho, toParams, wrapLong, type PlanStatus, type PlanWho, type PlansQuery } from "@/lib/lk/plans-view";

/** `pipeline` (1019) — ход задания: этап, журнал, мебель, тур, фото, комнаты, ссылки. Нет поля — строки хода у задания нет, остальное как прежде. */
type PlanItem = PlanItemBase & PlanWho & { pipeline?: PlanPipeline | null };
type PlansResult = Omit<PlansResultBase, "items"> & { items: PlanItem[] };

const COLOR: Record<PlanStatus, Color> = { done: "success", running: "warning", queued: "gray", failed: "error", cancelled: "gray", expired: "warning", revoked: "gray" };

function Tour({ p, wrap = false, left: alignLeft = false }: { p: PlanItem; wrap?: boolean; left?: boolean }) {
  if (!p.tourUntil) return <span className="text-tertiary">—</span>;
  const left = leftText(p.daysLeft) ?? (p.status === "expired" ? "срок вышел" : null);
  // Телефон (wrap): дата, под ней серым «осталось …», без точки; ПК: одна строка «дата · осталось …» (whitespace-nowrap).
  if (wrap) {
    return (
      <span className={`flex flex-col tabular-nums ${alignLeft ? "items-start" : "items-end"}`} title={left ?? undefined}>
        <span className="whitespace-nowrap text-primary">{fmtDate(p.tourUntil)}</span>
        {left && <span className="whitespace-nowrap font-normal text-tertiary">{left}</span>}
      </span>
    );
  }
  return (
    <span className="whitespace-nowrap tabular-nums text-primary" title={left ?? undefined}>
      {fmtDate(p.tourUntil)}
      {left && <span className="text-tertiary"> · {left}</span>}
    </span>
  );
}

/** Правило «что показать» — `bannerAction` (lib/lk/plans-view.ts): агенту без «Лимита» — просьба к администратору и без кнопки; без договора — кнопка неактивна, как на «Лимите». */
export function Banner({ perms, needContract }: { perms: readonly Perm[]; needContract: boolean }) {
  const action = bannerAction(perms, needContract);
  return (
    <div role="alert" data-testid="lk-plans-banner" data-action={action} className="flex flex-col gap-3 rounded-xl border border-error_subtle bg-error-primary p-4 text-primary md:flex-row md:items-center md:gap-4">
      <AlertTriangle aria-hidden className="size-5 shrink-0 text-error-primary" />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold">Пакет закончился</p>
        <p className="mt-0.5">
          {action === "ask-admin"
            ? "Новые планировки не принимаются, принятые обрабатываются. Попросите администратора компании пополнить пакет."
            : "Новые планировки не принимаются, принятые обрабатываются. Чтобы продолжить, пополните пакет."}
        </p>
        {action === "topup-blocked" && <p className="mt-0.5 text-tertiary" data-testid="lk-nuzhen-dogovor">{NO_CONTRACT_TEXT.ru}</p>}
      </div>
      {action === "topup" && <Button size="sm" color="primary" href="/lk/limit" className="w-full md:w-auto">Пополнить пакет</Button>}
      {action === "topup-blocked" && <Button size="sm" color="primary" isDisabled className="w-full md:w-auto">Пополнить пакет</Button>}
    </div>
  );
}

export function PlansView({ perms }: { perms: readonly Perm[] }) {
  const [query, setQuery] = useState<PlansQuery>(DEFAULT_QUERY);
  const [text, setText] = useState("");
  const [data, setData] = useState<PlansResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [revoke, setRevoke] = useState<PlanItem | null>(null);
  const [rename, setRename] = useState<PlanItem | null>(null);
  const [extend, setExtend] = useState<PlanItem | null>(null);
  const [upload, setUpload] = useState(false);
  const [vector, setVector] = useState<VectorTarget | null>(null);
  const { copy, copied: copiedId, manual, closeManual } = useCopyText();   // «Скопировано ✓» на кнопке 2 с; не вышло — ссылка в выделенном поле (Z177-n81)
  const seq = useRef(0);
  const who = showWho(perms);
  // «сейчас» для задержки этапа (1019): раз в минуту, чтобы «Задерживается: уже N мин» шло вместе со временем
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(t);
  }, []);

  const load = useCallback(async (q: PlansQuery) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(`/api/lk/plans?${toParams(q)}`, { cache: "no-store" });
      if (r.status === 401) {
        window.location.assign("/lk/vhod");
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as PlansResult;
      if (my !== seq.current) return;
      setData(d);
      if (d.page !== q.page) setQuery((p) => ({ ...p, page: d.page }));
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load(query);
  }, [load, query]);

  // Поиск — после паузы в наборе, чтобы не слать запрос на каждую букву.
  useEffect(() => {
    const t = setTimeout(() => setQuery((p) => (p.q === text.trim() ? p : { ...p, q: text.trim(), page: 1 })), 350);
    return () => clearTimeout(t);
  }, [text]);

  const set = (patch: Partial<PlansQuery>) => setQuery((p) => ({ ...p, ...patch, page: 1 }));
  const reset = () => {
    setText("");
    setQuery(DEFAULT_QUERY);
  };

  const title = (
    <div>
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Задания</div>
      <p className="mt-1 text-sm text-tertiary">Планировки, которые вы отправили, и срок действия их тура</p>
    </div>
  );
  const header = title;
  // «Загрузить планировку» (макет r7 № 1): над списком, на телефоне во всю ширину; пока список не загрузился, кнопки нет
  const headerUp = (
    <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
      {title}
      {data && canUploadHere(perms, data.readOnly) && <Button size="md" color="primary" iconLeading={Plus} className="w-full md:w-auto" onPress={() => setUpload(true)}>Загрузить планировку</Button>}
    </div>
  );
  // Скопировать ссылку покупателя: успех — на самой кнопке («Скопировано» две секунды), отказ — плашкой над списком
  const copyBuyer = async (p: PlanItem) => {
    if (!p.buyerUrl) return;
    setNotice(null);
    await copy(p.buyerUrl, p.id);
  };
  const openVector = (p: PlanItem) => setVector({ id: p.id, short: p.short, yourNumber: p.yourNumber });

  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить задания</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load(query)}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем задания…" />
        </div>
      </div>
    );
  }

  const filtered = isFiltered(query);
  const none = data.items.length === 0;
  const never = none && !filtered && data.counts.all === 0;
  const from = (data.page - 1) * 20 + 1;

  const chips = (
    <FilterGroup label="Статус" items={FILTERS.map((f) => ({ id: f, label: query.filter === f ? `${FILTER_LABEL[f]} · ${num(data.counts[f])}` : FILTER_LABEL[f] }))} value={query.filter} onChange={(f) => set({ filter: f })} />
  );
  const search = (
    <div className="md:w-[320px]">
      <Input size="md" inputClassName="min-h-11 md:min-h-0" placeholder="Номер задания или ваш номер" icon={SearchLg} value={text} onChange={setText} aria-label="Номер задания или ваш номер" />
    </div>
  );

  if (never) {
    return (
      <div className="flex flex-col gap-6">
        {headerUp}
        {data.exhausted && <Banner perms={perms} needContract={data.needContract} />}
        {notice && <p role="status" className="note">{notice}</p>}
        <section aria-label="Заданий пока нет" className="card flex flex-col gap-2">
          <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Заданий пока нет</div>
          <p className="text-sm text-tertiary">Здесь появятся планировки, которые отправит ваш сайт или которые вы загрузите сами кнопкой «Загрузить планировку»: номер задания, статус и срок действия тура.</p>
        </section>
      <UploadPlanDialog
        open={upload}
        remaining={data.remaining}
        onClose={() => setUpload(false)}
        onDone={(short) => {
          setNotice(`Планировка${short ? ` ${short}` : ""} принята: она в списке, готовность обычно через 2–3 минуты.`);
          setUpload(false);
          void load(query);
        }}
      />
      </div>
    );
  }

  const empty = (
    <div className="flex flex-col items-start gap-3 px-5 pb-8 pt-4">
      <p className="text-md font-semibold text-primary">Ничего не найдено</p>
      <p className="text-sm text-tertiary">Измените номер или статус — или сбросьте фильтры.</p>
      <Button size="md" color="secondary" onPress={reset}>Сбросить фильтры</Button>
    </div>
  );

  const done = () => {
    void load(query);
  };

  return (
    <div className="flex flex-col gap-6">
      {headerUp}
      {data.exhausted && <Banner perms={perms} needContract={data.needContract} />}
      {notice && <p role="status" className="note">{notice}</p>}
      {manual && <ManualCopyField text={manual.text} label="Ссылка покупателя" onClose={closeManual} />}

      <div className={busy ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={busy}>
        {failed && (
          <p role="alert" className="note mb-4">
            Не удалось обновить список. <Button size="sm" color="link-color" onPress={() => void load(query)}>Повторить</Button>
          </p>
        )}

        <div className="flex flex-col gap-3 min-[1280px]:flex-row min-[1280px]:items-center min-[1280px]:justify-between">
          {chips}
          {search}
        </div>

        {/* ПК: таблица */}
        <div className="mt-4 hidden min-[1440px]:block">
          <TableCard.Root size="sm">
            {none ? (
              empty
            ) : (
              <>
                <Table aria-label="Задания" size="sm">
                  <Table.Header>
                    <Table.Head id="short" isRowHeader label="Номер задания" />
                    <Table.Head id="mine" label="Ваш номер" className="px-2" />
                    {who && <Table.Head id="author" label="Автор" className="px-2" />}
                    {who && <Table.Head id="channel" label="Канал" className="px-2" />}
                    <Table.Head id="at" label="Создано" className="px-2" />
                    <Table.Head id="status" label="Статус" className="px-2" />
                    <Table.Head id="tour" label="Тур действует до" className="px-2" />
                    <Table.Head id="act" label="" className="px-2" />
                  </Table.Header>
                  <Table.Body items={data.items} dependencies={[copiedId, who, perms, data.readOnly, now]}>
                    {(p) => {
                      const a = rowActions(perms, p, data.readOnly);
                      return (
                      <Table.Row id={p.id}>
                        <Table.Cell className="whitespace-nowrap font-semibold text-primary">{p.short}</Table.Cell>
                        <Table.Cell className={`max-w-[11rem] px-2 text-secondary ${wrapLong(p.yourNumber)}`} data-testid="plan-your-number">{p.yourNumber || "—"}</Table.Cell>
                        {who && <Table.Cell className={`max-w-[11rem] px-2 text-secondary ${wrapLong(authorText(p))}`}>{authorText(p) ?? "—"}</Table.Cell>}
                        {who && <Table.Cell className="whitespace-nowrap px-2 text-secondary">{channelText(p.channel) ?? "—"}</Table.Cell>}
                        <Table.Cell className="whitespace-nowrap px-2 text-tertiary">{fmtCreated(p.createdAt)}</Table.Cell>
                        <Table.Cell className="px-2">
                          <Pill color={COLOR[p.status]}>{STATUS_LABEL[p.status]}</Pill>
                          {p.pipeline && <div className="mt-2 max-w-[260px]"><PlanProgress pipeline={p.pipeline} now={now} /></div>}
                        </Table.Cell>
                        <Table.Cell className="px-2"><Tour p={p} wrap={who} left={who} /></Table.Cell>
                        <Table.Cell className="min-w-[200px] px-2 pr-4 text-right">
                          <span className="inline-flex flex-col items-stretch gap-1">{/* Z177-n47 ч.4: «Ссылка покупателя» — во всю ширину ряда «Чертёж · Редактор» под ней (ровный блок) */}
                            {p.buyerUrl && <Button size="sm" color="secondary" className={ACT_BTN} iconLeading={Copy01} onPress={() => void copyBuyer(p)} aria-label={`Скопировать ссылку покупателя ${p.short}`}>{copiedId === p.id ? "Скопировано" : "Ссылка покупателя"}</Button>}
                            {(p.canVector || a.editor) && (
                              <span className="inline-flex items-center justify-end gap-2">
                                {p.canVector && <Button size="sm" color="primary" className={ACT_BTN} onPress={() => openVector(p)} aria-label={`Чертёж ${p.short}`}>Чертёж</Button>}
                                {a.editor && <Button size="sm" color="secondary" className={ACT_BTN} href={editorHref(p.id)} aria-label={`Открыть редактор ${p.short}`}>Редактор</Button>}
                              </span>
                            )}
                            {p.buyerWaits && <span className="max-w-[220px] text-right text-xs text-tertiary">Ссылка покупателя — после «Подтвердить планировку»</span>}
                            {(a.label || a.extend || a.revoke) && (
                              <span className="inline-flex items-center justify-end gap-x-3">
                                {a.label && <Button size="sm" color="link-color" className={ACT_LINK} onPress={() => setRename(p)} aria-label={`Изменить ваш номер у задания ${p.short}`}>Изменить</Button>}
                                {a.extend && <Button size="sm" color="link-color" className={ACT_LINK} onPress={() => setExtend(p)} aria-label={`Продлить тур ${p.short} на 365 дней`}>Продлить</Button>}
                                {a.revoke && <Button size="sm" color="link-color" className={ACT_LINK} onPress={() => setRevoke(p)} aria-label={`Снять публикацию ${p.short}`}>Снять</Button>}
                              </span>
                            )}
                          </span>
                        </Table.Cell>
                      </Table.Row>
                      );
                    }}
                  </Table.Body>
                </Table>
                <p className="px-5 pt-3 text-sm text-tertiary">{`Показано ${num(from)}–${num(from + data.items.length - 1)} из ${num(data.total)}`}</p>
                {data.pages > 1 ? (
                  <PaginationPageDefault page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} className="px-5 pb-4" />
                ) : (
                  <div className="pb-3" />
                )}
              </>
            )}
          </TableCard.Root>
        </div>

        {/* Телефон: карточки */}
        <div className="mt-4 flex flex-col gap-4 min-[1440px]:hidden">
          {none && <div className="rounded-xl bg-primary ring-1 ring-inset ring-primary">{empty}</div>}
          {data.items.map((p) => {
            const a = rowActions(perms, p, data.readOnly);
            return (
            <section key={p.id} aria-label={`Задание ${p.short}`} className="card flex flex-col gap-2">
              <div className="flex items-center justify-between gap-3">
                <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{p.short}</div>
                <Pill color={COLOR[p.status]}>{STATUS_LABEL[p.status]}</Pill>
              </div>
              <Row k="Ваш номер" v={p.yourNumber || "—"} />
              {who && <Row k="Автор" v={authorText(p) ?? "—"} />}
              {who && <Row k="Канал" v={channelText(p.channel) ?? "—"} />}
              <Row k="Создано" v={fmtCreated(p.createdAt)} />
              {p.pipeline && <PlanProgress pipeline={p.pipeline} now={now} />}
              <div className="flex items-start justify-between gap-3 text-sm">
                <span className="shrink-0 text-tertiary">Тур до</span>
                <span className="min-w-0 text-right font-semibold"><Tour p={p} wrap /></span>
              </div>
              <div className="mt-2 flex flex-col gap-2">
                {p.canVector && <Button size="md" color="primary" className="w-full" onPress={() => openVector(p)}>Чертёж</Button>}
                {p.buyerUrl && <Button size="md" color="secondary" iconLeading={Copy01} className="w-full" onPress={() => void copyBuyer(p)} aria-label={`Скопировать ссылку покупателя ${p.short}`}>{copiedId === p.id ? "Скопировано" : "Скопировать ссылку покупателя"}</Button>}
                {p.buyerWaits && <p className="text-center text-xs text-tertiary">Ссылка покупателя заработает после «Подтвердить планировку»</p>}
                {a.editor && <Button size="md" color="secondary" className="w-full" href={editorHref(p.id)}>Открыть редактор</Button>}
                {a.label && <Button size="md" color="secondary" className="w-full" onPress={() => setRename(p)}>Изменить номер</Button>}
                {a.extend && <Button size="md" color="secondary" className="w-full" onPress={() => setExtend(p)}>Продлить тур на 365 дней</Button>}
                {a.revoke && <Button size="md" color="secondary" className="w-full" onPress={() => setRevoke(p)}>Снять публикацию</Button>}
              </div>
            </section>
            );
          })}
          {data.pages > 1 && <PaginationPageMinimalCenter page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} />}
          {!none && <p className="text-center text-sm text-tertiary">{`Показано ${num(from)}–${num(from + data.items.length - 1)} из ${num(data.total)}`}</p>}
        </div>
      </div>

      <RevokeDialog
        target={revoke}
        onClose={() => setRevoke(null)}
        onDone={() => {
          setNotice(`Публикация ${revoke?.short ?? ""} снята.`);
          setRevoke(null);
          done();
        }}
      />
      <ExtendDialog
        target={extend}
        remaining={data.remaining}
        onClose={() => setExtend(null)}
        onDone={() => {
          setNotice(`Тур ${extend?.short ?? ""} продлён на 365 дней, списана 1 планировка.`);
          setExtend(null);
          done();
        }}
      />
      <UploadPlanDialog
        open={upload}
        remaining={data.remaining}
        onClose={() => setUpload(false)}
        onDone={(short) => {
          setNotice(`Планировка${short ? ` ${short}` : ""} принята: она в списке, готовность обычно через 2–3 минуты.`);
          setUpload(false);
          void load(query);
        }}
      />
      <VectorDialog target={vector} onClose={() => setVector(null)} />
      <LabelDialog
        target={rename}
        onClose={() => setRename(null)}
        onDone={() => {
          setNotice(null);
          setRename(null);
          done();
        }}
      />
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-center justify-between gap-3 text-sm">
      <span className="text-tertiary">{k}</span>
      <span className="min-w-0 break-words text-right font-semibold text-primary">{v}</span>
    </div>
  );
}
