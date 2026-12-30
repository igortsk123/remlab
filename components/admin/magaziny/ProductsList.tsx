"use client";

// Вкладка «Товары» магазина: поиск, фильтры «Фид» и «Наличие», состояние (4), путь в 3D (5 стадий), причина, страницы по 50.
// Зачем: найти товар и увидеть, на какой стадии и почему он не в 3D. Строка (на телефоне карточка) открывает товар целиком.

import { useEffect, useRef, useState } from "react";
import { Download01, SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { PaginationPageDefault } from "@/components/application/pagination/pagination";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { FilterGroup } from "@/components/lk/FilterGroup";
import { cx } from "@/utils/cx";
import { Failed, Freshness, Loading, PathLegend, Pill, StageRow, StatusPlashka, useLoad } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import {
  DEFAULT_QUERY, csvHref, NAL_COLOR, NAL_LABEL, SOST_COLOR, SOST_LABEL, SOST_ORDER, STAGES, feedName, isFiltered, noteOf, productHref, rangeText, rub, type ListQuery,
} from "@/components/admin/magaziny/model";
import { STATUS_LABEL, STATUS_ORDER, itogOf, statusOf } from "@/components/admin/magaziny/proverka";
import type { Fid, Nalichie, Sostoyanie, Tovar, TovaryOtvet } from "@/contracts/magaziny";

const SOST_ITEMS: readonly { id: "all" | Sostoyanie; label: string }[] = [{ id: "all", label: "Все" }, ...SOST_ORDER.map((id) => ({ id, label: SOST_LABEL[id] }))];
const NAL_OPTIONS: { label: string; value: string }[] = [{ label: "Наличие: все", value: "all" }, ...(["есть", "нет", "?"] as Nalichie[]).map((v) => ({ label: `Наличие: ${NAL_LABEL[v].toLowerCase()}`, value: v }))];

/** Картинка с CDN магазина (`loading=lazy`); нет фото или не открылось — серая заглушка. */
export function Thumb({ src, alt = "", size = 44, className }: { src: string | null; alt?: string; size?: number | "fill"; className?: string }) {
  const [bad, setBad] = useState(false);
  return (
    <span className={cx("flex shrink-0 items-center justify-center overflow-hidden rounded-lg bg-secondary", size === "fill" && "size-full", className)} style={size === "fill" ? undefined : { width: size, height: size }}>
      {src && !bad ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} className="size-full object-contain" />
      ) : (
        <span aria-hidden className="text-xs text-quaternary">фото</span>
      )}
    </span>
  );
}

/** Под «3D»: у «Модель есть» — замечание, у остальных — причина (сверка c3, п. 3 и 6). */
const Reason = ({ t }: { t: Tovar }) => { const n = noteOf(t); return n ? <span className="text-xs text-tertiary">{n}</span> : null; };

export function ProductsTable({ mid, data, onPage, onMore, rows }: { mid: number; data: TovaryOtvet; onPage: (p: number) => void; onMore: () => void; rows: Tovar[] }) {
  return (
    <>
      {/* ПК: таблица */}
      <div className="hidden md:block">
        <p className="px-5 pb-2 pt-1 text-xs text-tertiary lg:hidden" data-testid="tablica-listaetsya">Колонок больше, чем видно: таблицу можно листать вбок →</p>
        <Table aria-label="Товары магазина" size="sm">
          <Table.Header>
            <Table.Head id="t" isRowHeader label="Товар" />
            <Table.Head id="n" label="Наличие" />
            <Table.Head id="p">
              <span className="flex flex-col gap-0.5 text-xs font-semibold text-tertiary"><span>Путь в 3D</span><span className="flex gap-1 font-normal">{STAGES.map((s, i) => <span key={s} title={s} className="inline-block w-5.5 text-center">{i + 1}</span>)}</span></span>
            </Table.Head>
            <Table.Head id="s" label="3D" />
          </Table.Header>
          <Table.Body items={data.items}>
            {(t) => (
              <Table.Row id={t.id} href={productHref(mid, t.id)}>
                <Table.Cell className="min-w-0 max-w-80">
                  <div className="flex items-center gap-3">
                    <Thumb src={t.preview} />
                    <div className="min-w-0">
                      <Table.CellLink href={productHref(mid, t.id)}><span className="line-clamp-2 break-words text-sm font-semibold text-primary" title={t.nazvanie}>{t.nazvanie}</span></Table.CellLink>
                      <div className="truncate text-xs text-tertiary">{[t.artikul, rub(t.cena)].filter(Boolean).join(" · ")}</div>
                    </div>
                  </div>
                </Table.Cell>
                <Table.Cell><Pill color={NAL_COLOR[t.nalichie]}>{NAL_LABEL[t.nalichie]}</Pill></Table.Cell>
                <Table.Cell><StageRow stages={t.put3d} /></Table.Cell>
                <Table.Cell>
                  <div className="flex flex-col items-start gap-0.5"><Pill color={SOST_COLOR[t.sostoyanie]}>{SOST_LABEL[t.sostoyanie]}</Pill><Reason t={t} />{t.sostoyanie === "model_est" && <StatusPlashka status={statusOf(t)} itog={itogOf(t)} />}</div>
                </Table.Cell>
              </Table.Row>
            )}
          </Table.Body>
        </Table>
        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <p className="text-sm text-tertiary">{rangeText(data.page, data.per_page, data.items.length, data.naideno)}</p>
          {data.stranic > 1 && <PaginationPageDefault page={data.page} total={data.stranic} onPageChange={onPage} />}
        </div>
      </div>

      {/* Телефон: карточки, «Ещё 50» */}
      <div className="flex flex-col md:hidden">
        <div className="flex flex-col gap-3 p-4">
          {rows.map((t) => (
            <RowCard key={t.id} href={productHref(mid, t.id)} label={`${t.nazvanie}: ${SOST_LABEL[t.sostoyanie]}`} className="gap-3 p-4">
              <div className="flex items-center gap-3">
                <Thumb src={t.preview} size={48} />
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-primary">{t.nazvanie}</div>
                  <div className="text-xs text-tertiary">{rub(t.cena)}</div>
                </div>
              </div>
              <div className="flex items-center justify-between gap-2">
                <StageRow stages={t.put3d} />
                <div className="flex flex-col items-end gap-0.5"><Pill color={SOST_COLOR[t.sostoyanie]}>{SOST_LABEL[t.sostoyanie]}</Pill><Reason t={t} />{t.sostoyanie === "model_est" && <StatusPlashka status={statusOf(t)} itog={itogOf(t)} />}</div>
              </div>
            </RowCard>
          ))}
        </div>
        <div className="flex items-center justify-between gap-3 px-4 pb-4">
          <p className="text-sm text-tertiary">{rangeText(1, data.per_page, rows.length, data.naideno)}</p>
          {data.page < data.stranic && <Button size="md" color="secondary" onPress={onMore} className="min-h-11 min-w-28">{`Ещё ${Math.min(data.per_page, data.naideno - rows.length)}`}</Button>}
        </div>
      </div>
    </>
  );
}

/** Тело списка: ошибка · загрузка · «Ничего не найдено» / «Товаров нет» · таблица и карточки. Без своего состояния — отдельно проверяется тестом. */
export function ProductsBody({ mid, data, failed, filtered, rows, onRetry, onReset, onPage, onMore }: {
  mid: number; data: TovaryOtvet | null; failed: boolean; filtered: boolean; rows: Tovar[]; onRetry: () => void; onReset: () => void; onPage: (p: number) => void; onMore: () => void;
}) {
  if (failed && !data) return <div className="p-5"><Failed what="товары" onRetry={onRetry} /></div>;
  if (!data) return <Loading label="Загружаем товары…" />;
  if (data.items.length === 0 && data.page <= 1) {
    return (
      <div className="flex flex-col items-center gap-3 px-5 py-12 text-center">
        <p className="text-md font-semibold text-primary">{filtered ? "Ничего не найдено" : "Товаров нет"}</p>
        <p className="max-w-md text-sm text-tertiary" data-testid="tovarov-net-podskazka">{filtered ? "По этим условиям товаров нет. Сбросьте фильтры или поменяйте поиск." : "Фид ничего не отдал или каталог ещё не выгружался. Загляните во вкладку «Фиды»."}</p>
        {filtered && <Button size="md" color="secondary" onPress={onReset}>Сбросить фильтры</Button>}
      </div>
    );
  }
  return <ProductsTable mid={mid} data={data} rows={rows} onPage={onPage} onMore={onMore} />;
}

export function ProductsList({ mid, feeds, api = realApi, initialFid = "all", now, csv = false }: { mid: number; feeds: Fid[]; api?: Api; initialFid?: string; now?: Date; /** Показать «Скачать список (CSV)» — кнопка только владельцу (ручка CSV сама закрыта входом админа). */ csv?: boolean }) {
  const [query, setQuery] = useState<ListQuery>({ ...DEFAULT_QUERY, fid: feeds.some((f) => f.id === initialFid) ? initialFid : "all" });
  const [text, setText] = useState("");
  const [rows, setRows] = useState<Tovar[]>([]);
  const last = useRef({ page: 0 });

  const { data, failed, busy, reload } = useLoad(() => api.tovary(mid, query), [api, mid, query]);

  // Телефон копит страницы («Ещё 50»), ПК показывает одну: общий список растёт, только если пришла следующая страница подряд.
  useEffect(() => {
    if (!data) return;
    setRows((prev) => (data.page > 1 && data.page === last.current.page + 1 ? [...prev, ...data.items] : data.items));
    last.current.page = data.page;
  }, [data]);

  useEffect(() => {
    const t = setTimeout(() => setQuery((p) => (p.q === text.trim() ? p : { ...p, q: text.trim(), page: 1 })), 350);
    return () => clearTimeout(t);
  }, [text]);

  const reset = () => { setText(""); setQuery(DEFAULT_QUERY); };
  const filtered = isFiltered(query);
  const feedOptions = [{ label: "Фид: все", value: "all" }, ...feeds.map((f, i) => ({ label: `Фид: ${feedName(i, feeds.length).toLowerCase()}`, value: f.id }))];
  const proverkaOptions = [{ label: "Проверка: все", value: "all" }, ...STATUS_ORDER.map((v) => ({ label: `Проверка: ${STATUS_LABEL[v].toLowerCase()}`, value: v }))];

  const filters = (
    <div className="flex flex-col gap-3 md:px-5 md:pt-4">
      <div className="flex flex-col gap-3 md:flex-row md:flex-wrap md:items-center">
        <div className="md:w-72 md:shrink-0"><Input size="md" placeholder="Название или артикул" icon={SearchLg} value={text} onChange={setText} aria-label="Название или артикул" /></div>
        <div className="flex flex-col gap-3 md:flex-row md:flex-wrap">
          <div className="md:w-52"><NativeSelect selectClassName="pr-9 w-full min-w-0" aria-label="Фид" size="md" value={query.fid} onChange={(e) => setQuery((p) => ({ ...p, fid: e.target.value, page: 1 }))} options={feedOptions} /></div>
          <div className="md:w-52"><NativeSelect selectClassName="pr-9 w-full min-w-0" aria-label="Наличие" size="md" value={query.nalichie} onChange={(e) => setQuery((p) => ({ ...p, nalichie: e.target.value as ListQuery["nalichie"], page: 1 }))} options={NAL_OPTIONS} /></div>
          <div className="md:w-52"><NativeSelect selectClassName="pr-9 w-full min-w-0" aria-label="Проверка" size="md" value={query.proverka} onChange={(e) => setQuery((p) => ({ ...p, proverka: e.target.value as ListQuery["proverka"], page: 1 }))} options={proverkaOptions} /></div>
        </div>
      </div>
      <FilterGroup label="Состояние" items={SOST_ITEMS} value={query.sostoyanie} onChange={(v) => setQuery((p) => ({ ...p, sostoyanie: v, page: 1 }))} />
    </div>
  );

  const body = <ProductsBody mid={mid} data={data} failed={failed} filtered={filtered} rows={rows} onRetry={reload} onReset={reset} onPage={(p) => setQuery((q) => ({ ...q, page: p }))} onMore={() => setQuery((q) => ({ ...q, page: (data?.page ?? q.page) + 1 }))} />;

  return (
    <div className="flex flex-col gap-4">
      <TableCard.Root size="sm">
        {filters}
        {csv && data && data.naideno > 0 && (
          <div className="flex px-4 pt-4 md:justify-end md:px-5 md:pt-4" data-testid="csv">
            <Button size="md" color="secondary" iconLeading={Download01} href={csvHref(mid, query)} download className="min-h-11 w-full md:min-h-0 md:w-auto">Скачать список (CSV)</Button>
          </div>
        )}
        {data && <div className="px-5 pt-4"><Freshness iso={data.svezhest.tovary} staleAfterH={data.svezhest.tovary_stale_after_h} now={now} /></div>}
        <PathLegend className="px-5 pb-3 pt-4" />
        <div className={cx("transition-opacity", busy && "opacity-70")} aria-busy={busy}>
          {failed && data && <p role="alert" className="note mx-5 mb-3">Не удалось обновить. <Button size="sm" color="link-color" onPress={reload}>Повторить</Button></p>}
          {body}
        </div>
      </TableCard.Root>
    </div>
  );
}
