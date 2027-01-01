"use client";

// «Каталог → Магазины»: три числа в шапке (товаров · модель есть · требуют внимания) и список магазинов. Строка и карточка ведут в магазин.
// Зачем: «где каталог не обновился или сжался» видно сразу — красное число и статус; «сколько моделей есть» — по магазинам.
// Вид — макет «воздух» M4, состояние spisok (Z4216, план Астры №152): подпись под заголовком, строка «Фидов без магазина нет» (ничего не потерялось),
// таблица на ПК от 1280 px, карточки до 1279 px (в карточке — те же семь показателей, что в строке таблицы). Числа — только из ответа ручки.

import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { Failed, Freshness, Loading, PageHead, StampText, StatusPills, Stats, useLoad } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import { num, prinyatoNote, shopHref, stampOf } from "@/components/admin/magaziny/model";
import type { MagaziniOtvet } from "@/contracts/magaziny";
import { plural } from "@/lib/format/plural";


/** Подпись под заголовком «Магазины» (макет M4). */
export const SHOPS_LEAD = "Фиды, товары и готовность 3D";

/** Строка про фиды без магазина: список — «Фид без магазина: …», ни одного — «Фидов без магазина нет»;
 *  ручка не знает файлов фидов (`null`) или снимка нет — ничего не утверждаем (null): «нет данных» не выдаём за «всё хорошо». */
export function fidyBezMagazinaText(data: MagaziniOtvet): string | null {
  const f = data.fidy_bez_magazina;
  if (f === null || noCatalogSnapshot(data)) return null;
  if (f.length > 0) return `${f.length > 1 ? "Фиды" : "Фид"} без магазина: ${f.map((x) => (x.offerov === 0 ? "пусто" : `${num(x.offerov)} ${plural(x.offerov, "предложение", "предложения", "предложений")}`)).join(" · ")}`;
  return "Фидов без магазина нет";
}

export function ShopsList({ data, now }: { data: MagaziniOtvet; now?: Date }) {
  const { itogo, magaziny } = data;
  // Снимка нет вовсе (конвейер ещё не выгружал): вместо нулей — «нет данных», вместо «Магазинов нет» — «Снимка каталога ещё нет».
  const noSnapshot = noCatalogSnapshot(data);
  const figure = (n: number): string => (noSnapshot ? "нет данных" : num(n));
  const fidyText = fidyBezMagazinaText(data);
  return (
    <div className="flex flex-col gap-6">
      <PageHead title="Магазины" lead={SHOPS_LEAD} />
      <Freshness iso={data.svezhest.fidy} staleAfterH={data.svezhest.fidy_stale_after_h} now={now} />
      <Stats items={[
        { label: "Товаров", value: figure(itogo.tovarov) },
        { label: "Модель есть", value: figure(itogo.model_est), note: noSnapshot ? undefined : prinyatoNote(itogo) },
        { label: "Требуют внимания", value: figure(itogo.trebuyut_vnimaniya), alert: !noSnapshot && itogo.trebuyut_vnimaniya > 0 },
      ]} />

      {fidyText !== null && <p className="text-sm text-tertiary" data-testid="fidy-bez-magazina">{fidyText}</p>}
      {magaziny.length === 0 ? (
        noSnapshot
          ? <div className="card"><p className="text-md font-semibold text-primary">Снимка каталога ещё нет</p><p className="mt-1 text-sm text-tertiary">Список появится после первой выгрузки каталога.</p></div>
          : <div className="card"><p className="text-md font-semibold text-primary">Магазинов нет</p></div>
      ) : (
        <>
          {/* ПК (от 1280 px): таблица */}
          <div className="hidden xl:block">
            <TableCard.Root size="sm">
              <Table aria-label="Магазины" size="sm">
                <Table.Header>
                  <Table.Head id="shop" isRowHeader label="Магазин" />
                  <Table.Head id="n" label="Товаров" className="text-right" />
                  <Table.Head id="akt" label="Активных" className="text-right" />
                  <Table.Head id="nal" label="В наличии" className="text-right" />
                  <Table.Head id="model" label="Модель есть" className="text-right" />
                  <Table.Head id="at" label="Запуск" />
                  <Table.Head id="st" label="Статус" />
                </Table.Header>
                <Table.Body items={magaziny}>
                  {(m) => (
                    <Table.Row id={m.id} href={shopHref(m.id)}>
                      <Table.Cell className="text-sm font-semibold text-primary">
                        <Table.CellLink href={shopHref(m.id)}>{m.domain}</Table.CellLink>
                      </Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{num(m.tovarov)}</Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{num(m.aktivnyh)}</Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{m.v_nalichii === null ? <span className="text-xs font-semibold text-quaternary">нет данных</span> : num(m.v_nalichii)}</Table.Cell>
                      <Table.Cell className="text-right tabular-nums">{num(m.model_est)}<span className="block text-xs text-tertiary">{prinyatoNote(m)}</span></Table.Cell>
                      <Table.Cell>{m.obnovlen ? <StampText stamp={stampOf(m.obnovlen)} /> : <span className="text-xs text-tertiary">нет успеха</span>}</Table.Cell>
                      <Table.Cell><StatusPills m={m} /></Table.Cell>
                    </Table.Row>
                  )}
                </Table.Body>
              </Table>
            </TableCard.Root>
          </div>

          {/* Телефон и планшет (до 1279 px): карточки — те же показатели, что в строке таблицы */}
          <div className="flex flex-col gap-4 xl:hidden" data-testid="shops-cards">
            {magaziny.map((m) => (
              <RowCard key={m.id} href={shopHref(m.id)} label={`${m.domain}: ${m.status}`} className="gap-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-primary">{m.domain}</span>
                  <StatusPills m={m} />
                </div>
                <p className="text-xs text-tertiary">{cardCounts(m)}</p>
                <p className="text-xs text-tertiary">
                  {`модель есть ${num(m.model_est)} (${prinyatoNote(m)}) `}
                  {/* «· запуск 28 дек» — одним куском: на 375 px дата не отрывается от слова */}
                  <span className="inline-flex items-center gap-1 whitespace-nowrap">{"· запуск"} {m.obnovlen ? <StampText stamp={stampOf(m.obnovlen)} /> : <span>нет успеха</span>}</span>
                </p>
              </RowCard>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/** Первая строка карточки магазина (до 1279 px): «23 009 товаров · активных 16 774 · в наличии нет данных» — как колонки таблицы. */
export const cardCounts = (m: MagaziniOtvet["magaziny"][number]): string =>
  `${num(m.tovarov)} ${plural(m.tovarov, "товар", "товара", "товаров")} · активных ${num(m.aktivnyh)} · в наличии ${m.v_nalichii === null ? "нет данных" : num(m.v_nalichii)}`;

/** Снимка каталога нет совсем: ручка отдала пустой список и не знает времени выгрузки. */
export const noCatalogSnapshot = (data: MagaziniOtvet): boolean => data.magaziny.length === 0 && data.svezhest.fidy === null;

/** Ошибка ручки · загрузка · иначе список. Без своего состояния — отдельно проверяется тестом. */
export function ShopsBody({ data, failed, onRetry, now }: { data: MagaziniOtvet | null; failed: boolean; onRetry: () => void; now?: Date }) {
  if (failed && !data) return <div className="flex flex-col gap-6"><PageHead title="Магазины" lead={SHOPS_LEAD} /><Failed what="магазины" onRetry={onRetry} /></div>;
  if (!data) return <div className="flex flex-col gap-6"><PageHead title="Магазины" lead={SHOPS_LEAD} /><Loading label="Загружаем магазины…" /></div>;
  return <ShopsList data={data} now={now} />;
}

export function ShopsView({ api = realApi }: { api?: Api }) {
  const { data, failed, reload } = useLoad(() => api.magaziny(), [api]);
  return <ShopsBody data={data} failed={failed} onRetry={reload} />;
}
