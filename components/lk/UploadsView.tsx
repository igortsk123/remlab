"use client";

// «Админ → Все загрузки» (макет T-20261223-lk-dizajn, кадры 5 и 5б): счётчики, поиск по номеру или IP, фильтры, таблица на ПК и карточки на телефоне,
// страницы по 20, «Выгрузить в Excel». Состояния: первая загрузка, ошибка с «Повторить», «Загрузок пока нет», «Ничего не найдено» со сбросом, список.
// Клик по строке (по карточке на телефоне) — подробности загрузки: страница передаёт `cardBase` (адрес карточки без номера; функции в клиентский компонент передавать нельзя).
// «Ссылка» копирует в буфер ссылку агента с ключом (запросом по клику, ключа в списке нет); у тестового партнёра в строке метка «тест». Админ видит все прогоны всех партнёров (Z144, TG 6004).

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Copy01, SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { ButtonGroup, ButtonGroupItem } from "@/components/base/button-group/button-group";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { PaginationPageDefault, PaginationPageMinimalCenter } from "@/components/application/pagination/pagination";
import { Table, TableCard } from "@/components/application/table/table";
import type { UploadItem, UploadsResult } from "@/lib/admin/uploads";
import { num } from "@/lib/admin/partners-view";
import { ACT_COLOR, STATUS_COLOR, Pill, dash } from "@/components/lk/upload-bits";
import { copyAgentLink } from "@/components/lk/agent-link";
import { ACT_CELL, ACT_ICON } from "@/components/lk/table-actions";
import { CloseButton } from "@/components/base/buttons/close-button";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { ACTIVATION_LABEL, DEFAULT_QUERY, FREE_PROBE, PERIOD_LABEL, STATUS_LABEL, fmtDateTime, isFiltered, toParams, type UploadStatus, type UploadsQuery, CHANNEL_LABEL } from "@/lib/admin/uploads-view";

const STATUS_OPTIONS = [{ label: "Все статусы", value: "all" }, ...(Object.keys(STATUS_LABEL) as UploadStatus[]).map((v) => ({ label: STATUS_LABEL[v], value: v }))];
const PERIOD_OPTIONS = (Object.keys(PERIOD_LABEL) as (keyof typeof PERIOD_LABEL)[]).map((v) => ({ label: PERIOD_LABEL[v], value: v }));

const partnerOf = (u: UploadItem): string => u.partnerName ?? FREE_PROBE;

/** Z177-n47 ч.6: у задания без сохранённого ключа ссылки агента нет — кнопка заранее неактивна с этой подсказкой (иначе было бы 409 молча). */
export const NO_KEY_HINT = "Ключ этого задания не сохранялся — ссылки нет";

/** Запасной путь (Z177-n47 ч.6): буфер обмена отказал (чужой сертификат, запрет браузера) — поле только для чтения, ссылка уже выделена.
 *  Ссылка живёт в состоянии страницы, только пока окно открыто: крестик/Esc — `onClose` обнуляет её. */
export function ManualCopy({ m, onClose }: { m: { short: string; url: string } | null; onClose: () => void }) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { if (m) { const t = setTimeout(() => ref.current?.select(), 50); return () => clearTimeout(t); } }, [m]);
  return (
    <ModalOverlay isOpen={m !== null} isDismissable onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Скопируйте вручную">
          {m && (
            <div className="flex w-full flex-col gap-4 p-5 sm:p-6" data-testid="kopiya-vruchnuyu">
              <div className="flex items-start justify-between gap-4">
                <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Скопируйте вручную</div>
                <CloseButton size="md" label="Закрыть" slot={null} onPress={onClose} className="-mr-2 -mt-2 shrink-0" />
              </div>
              <p className="text-sm text-tertiary">Браузер не дал записать ссылку агента {m.short} в буфер обмена. Ссылка в поле уже выделена — нажмите Ctrl+C (на Mac — ⌘+C), на телефоне — долгое нажатие на поле и «Скопировать».</p>
              <Input ref={ref} isReadOnly value={m.url} aria-label={`Ссылка агента ${m.short}`} inputClassName="font-mono text-sm" onFocus={(e) => (e.target as HTMLInputElement).select()} />
            </div>
          )}
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function PartnerCell({ u }: { u: UploadItem }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {partnerOf(u)}
      {u.isTest && <Badge type="modern" color="gray" size="sm">тест</Badge>}
    </span>
  );
}

function Activated({ u }: { u: UploadItem }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <Pill color={ACT_COLOR[u.activation]}>{ACTIVATION_LABEL[u.activation]}</Pill>
      {u.activatedAt && <span className="whitespace-nowrap text-xs text-tertiary">{fmtDateTime(u.activatedAt)}</span>}
    </span>
  );
}

function Stat({ label, value, hint, tone }: { label: string; value: string; hint?: React.ReactNode; tone?: "error" }) {
  return (
    <div className="card flex flex-col gap-1 !p-5">
      <p className="text-sm font-medium text-tertiary">{label}</p>
      <p className={`text-display-sm font-semibold tabular-nums ${tone === "error" ? "text-error-primary" : "text-primary"}`}>{value}</p>
      <p className="min-h-4 text-xs text-tertiary">{hint}</p>
    </div>
  );
}

const share = (part: number, whole: number): string => (whole > 0 ? `${Math.round((part / whole) * 100)}\u00a0%` : "0\u00a0%");

type Props = { cardBase?: string };

export function UploadsView({ cardBase }: Props) {
  const hrefFor = cardBase ? (u: UploadItem): string => `${cardBase}${u.id}` : undefined;
  const [query, setQuery] = useState<UploadsQuery>(DEFAULT_QUERY);
  const [text, setText] = useState("");
  const [data, setData] = useState<UploadsResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; bad: boolean } | null>(null);   // ответ на нажатие — плашкой внизу экрана (видна при любой прокрутке)
  const [copiedId, setCopiedId] = useState<string | null>(null);                         // на самой кнопке 2 с — «Скопировано» / галочка
  const [manual, setManual] = useState<{ short: string; url: string } | null>(null);
  const noticeT = useRef<ReturnType<typeof setTimeout> | null>(null);
  const router = useRouter();
  const seq = useRef(0);

  const say = (n: { text: string; bad: boolean }) => {
    setNotice(n);
    if (noticeT.current) clearTimeout(noticeT.current);
    noticeT.current = setTimeout(() => setNotice(null), n.bad ? 8000 : 4000);
  };
  const copyLink = async (u: UploadItem) => {
    setNotice(null);
    const res = await copyAgentLink(u.id);
    if (res.ok) {
      setCopiedId(u.id);
      setTimeout(() => setCopiedId((c) => (c === u.id ? null : c)), 2000);
      say({ text: `Ссылка агента ${u.short} скопирована — вставьте её в адресную строку.`, bad: false });
    } else if (res.manual) setManual({ short: u.short, url: res.manual });
    else say({ text: res.message, bad: true });
  };
  const openRow = (u: UploadItem) => {
    if (hrefFor) router.push(hrefFor(u));
  };

  const load = useCallback(async (q: UploadsQuery) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(`/api/admin/uploads?${toParams(q)}`, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as UploadsResult;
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

  const set = (patch: Partial<UploadsQuery>) => setQuery((p) => ({ ...p, ...patch, page: 1 }));
  const reset = () => {
    setText("");
    setQuery(DEFAULT_QUERY);
  };
  const exportHref = `/api/admin/uploads/export?${toParams(query, false)}`;

  const header = (
    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
      <div className="min-w-0">
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Все загрузки</div>
        <p className="mt-1 text-sm text-tertiary">Планировки, загруженные на /try: ссылки, адрес и браузер загрузки, подтверждение</p>
      </div>
      <Button size="md" color="secondary" href={exportHref} download isDisabled={!data || data.total === 0} className="hidden md:inline-flex">
        Выгрузить в Excel
      </Button>
    </div>
  );

  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить список</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load(query)}>
            Повторить
          </Button>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем список…" />
        </div>
      </div>
    );
  }

  const st = data.stats;
  const partnerOptions = [{ label: "Все партнёры", value: "all" }, { label: FREE_PROBE, value: "none" }, ...data.partners.map((p) => ({ label: p.name, value: p.id }))];
  const filtered = isFiltered(query);
  const from = (data.page - 1) * 20 + 1;
  const none = data.items.length === 0;

  const filters = (
    <div className={`flex flex-col gap-3 md:flex-row md:items-center md:px-5 md:py-4 ${filtered ? "md:flex-wrap" : "md:flex-wrap xl:flex-nowrap"}`}>
      <div className="md:w-[190px] md:shrink-0"><Input size="md" inputClassName="min-h-11 md:min-h-0" placeholder="IP или №" icon={SearchLg} value={text} onChange={setText} aria-label="IP или номер загрузки" /></div>
      <div className="min-w-0 md:w-[156px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Статус" size="md" className="w-full" value={query.status} onChange={(e) => set({ status: e.target.value as UploadsQuery["status"] })} options={STATUS_OPTIONS} /></div>
      <div className="min-w-0 md:w-[160px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Партнёр" size="md" className="w-full" value={query.partner} onChange={(e) => set({ partner: e.target.value })} options={partnerOptions} /></div>
      <ButtonGroup
        aria-label="Ссылка покупателя"
        size="md"
        className="w-full md:w-auto"
        selectionMode="single"
        disallowEmptySelection
        selectedKeys={[query.act]}
        onSelectionChange={(k) => set({ act: ([...k][0] as UploadsQuery["act"]) ?? "all" })}
      >
        <ButtonGroupItem id="all" className="min-h-11 flex-1 justify-center px-2 tracking-tight not-last:pr-2 md:min-h-0 md:flex-none md:px-4 md:tracking-normal md:not-last:pr-[calc(calc(var(--spacing)*4)+1px)]">Все</ButtonGroupItem>
        <ButtonGroupItem id="yes" className="min-h-11 flex-1 justify-center px-2 tracking-tight not-last:pr-2 md:min-h-0 md:flex-none md:px-4 md:tracking-normal md:not-last:pr-[calc(calc(var(--spacing)*4)+1px)]">Активированы</ButtonGroupItem>
        <ButtonGroupItem id="no" className="min-h-11 flex-1 justify-center px-2 tracking-tight not-last:pr-2 md:min-h-0 md:flex-none md:px-4 md:tracking-normal md:not-last:pr-[calc(calc(var(--spacing)*4)+1px)]">Не активированы</ButtonGroupItem>
      </ButtonGroup>
      <div className="min-w-0 md:w-[140px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Период" size="md" className="w-full" value={query.period} onChange={(e) => set({ period: e.target.value as UploadsQuery["period"] })} options={PERIOD_OPTIONS} /></div>
      {filtered && (
        <Button size="md" color="link-color" onPress={reset} className="self-start md:ml-auto md:self-auto">
          Сбросить фильтры
        </Button>
      )}
    </div>
  );

  const empty = (
    <div className="flex flex-col items-start gap-3 px-5 pb-8 pt-4">
      <p className="text-md font-semibold text-primary">{filtered ? "Ничего не найдено" : "Загрузок пока нет"}</p>
      <p className="text-sm text-tertiary">{filtered ? "Измените номер, IP или фильтры — или сбросьте их." : "Здесь появятся планировки, как только их загрузят."}</p>
      {filtered && (
        <Button size="md" color="secondary" onPress={reset}>
          Сбросить фильтры
        </Button>
      )}
    </div>
  );

  return (
    <div className="flex flex-col gap-6">
      {header}
      <p className="note hidden md:block">
        {data.access
          ? "Каждый просмотр ссылок и ключей пишется в журнал. Адрес и браузер загрузки хранятся столько же, сколько и сам тур."
          : "Запись адресов посетителей сейчас выключена: у новых загрузок в столбцах «IP загрузки» и «Браузер» прочерк."}
      </p>

      <div className="hidden grid-cols-4 gap-4 md:grid">
        <Stat label="Загрузок за 30 дней" value={num(st.n30)} hint={`сегодня ${num(st.today)}`} />
        <Stat label="Активировали ссылку" value={num(st.activated30)} hint={`${share(st.activated30, st.n30)} от загрузок`} />
        <Stat label="Ещё в работе" value={num(st.busy)} hint={`в очереди ${num(st.queued)}`} />
        <Stat
          label="Ошибок"
          value={num(st.failed30)}
          tone={st.failed30 > 0 ? "error" : undefined}
          hint={
            st.failed30 > 0 ? (
              <Button size="sm" color="link-color" className="p-0" style={{ whiteSpace: "normal", textAlign: "left", maxWidth: "100%" }} onPress={() => set({ status: "failed", period: "30d" })}>
                {share(st.failed30, st.n30)} · показать ошибки →
              </Button>
            ) : (
              "за 30 дней"
            )
          }
        />
      </div>

      <div className={busy ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={busy}>
        {notice && (
          <p role={notice.bad ? "alert" : "status"} data-testid="zagruzki-plashka"
            className={`fixed right-4 bottom-4 left-4 z-50 rounded-lg sm:right-6 sm:bottom-6 sm:left-auto sm:max-w-sm bg-primary px-4 py-3 text-sm font-semibold shadow-lg ring-1 ring-secondary md:bottom-6 ${notice.bad ? "text-error-primary" : "text-primary"}`}>{notice.text}</p>
        )}
        {failed && (
          <p role="alert" className="note mb-4">
            Не удалось обновить список. <Button size="sm" color="link-color" onPress={() => void load(query)}>Повторить</Button>
          </p>
        )}

        {/* ПК: таблица */}
        <div className="hidden min-w-0 max-w-full xl:block">
          <TableCard.Root size="sm" className="max-w-full">
            <div className="flex flex-col gap-1 border-b border-secondary px-5 py-4">
              <div className="flex items-center gap-2">
                <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Загрузки</div>
                <Badge type="modern" color="gray" size="sm">{num(data.total)}</Badge>
              </div>
              <p className="text-sm text-tertiary">{none ? "Показано 0" : `Показано ${num(from)}–${num(from + data.items.length - 1)} из ${num(data.total)}`}</p>
            </div>
            {filters}
            {none ? (
              empty
            ) : (
              <>
                <Table aria-label="Загрузки" size="sm">
                  <Table.Header>
                    <Table.Head id="date" isRowHeader label="Дата" />
                    <Table.Head id="partner" label="Партнёр" className="px-3" />
                    <Table.Head id="author" label="Автор" className="px-2" />
                    <Table.Head id="channel" label="Канал" className="px-2" />
                    <Table.Head id="num" label="Номер" className="px-3" />
                    <Table.Head id="status" label="Статус" className="px-3" />
                    <Table.Head id="buyer" label="Ссылка покупателя" className="px-3" />
                    <Table.Head id="ip" label="IP загрузки" className="px-3" />
                    <Table.Head id="browser" label="Браузер" className="px-3" />
                    {hrefFor ? <Table.Head id="act" label="" className="px-3" /> : null}
                  </Table.Header>
                  <Table.Body items={data.items} dependencies={[copiedId]}>{/* строки кэшируются: без этого галочка «скопировано» на ПК не появлялась (Z177-n47 ч.6, как в «Заданиях») */}
                    {(u) => (
                      <Table.Row id={u.id} onAction={hrefFor ? () => openRow(u) : undefined} className={hrefFor ? "cursor-pointer" : undefined}>
                        <Table.Cell className="min-w-[5.5rem] text-tertiary">{fmtDateTime(u.createdAt)}</Table.Cell>
                        <Table.Cell className="px-3 text-secondary"><PartnerCell u={u} /></Table.Cell>
                        <Table.Cell className="px-2 text-secondary">{dash(u.author)}</Table.Cell>
                        <Table.Cell className="px-2 text-secondary">
                          {u.channel ? CHANNEL_LABEL[u.channel] : "—"}
                          {u.keyId && <span className="block break-all font-mono text-xs text-tertiary" title="ID ключа API">{u.keyId}</span>}
                        </Table.Cell>
                        <Table.Cell className="whitespace-nowrap px-3 font-semibold text-primary">{u.short}</Table.Cell>
                        <Table.Cell className="px-3"><Pill color={STATUS_COLOR[u.status]}>{STATUS_LABEL[u.status]}</Pill></Table.Cell>
                        <Table.Cell className="px-3"><Activated u={u} /></Table.Cell>
                        <Table.Cell className="whitespace-nowrap px-3 tabular-nums text-secondary">{dash(u.uploadIp)}</Table.Cell>
                        <Table.Cell className="px-3 text-secondary">{dash(u.browser)}</Table.Cell>
                        {hrefFor ? (<Table.Cell className={ACT_CELL}>
                          {u.linkKey === false ? (
                            <span title={NO_KEY_HINT} className="inline-flex">
                              <Button size="sm" color="secondary" className={ACT_ICON} iconLeading={Copy01} isDisabled aria-label={`Ссылки агента ${u.short} нет: ${NO_KEY_HINT.toLowerCase()}`} />
                            </span>
                          ) : (
                            <Button size="sm" color="secondary" className={ACT_ICON} iconLeading={copiedId === u.id ? Check : Copy01} onPress={() => void copyLink(u)}
                              aria-label={copiedId === u.id ? `Ссылка агента ${u.short} скопирована` : `Скопировать ссылку агента ${u.short}`} />
                          )}
                        </Table.Cell>) : null}
                      </Table.Row>
                    )}
                  </Table.Body>
                </Table>
                {data.pages > 1 && <PaginationPageDefault page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} className="px-5 pb-4" />}
              </>
            )}
          </TableCard.Root>
        </div>

        {/* Телефон: карточки */}
        <div className="flex flex-col gap-4 xl:hidden">
          {filters}
          {none && <div className="card">{empty}</div>}
          {data.items.map((u) => (
            <section key={u.id} aria-label={`Загрузка ${u.short}`} className={`card flex flex-col gap-2 ${hrefFor ? "cursor-pointer" : ""}`} onClick={() => openRow(u)}>
              <div className="flex items-center justify-between gap-3">
                <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{u.short}</div>
                <Pill color={STATUS_COLOR[u.status]}>{STATUS_LABEL[u.status]}</Pill>
              </div>
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="text-tertiary">Ссылка покупателя</span>
                <Pill color={ACT_COLOR[u.activation]}>{ACTIVATION_LABEL[u.activation]}</Pill>
              </div>
              {u.activatedAt && <Row k="Активирована" v={fmtDateTime(u.activatedAt)} />}
              <Row k="Дата" v={fmtDateTime(u.createdAt)} />
              <Row k="Партнёр" v={partnerOf(u) + (u.isTest ? " · тест" : "")} />
              <Row k="Автор" v={dash(u.author)} />
              <Row k="Канал" v={u.channel ? CHANNEL_LABEL[u.channel] : "—"} />
              {u.keyId && <Row k="ID ключа" v={u.keyId} />}
              <Row k="IP загрузки" v={dash(u.uploadIp)} />
              <Row k="Браузер" v={dash(u.browser)} />
              <div className="mt-2 flex flex-col gap-2" onClick={(e) => e.stopPropagation()}>
                {u.linkKey === false ? (
                  <>
                    <Button size="md" color="secondary" iconLeading={Copy01} className="w-full" isDisabled aria-label={`Ссылки агента ${u.short} нет: ${NO_KEY_HINT.toLowerCase()}`}>Скопировать ссылку агента</Button>
                    <p className="text-sm text-tertiary">{NO_KEY_HINT}.</p>
                  </>
                ) : (
                  <Button size="md" color="secondary" iconLeading={copiedId === u.id ? Check : Copy01} className="w-full" onPress={() => void copyLink(u)} aria-label={`Скопировать ссылку агента ${u.short}`}>
                    {copiedId === u.id ? "Скопировано" : "Скопировать ссылку агента"}
                  </Button>
                )}
                {hrefFor && (
                  <Button size="md" color="secondary" className="w-full" href={hrefFor(u)}>
                    Подробнее
                  </Button>
                )}
              </div>
            </section>
          ))}
          {data.pages > 1 && <PaginationPageMinimalCenter page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} />}
          <Button size="md" color="secondary" href={exportHref} download isDisabled={data.total === 0} className="w-full">
            Выгрузить в Excel
          </Button>
        </div>
      </div>
      <ManualCopy m={manual} onClose={() => setManual(null)} />
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-center justify-between gap-3 text-sm">
      <span className="text-tertiary">{k}</span>
      <span className="text-right font-semibold text-primary">{v}</span>
    </div>
  );
}
