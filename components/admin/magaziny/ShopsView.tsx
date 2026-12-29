"use client";

// «Каталог → Магазины»: три числа в шапке (товаров · модель есть · требуют внимания) и список магазинов. Строка и карточка ведут в магазин.
// Зачем: «где каталог не обновился или сжался» видно сразу — красное число и статус; «сколько моделей есть» — по магазинам.

import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { Failed, Freshness, Loading, PageHead, Pill, StampText, Stats, useLoad } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import { STATUS_COLOR, num, shopHref, stampOf } from "@/components/admin/magaziny/model";
import type { Magazin, MagaziniOtvet } from "@/contracts/magaziny";

const feedsText = (m: Magazin): string | null => (m.fidov > 1 ? `${m.fidov} фида` : null);

export function ShopsList({ data, now }: { data: MagaziniOtvet; now?: Date }) {
  const { itogo, magaziny } = data;
  return (
    <div className="flex flex-col gap-6">
      <PageHead title="Магазины" />
      <Freshness iso={data.svezhest.fidy} staleAfterH={data.svezhest.fidy_stale_after_h} now={now} />
      <Stats items={[
        { label: "Товаров", value: num(itogo.tovarov) },
        { label: "Модель есть", value: num(itogo.model_est) },
        { label: "Требуют внимания", value: num(itogo.trebuyut_vnimaniya), alert: itogo.trebuyut_vnimaniya > 0 },
      ]} />

      {magaziny.length === 0 ? (
        <div className="card"><p className="text-md font-semibold text-primary">Магазинов нет</p></div>
      ) : (
        <>
          {/* ПК: таблица */}
          <div className="hidden md:block">
            <TableCard.Root size="sm">
              <Table aria-label="Магазины" size="sm">
                <Table.Header>
                  <Table.Head id="shop" isRowHeader label="Магазин" />
                  <Table.Head id="n" label="Товаров" className="text-right" />
                  <Table.Head id="model" label="Модель есть" className="text-right" />
                  <Table.Head id="at" label="Обновлён" />
                  <Table.Head id="st" label="Статус" />
                </Table.Header>
                <Table.Body items={magaziny}>
                  {(m) => (
                    <Table.Row id={m.id} href={shopHref(m.id)}>
                      <Table.Cell className="text-sm font-semibold text-primary">
                        <Table.CellLink href={shopHref(m.id)}>{m.domain}</Table.CellLink>
                        {feedsText(m) && <div className="text-xs font-normal text-tertiary">{feedsText(m)}</div>}
                      </Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{num(m.tovarov)}</Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{num(m.model_est)}</Table.Cell>
                      <Table.Cell><StampText stamp={stampOf(m.obnovlen)} /></Table.Cell>
                      <Table.Cell><Pill color={STATUS_COLOR[m.status]}>{m.status}</Pill></Table.Cell>
                    </Table.Row>
                  )}
                </Table.Body>
              </Table>
            </TableCard.Root>
          </div>

          {/* Телефон: карточки */}
          <div className="flex flex-col gap-4 md:hidden">
            {magaziny.map((m) => (
              <RowCard key={m.id} href={shopHref(m.id)} label={`${m.domain}: ${m.status}`} className="gap-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-primary">{m.domain}</span>
                  <Pill color={STATUS_COLOR[m.status]}>{m.status}</Pill>
                </div>
                <p className="flex items-center justify-between gap-2 text-xs text-tertiary">
                  <span>{num(m.tovarov)} · модель есть {num(m.model_est)}</span>
                  <StampText stamp={stampOf(m.obnovlen)} />
                </p>
              </RowCard>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export function ShopsView({ api = realApi }: { api?: Api }) {
  const { data, failed, reload } = useLoad(() => api.magaziny(), [api]);
  if (failed && !data) return <div className="flex flex-col gap-6"><PageHead title="Магазины" /><Failed what="магазины" onRetry={reload} /></div>;
  if (!data) return <div className="flex flex-col gap-6"><PageHead title="Магазины" /><Loading label="Загружаем магазины…" /></div>;
  return <ShopsList data={data} />;
}
