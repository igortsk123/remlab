"use client";

// Вкладка «Журнал» страницы партнёра (Z177-n91б п.1, n56): журнал ОДНОГО партнёра по точному id — ручка a14 `GET /api/admin/zhurnal`
// (Z177-n54е, 4743fba92), а не общий «Журнал просмотров» с поиском по имени («ТЕСТ-Н3» цеплял «ТЕСТ-Н38»).
// «Кто» — как отдаёт ручка (телефон уже замаскирован), нет — «—». Состояния: первая загрузка, ошибка с «Повторить», пусто (своё для каждого вида), список.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { PaginationPageDefault, PaginationPageMinimalCenter } from "@/components/application/pagination/pagination";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { FilterGroup } from "@/components/lk/FilterGroup";
import { num } from "@/lib/admin/partners-view";
import { fmtDateTime } from "@/lib/admin/uploads-view";
import { CELI44_H } from "@/components/base/celi44";
import { cx } from "@/utils/cx";

/** Ответ ручки — повтор контракта a14 (`lib/admin/zhurnal-partnera.ts`, ZhurnalOtvet); здесь только то, что рисуем. */
export type ZhurnalVid = "vse" | "nastrojki" | "prosmotry";
export type ZhurnalStroka = { id: string | number; kogda: string; kto: string | null; chto: string; vid: "prosmotry" | "nastrojki"; podrobno: string | null; zadanie?: string | null };

/** Карточка загрузки из строки «Просмотр» (номер задания целиком — `lib/admin/zhurnal-partnera.ts` `zadanie`). */
export const kartochkaHref = (zadanie: string): string => `/admin/uploads/${encodeURIComponent(zadanie)}`;
// Ссылка стоит отдельно (ячейка «Подробно», строка карточки на телефоне) → на телефоне цель ≥44 по общему правилу (celi44).
const SSYLKA = cx("text-brand-secondary hover:underline max-sm:inline-flex max-sm:items-center", CELI44_H);
const Podrobno = ({ s }: { s: ZhurnalStroka }) =>
  s.zadanie && s.podrobno ? <a href={kartochkaHref(s.zadanie)} className={SSYLKA} aria-label={`Карточка загрузки ${s.podrobno}`}>{s.podrobno}</a> : <>{s.podrobno ?? "—"}</>;
export type ZhurnalOtvet = { items: ZhurnalStroka[]; total: number; page: number; pages: number };

export const ZHURNAL_ZACHEM = "Кто и что менял у этого партнёра — счета, пакет, коды, пределы — и кто открывал его загрузки: чтобы разобраться, откуда взялась цифра или кто выдал доступ.";
export const VIDY: readonly { id: ZhurnalVid; label: string }[] = [
  { id: "vse", label: "Всё" },
  { id: "nastrojki", label: "Настройки" },
  { id: "prosmotry", label: "Просмотры" },
];
const PUSTO: Record<ZhurnalVid, string> = {
  vse: "Записей пока нет — здесь появятся счета, начисления, коды входа и просмотры загрузок партнёра.",
  nastrojki: "Настройки партнёра ещё не меняли — счетов, начислений, кодов и пределов нет.",
  prosmotry: "Загрузки партнёра ещё никто не открывал.",
};

export const zhurnalUrl = (partnerId: string, vid: ZhurnalVid, page: number): string =>
  `/api/admin/zhurnal?partner_id=${encodeURIComponent(partnerId)}&vid=${vid}&page=${page}`;
export const ktoOf = (s: ZhurnalStroka): string => s.kto?.trim() || "—";

/** Заголовок вкладки, «зачем», переключатель вида и список — без запросов (рисуется и в тесте). */
export function ZhurnalSpisok({ data, vid, onVid, onPage }: { data: ZhurnalOtvet; vid: ZhurnalVid; onVid: (v: ZhurnalVid) => void; onPage: (p: number) => void }) {
  const none = data.items.length === 0;
  const from = (data.page - 1) * 20 + 1;
  return (
    <div className="flex flex-col gap-4">
      <FilterGroup label="Что показать" items={VIDY} value={vid} onChange={onVid} />
      {none ? (
        <div className="card" data-testid="zhurnal-pusto"><p className="text-sm text-tertiary">{PUSTO[vid]}</p></div>
      ) : (
        <>
          <div className="hidden xl:block">
            <TableCard.Root size="sm">
              <p className="border-b border-secondary px-5 py-3 text-sm text-tertiary">{`Показано ${num(from)}–${num(from + data.items.length - 1)} из ${num(data.total)}`}</p>
              <Table aria-label="Журнал партнёра" size="sm">
                <Table.Header>
                  <Table.Head id="kogda" isRowHeader label="Когда" />
                  <Table.Head id="kto" label="Кто" />
                  <Table.Head id="chto" label="Что" />
                  <Table.Head id="podrobno" label="Подробно" />
                </Table.Header>
                <Table.Body items={data.items.map((s) => ({ ...s, id: String(s.id) }))}>
                  {(s) => (
                    <Table.Row id={s.id}>
                      <Table.Cell className="whitespace-nowrap text-tertiary">{fmtDateTime(s.kogda)}</Table.Cell>
                      <Table.Cell className="whitespace-nowrap">{ktoOf(s)}</Table.Cell>
                      <Table.Cell>{s.chto}</Table.Cell>
                      <Table.Cell className="text-secondary"><Podrobno s={s} /></Table.Cell>
                    </Table.Row>
                  )}
                </Table.Body>
              </Table>
              {data.pages > 1 && <PaginationPageDefault page={data.page} total={data.pages} onPageChange={onPage} className="px-5 pb-4" />}
            </TableCard.Root>
          </div>
          <div className="flex flex-col gap-3 xl:hidden">
            {data.items.map((s) => (
              <RowCard key={String(s.id)} label={`${s.chto}, ${fmtDateTime(s.kogda)}`} className="gap-1">
                <div className="text-sm font-semibold text-primary">{s.chto}{s.podrobno ? <> · <Podrobno s={s} /></> : null}</div>
                <p className="text-xs text-tertiary">{fmtDateTime(s.kogda)} · {ktoOf(s)}</p>
              </RowCard>
            ))}
            {data.pages > 1 && <PaginationPageMinimalCenter page={data.page} total={data.pages} onPageChange={onPage} />}
          </div>
        </>
      )}
    </div>
  );
}

export function PartnerZhurnal({ partnerId }: { partnerId: string }) {
  const [vid, setVid] = useState<ZhurnalVid>("vse");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ZhurnalOtvet | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async (v: ZhurnalVid, p: number) => {
    const my = ++seq.current;
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch(zhurnalUrl(partnerId, v, p), { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as ZhurnalOtvet;
      if (my === seq.current) setData(d);
    } catch {
      if (my === seq.current) setFailed(true);
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, [partnerId]);
  useEffect(() => { void load(vid, page); }, [load, vid, page]);

  return (
    <div className="flex flex-col gap-4">
      <div>
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Журнал</div>
        <p className="mt-1 text-sm text-tertiary" data-testid="zachem">{ZHURNAL_ZACHEM}</p>
      </div>
      {failed && (
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить журнал</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load(vid, page)}>Повторить</Button>
        </div>
      )}
      {!data && !failed && <div className="flex justify-center py-12"><LoadingIndicator type="line-spinner" size="md" label="Загружаем журнал…" /></div>}
      {data && (
        <div className={busy ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={busy}>
          <ZhurnalSpisok data={data} vid={vid} onVid={(v) => { setVid(v); setPage(1); }} onPage={setPage} />
        </div>
      )}
    </div>
  );
}
