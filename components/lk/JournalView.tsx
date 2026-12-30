"use client";

// «Админ → Журнал просмотров» (макет T-20261223-lk-dizajn, кадр 9): кто и когда смотрел ссылки и ключи загрузок. Поиск по номеру загрузки или партнёру,
// фильтр по действию, страницы по 20. Состояния: первая загрузка, ошибка с «Повторить», «Записей пока нет», «Ничего не найдено» со сбросом, список.

import { useCallback, useEffect, useRef, useState } from "react";
import { SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { PaginationPageDefault, PaginationPageMinimalCenter } from "@/components/application/pagination/pagination";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { num } from "@/lib/admin/partners-view";
import { FREE_PROBE, fmtDateTime } from "@/lib/admin/uploads-view";
import { DEFAULT_JOURNAL, JOURNAL_PER_PAGE, VIEW_LABEL, journalParams, type JournalItem, type JournalQuery, type JournalResult, type ViewAction } from "@/lib/admin/card-view";

const ACTION_OPTIONS = [{ label: "Все действия", value: "all" }, ...(Object.keys(VIEW_LABEL) as ViewAction[]).map((v) => ({ label: VIEW_LABEL[v], value: v }))];

const what = (i: JournalItem): string => (i.action === "export" && i.count !== null ? `${VIEW_LABEL.export}: ${num(i.count)}` : VIEW_LABEL[i.action]);

export function JournalView({ cardBase, initialQ = "" }: { cardBase?: string; initialQ?: string }) {
  const hrefFor = cardBase ? (jobId: string): string => `${cardBase}${jobId}` : undefined;
  const [query, setQuery] = useState<JournalQuery>({ ...DEFAULT_JOURNAL, q: initialQ });
  const [text, setText] = useState(initialQ);
  const [data, setData] = useState<JournalResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async (q: JournalQuery) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(`/api/admin/views?${journalParams(q)}`, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as JournalResult;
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

  useEffect(() => {
    const t = setTimeout(() => setQuery((p) => (p.q === text.trim() ? p : { ...p, q: text.trim(), page: 1 })), 350);
    return () => clearTimeout(t);
  }, [text]);

  const reset = () => {
    setText("");
    setQuery(DEFAULT_JOURNAL);
  };

  const header = (
    <div className="flex flex-col gap-1 border-b border-secondary pb-5">
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Журнал просмотров</div>
      <p className="text-sm text-tertiary">Кто и когда смотрел ссылки и ключи загрузок</p>
    </div>
  );

  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить журнал</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={() => void load(query)}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16"><LoadingIndicator type="line-spinner" size="md" label="Загружаем журнал…" /></div>
      </div>
    );
  }

  const filtered = query.q !== "" || query.action !== "all";
  const from = (data.page - 1) * JOURNAL_PER_PAGE + 1;
  const none = data.items.length === 0;

  const filters = (
    <div className="flex flex-col gap-3 md:flex-row md:flex-wrap md:items-center md:px-5 md:py-4">
      <div className="md:w-64"><Input inputClassName="min-h-11 md:min-h-0" size="md" placeholder="Загрузка или партнёр" icon={SearchLg} value={text} onChange={setText} aria-label="Номер загрузки или партнёр" /></div>
      <div className="md:w-56">
        <NativeSelect selectClassName="pr-9" aria-label="Действие" size="md" value={query.action} onChange={(e) => setQuery((p) => ({ ...p, action: e.target.value as JournalQuery["action"], page: 1 }))} options={ACTION_OPTIONS} />
      </div>
    </div>
  );

  const empty = (
    <div className="flex flex-col items-start gap-3 px-5 pb-8 pt-4">
      <p className="text-md font-semibold text-primary">{filtered ? "Ничего не найдено" : "Записей пока нет"}</p>
      <p className="text-sm text-tertiary">{filtered ? "Измените номер или действие — или сбросьте фильтры." : "Здесь появятся открытые карточки и показанные ссылки."}</p>
      {filtered && <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={reset}>Сбросить фильтры</Button>}
    </div>
  );

  // Строка с загрузкой открывается целиком (Z177-n54 п.6, владелец TG 472–474); «Весь список» и «Свободная проба» без загрузки — без перехода.
  const rowHref = (i: JournalItem) => (i.jobId && hrefFor ? hrefFor(i.jobId) : undefined);
  const jobCell = (i: JournalItem) => {
    const h = rowHref(i);
    return i.jobId && i.short ? (h ? <Table.CellLink href={h}>{i.short}</Table.CellLink> : i.short) : "—";
  };

  return (
    <div className="flex flex-col gap-6">
      {header}
      {failed && (
        <p role="alert" className="note">
          Не удалось обновить журнал. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load(query)}>Повторить</Button>
        </p>
      )}
      <div className={busy ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={busy}>
        {failed && (
          <p role="alert" className="note mb-4">
            Не удалось обновить журнал. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load(query)}>Повторить</Button>
          </p>
        )}

        {/* ПК: таблица */}
        <div className="hidden md:block">
          <TableCard.Root size="sm">
            <div className="flex flex-col gap-1 border-b border-secondary px-5 py-4">
              <div className="flex items-center gap-2">
                <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Записи</div>
                <Badge type="modern" color="gray" size="sm">{num(data.total)}</Badge>
              </div>
              <p className="text-sm text-tertiary">{none ? "Показано 0" : `Показано ${num(from)}–${num(from + data.items.length - 1)} из ${num(data.total)}`}</p>
            </div>
            {filters}
            {none ? (
              empty
            ) : (
              <>
                <Table aria-label="Журнал просмотров" size="sm">
                  <Table.Header>
                    <Table.Head id="at" isRowHeader label="Когда" />
                    <Table.Head id="who" label="Кто" />
                    <Table.Head id="what" label="Что сделал" />
                    <Table.Head id="job" label="Загрузка" />
                    <Table.Head id="partner" label="Партнёр" />
                  </Table.Header>
                  <Table.Body items={data.items}>
                    {(i) => (
                      <Table.Row id={i.id} href={rowHref(i)}>
                        <Table.Cell className="whitespace-nowrap text-tertiary">{fmtDateTime(i.at)}</Table.Cell>
                        <Table.Cell>Владелец</Table.Cell>
                        <Table.Cell>{what(i)}</Table.Cell>
                        <Table.Cell className="whitespace-nowrap font-mono">{jobCell(i)}</Table.Cell>
                        <Table.Cell>{i.partnerName ?? (i.jobId ? FREE_PROBE : "—")}</Table.Cell>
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
        <div className="flex flex-col gap-4 md:hidden">
          {filters}
          {none && <div className="card">{empty}</div>}
          {data.items.map((i) => (
            <RowCard key={i.id} href={rowHref(i)} label={i.short ? `${what(i)}: загрузка ${i.short}` : what(i)} className="gap-1">
              <div className="text-sm font-semibold text-primary">{what(i)}</div>
              <p className="text-xs text-tertiary">{fmtDateTime(i.at)} · Владелец</p>
              <p className="text-xs text-tertiary">
                {i.jobId ? <>Загрузка <span className="font-mono">{i.short ?? "—"}</span> · {i.partnerName ?? FREE_PROBE}</> : "Весь список"}
              </p>
            </RowCard>
          ))}
          {data.pages > 1 && <PaginationPageMinimalCenter page={data.page} total={data.pages} onPageChange={(p) => setQuery((q) => ({ ...q, page: p }))} />}
        </div>
      </div>
    </div>
  );
}
