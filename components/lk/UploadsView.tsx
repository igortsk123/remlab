"use client";

// «Админ → Все загрузки» (макет T-20261223-lk-dizajn, кадры 5 и 5б): счётчики, поиск по номеру или IP, фильтры, таблица на ПК и карточки на телефоне,
// страницы по 20, «Выгрузить в Excel». Состояния: первая загрузка, ошибка с «Повторить», «Загрузок пока нет», «Ничего не найдено» со сбросом, список.
// Клик по строке (по карточке на телефоне) — подробности загрузки: страница передаёт `cardBase` (адрес карточки без номера; функции в клиентский компонент передавать нельзя).
// «Ссылка» копирует в буфер ссылку агента с ключом (запросом по клику, ключа в списке нет); у тестового партнёра в строке метка «тест». Админ видит все прогоны всех партнёров (Z144, TG 6004).

import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Copy01, LinkExternal01, SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { ButtonGroup, ButtonGroupItem } from "@/components/base/button-group/button-group";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { PaginationPageDefault, PaginationPageMinimalCenter } from "@/components/application/pagination/pagination";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import type { UploadItem, UploadsResult } from "@/lib/admin/uploads";
import { num } from "@/lib/admin/partners-view";
import { ACT_COLOR, STATUS_COLOR, Pill, dash, type Color } from "@/components/lk/upload-bits";
import { copyAgentLink } from "@/components/lk/agent-link";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { ACT_CELL, ACT_ICON, ACT_ROW } from "@/components/lk/table-actions";
import { CloseButton } from "@/components/base/buttons/close-button";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { ACTIVATION_LABEL, DEFAULT_QUERY, FREE_PROBE, ORIGIN_LABEL, PERIOD_LABEL, READ_FILTER_LABEL, STATUS_LABEL, fmtDateTime, isFiltered, toParams, type ReadFilter, type UploadStatus, type UploadsQuery } from "@/lib/admin/uploads-view";

const STATUS_OPTIONS = [{ label: "Все статусы", value: "all" }, ...(Object.keys(STATUS_LABEL) as UploadStatus[]).map((v) => ({ label: STATUS_LABEL[v], value: v }))];
const READ_OPTIONS = (Object.keys(READ_FILTER_LABEL) as ReadFilter[]).map((v) => ({ label: READ_FILTER_LABEL[v], value: v }));
const PERIOD_OPTIONS = (Object.keys(PERIOD_LABEL) as (keyof typeof PERIOD_LABEL)[]).map((v) => ({ label: PERIOD_LABEL[v], value: v }));

const partnerOf = (u: UploadItem): string => u.partnerName ?? FREE_PROBE;

/** Z177-n47 ч.6: у задания без сохранённого ключа ссылки агента нет — кнопка заранее неактивна с этой подсказкой (иначе было бы 409 молча). */
export const NO_KEY_HINT = "Ключ этого задания не сохранялся — ссылки нет";
/** Подсказка у «Не активирована» (Z177-n81 п.3, TG 692): почему покупатель пока не видит тур и как открыть его сотруднику. */
export const NOT_ACTIVE_HINT = "Покупателю тур откроется после подтверждения планировки партнёром; вам — по кнопке";

/** Адрес кнопки «Открыть тур» (Z177-n79): ручка проверяет вход сотрудника и ведёт на тур; для неактивированной ссылки тур откроется только вошедшему. */
export const tourOpenHref = (id: string): string => `/api/admin/zagruzki/${encodeURIComponent(id)}/tour`;

/** Запасной путь (Z177-n47 ч.6): буфер обмена отказал (чужой сертификат, запрет браузера) — поле только для чтения, ссылка уже выделена.
 *  Ссылка живёт в состоянии страницы, только пока окно открыто: крестик/Esc — `onClose` обнуляет её. */
export function ManualCopy({ m, onClose }: { m: { short: string; url: string; what?: string } | null; onClose: () => void }) {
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
              <p className="text-sm text-tertiary">Браузер не дал записать {m.what ?? "ссылку агента"} {m.short} в буфер обмена.</p>
              <ManualCopyField text={m.url} label={`${m.what ?? "Ссылка агента"} ${m.short}`} />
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

const READ_COLOR: Record<NonNullable<UploadItem["readKind"]>, Color> = { subscription: "success", api: "warning", mixed: "warning", record: "gray", cache: "gray", unknown: "gray" };

/** Z177-n78 (TG 688): «Чтение» — через нашу подписку ли было чтение (бесплатно) или платное API (с суммой); из записи / из кэша — настоящего чтения не было; нет данных — «не записано». Подсказка — словами. */
export function ReadCell({ u }: { u: UploadItem }) {
  const [head, ...tail] = (u.readLabel ?? "не записано").split(" · ");
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1" title={u.readHint} data-testid="chtenie">
      <Pill color={READ_COLOR[u.readKind ?? "unknown"]}>{head ?? "не записано"}</Pill>
      {tail.length > 0 && <span className="whitespace-nowrap text-xs text-secondary">{tail.join(" · ")}</span>}
    </span>
  );
}

/** «Откуда» (бывший «Канал»): API-ключ партнёра / Кабинет / Сайт. Хвост ключа — только в подсказке (зачем: отличить ключи одного партнёра). */
export function OriginCell({ u }: { u: UploadItem }) {
  return <span title={u.keyId ? `ID ключа API: ${u.keyId}` : undefined}>{u.channel ? ORIGIN_LABEL[u.channel] : "—"}</span>;
}

function Activated({ u }: { u: UploadItem }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span title={u.activation === "no" ? NOT_ACTIVE_HINT : undefined} className="inline-flex"><Pill color={ACT_COLOR[u.activation]}>{ACTIVATION_LABEL[u.activation]}</Pill></span>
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

/** `partner` — id партнёра: список встроен в его страницу (Z177-n56) и всегда только его — без шапки «Все загрузки», без чисел по всему сайту,
 *  без фильтра и колонки «Партнёр»; «Сбросить фильтры» партнёра не снимает. */
type Props = { cardBase?: string; partner?: string };

export function UploadsView({ cardBase, partner }: Props) {
  const hrefFor = cardBase ? (u: UploadItem): string => `${cardBase}${u.id}` : undefined;
  const base: UploadsQuery = partner ? { ...DEFAULT_QUERY, partner } : DEFAULT_QUERY;
  const [query, setQuery] = useState<UploadsQuery>(base);
  const [text, setText] = useState("");
  const [data, setData] = useState<UploadsResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; bad: boolean } | null>(null);   // ответ на нажатие — плашкой внизу экрана (видна при любой прокрутке)
  const [copiedId, setCopiedId] = useState<string | null>(null);                         // на самой кнопке 2 с — «Скопировано» / галочка
  const [manual, setManual] = useState<{ short: string; url: string; what?: string } | null>(null);
  const tc = useCopyText();   // «Скопировать адрес тура»: «Скопировано ✓» 2 с; не вышло — окно с выделенным адресом (Z177-n81)
  const noticeT = useRef<ReturnType<typeof setTimeout> | null>(null);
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
  const copyTour = (u: UploadItem) => { if (u.tourUrl) { setManual(null); void tc.copy(u.tourUrl, `tour:${u.id}`); } };
  const openTour = (u: UploadItem) => { window.open(tourOpenHref(u.id), "_blank", "noopener"); };
  const manualShown = manual ?? (tc.manual ? { short: tc.manual.key.slice(5, 11), url: tc.manual.text, what: "адрес тура" } : null);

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
    setQuery(base);
  };
  const exportHref = `/api/admin/uploads/export?${toParams(query, false)}`;

  const excel = (
    <Button size="md" color="secondary" href={exportHref} download className="hidden md:inline-flex">
      Выгрузить в Excel
    </Button>
  );
  const excelOn = !!data && data.total > 0;   // пустой список выгружать нечего — кнопку не показываем, а не держим серой без причины (c5 (е))
  const header = partner ? (
    excelOn ? <div className="hidden justify-end md:flex">{excel}</div> : null
  ) : (
    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
      <div className="min-w-0">
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Все загрузки</div>
        <p className="mt-1 text-sm text-tertiary">Планировки с сайта (страница «Попробовать»): ссылки, адрес в интернете и браузер загрузки, подтверждение</p>
      </div>
      {excelOn ? excel : null}
    </div>
  );

  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить список</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={() => void load(query)}>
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
  const filtered = isFiltered(partner ? { ...query, partner: DEFAULT_QUERY.partner } : query);
  const from = (data.page - 1) * 20 + 1;
  const none = data.items.length === 0;

  const filters = (
    <div className={`flex flex-col gap-3 md:flex-row md:items-center md:px-5 md:py-4 md:flex-wrap`}>
      <div className="md:w-[190px] md:shrink-0"><Input size="md" inputClassName="min-h-11 md:min-h-0" placeholder="Номер или адрес" icon={SearchLg} value={text} onChange={setText} aria-label="Номер загрузки или адрес в интернете" /></div>
      <div className="min-w-0 md:w-[156px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Статус" size="md" className="w-full" value={query.status} onChange={(e) => set({ status: e.target.value as UploadsQuery["status"] })} options={STATUS_OPTIONS} /></div>
      {partner ? null : <div className="min-w-0 md:w-[160px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Партнёр" size="md" className="w-full" value={query.partner} onChange={(e) => set({ partner: e.target.value })} options={partnerOptions} /></div>}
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
      {data.owner && <div className="min-w-0 md:w-[190px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Наш канал" size="md" className="w-full" value={query.read} onChange={(e) => set({ read: e.target.value as ReadFilter })} options={READ_OPTIONS} /></div>}
      <div className="min-w-0 md:w-[140px] md:shrink-0"><NativeSelect selectClassName="min-w-0 pr-9 min-h-11 md:min-h-0" aria-label="Период" size="md" className="w-full" value={query.period} onChange={(e) => set({ period: e.target.value as UploadsQuery["period"] })} options={PERIOD_OPTIONS} /></div>
      {filtered && (
        <Button size="md" color="link-color" onPress={reset} className="self-start md:ml-auto md:self-auto min-h-11 md:min-h-0">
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
        <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={reset}>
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
          : "Запись адресов посетителей сейчас выключена: у новых загрузок в столбцах «Адрес в интернете» и «Браузер» прочерк."}
      </p>

      {partner ? null : <div className="hidden grid-cols-4 gap-4 md:grid">{/* числа — по всему сайту, на странице партнёра вводили бы в заблуждение */}
        <Stat label="Загрузок за 30 дней" value={num(st.n30)} hint={`сегодня ${num(st.today)}`} />
        <Stat label="Открыли ссылку" value={num(st.activated30)} hint={`${share(st.activated30, st.n30)} от загрузок`} />
        <Stat label="Ещё в работе" value={num(st.busy)} hint={`в очереди ${num(st.queued)}`} />
        <Stat
          label="Ошибок"
          value={num(st.failed30)}
          tone={st.failed30 > 0 ? "error" : undefined}
          hint={
            st.failed30 > 0 ? (
              <Button size="sm" color="link-color" className="p-0 min-h-11 md:min-h-0" style={{ whiteSpace: "normal", textAlign: "left", maxWidth: "100%" }} onPress={() => set({ status: "failed", period: "30d" })}>
                {share(st.failed30, st.n30)} · показать ошибки →
              </Button>
            ) : (
              "за 30 дней"
            )
          }
        />
      </div>}

      <div className={busy ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={busy}>
        {notice && (
          <p role={notice.bad ? "alert" : "status"} data-testid="zagruzki-plashka"
            className={`fixed right-4 bottom-4 left-4 z-50 rounded-lg sm:right-6 sm:bottom-6 sm:left-auto sm:max-w-sm bg-primary px-4 py-3 text-sm font-semibold shadow-lg ring-1 ring-secondary md:bottom-6 ${notice.bad ? "text-error-primary" : "text-primary"}`}>{notice.text}</p>
        )}
        {failed && (
          <p role="alert" className="note mb-4">
            Не удалось обновить список. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load(query)}>Повторить</Button>
          </p>
        )}

        {/* ПК: таблица */}
        <div className="hidden min-w-0 max-w-full 2xl:block">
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
                    {partner ? null : <Table.Head id="partner" label="Партнёр" className="px-2" />}
                    <Table.Head id="author" label="Автор" className="px-2" />
                    <Table.Head id="channel" label="Откуда" className="px-2" />
                    {data.owner ? <Table.Head id="read" label="Наш канал" className="px-2" /> : null}
                    <Table.Head id="num" label="Номер" className="px-2" />
                    <Table.Head id="status" label="Статус" className="px-2" />
                    <Table.Head id="buyer" className="px-2"><span className="block max-w-[5.5rem] text-xs font-semibold text-tertiary">Ссылка покупателя</span></Table.Head>
                    <Table.Head id="ip" className="px-2"><span className="block max-w-[4.5rem] text-xs font-semibold text-tertiary">Адрес в интернете</span></Table.Head>
                    <Table.Head id="browser" label="Браузер" className="px-2" />
                    {hrefFor ? <Table.Head id="act" label="" className="px-2" /> : null}
                  </Table.Header>
                  <Table.Body items={data.items} dependencies={[copiedId, tc.copied]}>{/* строки кэшируются: без этого галочка «скопировано» на ПК не появлялась (Z177-n47 ч.6, как в «Заданиях») */}
                    {(u) => (
                      <Table.Row id={u.id} href={hrefFor ? hrefFor(u) : undefined}>
                        <Table.Cell className="min-w-[5.5rem] text-tertiary">{fmtDateTime(u.createdAt)}</Table.Cell>
                        {partner ? null : <Table.Cell className="px-2 text-secondary"><PartnerCell u={u} /></Table.Cell>}
                        <Table.Cell className="px-2 text-secondary">{dash(u.author)}</Table.Cell>
                        <Table.Cell className="px-2 text-secondary"><OriginCell u={u} /></Table.Cell>
                        {data.owner ? <Table.Cell className="px-2 text-secondary"><ReadCell u={u} /></Table.Cell> : null}
                        <Table.Cell className="whitespace-nowrap px-2 font-semibold text-primary">{u.short}</Table.Cell>
                        <Table.Cell className="px-2"><Pill color={STATUS_COLOR[u.status]}>{STATUS_LABEL[u.status]}</Pill></Table.Cell>
                        <Table.Cell className="px-2"><Activated u={u} /></Table.Cell>
                        <Table.Cell className="whitespace-nowrap px-2 tabular-nums text-secondary">{dash(u.uploadIp)}</Table.Cell>
                        <Table.Cell className="px-2 text-secondary">{dash(u.browser)}</Table.Cell>
                        {hrefFor ? (<Table.Cell className={ACT_CELL}>
                          <span className={ACT_ROW}>
                            {u.tourUrl && (
                              <>
                                <Button size="sm" color="secondary" className={ACT_ICON} iconLeading={tc.copied === `tour:${u.id}` ? Check : Copy01} onPress={() => copyTour(u)} data-testid="kopiya-tura"
                                  aria-label={tc.copied === `tour:${u.id}` ? `Адрес тура ${u.short} скопирован` : `Скопировать адрес тура ${u.short}`} />
                                <Button size="sm" color="secondary" className={ACT_ICON} iconLeading={LinkExternal01} onPress={() => openTour(u)} data-testid="otkryt-tur" aria-label={`Открыть тур ${u.short}`} />
                              </>
                            )}
                            {u.linkKey !== false && (
                              <Button size="sm" color="secondary" className={ACT_ICON} iconLeading={copiedId === u.id ? Check : Copy01} onPress={() => void copyLink(u)} data-testid="kopiya-agenta"
                                aria-label={copiedId === u.id ? `Ссылка агента ${u.short} скопирована` : `Скопировать ссылку агента ${u.short}`} />
                            )}
                          </span>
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
        <div className="flex flex-col gap-4 2xl:hidden">
          {filters}
          {none && <div className="card">{empty}</div>}
          {data.items.map((u) => (
            <RowCard key={u.id} label={`Загрузка ${u.short}`} href={hrefFor ? hrefFor(u) : undefined}>
              <div className="flex items-center justify-between gap-3">
                <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{u.short}</div>
                <Pill color={STATUS_COLOR[u.status]}>{STATUS_LABEL[u.status]}</Pill>
              </div>
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="text-tertiary">Ссылка покупателя</span>
                <Pill color={ACT_COLOR[u.activation]}>{ACTIVATION_LABEL[u.activation]}</Pill>
              </div>
              {u.activation === "no" && <p className="text-xs text-tertiary">{NOT_ACTIVE_HINT}.</p>}
              {u.activatedAt && <Row k="Активирована" v={fmtDateTime(u.activatedAt)} />}
              <Row k="Дата" v={fmtDateTime(u.createdAt)} />
              {partner ? null : <Row k="Партнёр" v={partnerOf(u) + (u.isTest ? " · тест" : "")} />}
              <Row k="Автор" v={dash(u.author)} />
              <Row k="Откуда" v={u.channel ? ORIGIN_LABEL[u.channel] : "—"} />
              {data.owner && <Row k="Наш канал" v={u.readLabel ?? "—"} />}
              {u.keyId && <Row k="ID ключа" v={u.keyId} />}
              <Row k="Адрес в интернете" v={dash(u.uploadIp)} />
              <Row k="Браузер" v={dash(u.browser)} />
              <div className="mt-2 flex flex-col gap-2">
                {u.tourUrl && (
                  <>
                    <Button size="md" color="secondary" iconLeading={tc.copied === `tour:${u.id}` ? Check : Copy01} className="w-full min-h-11 md:min-h-0" onPress={() => copyTour(u)} data-testid="kopiya-tura" aria-label={`Скопировать адрес тура ${u.short}`}>
                      {tc.copied === `tour:${u.id}` ? "Скопировано ✓" : "Скопировать адрес тура"}
                    </Button>
                    <Button size="md" color="secondary" iconLeading={LinkExternal01} className="w-full min-h-11 md:min-h-0" href={tourOpenHref(u.id)} target="_blank" rel="noopener noreferrer" data-testid="otkryt-tur" aria-label={`Открыть тур ${u.short}`}>
                      Открыть тур
                    </Button>
                  </>
                )}
                {u.linkKey !== false && (
                  <Button size="md" color="secondary" iconLeading={copiedId === u.id ? Check : Copy01} className="w-full min-h-11 md:min-h-0" onPress={() => void copyLink(u)} data-testid="kopiya-agenta" aria-label={`Скопировать ссылку агента ${u.short}`}>
                    {copiedId === u.id ? "Скопировано ✓" : "Скопировать ссылку агента"}
                  </Button>
                )}
              </div>
            </RowCard>
          ))}
          {data.pages > 1 && <PaginationPageMinimalCenter page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} />}
          {excelOn && (
            <Button size="md" color="secondary" href={exportHref} download className="w-full min-h-11 md:min-h-0">
              Выгрузить в Excel
            </Button>
          )}
        </div>
      </div>
      <ManualCopy m={manualShown} onClose={() => { setManual(null); tc.closeManual(); }} />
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
