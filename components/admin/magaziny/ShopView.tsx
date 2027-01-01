"use client";

// Магазин: шапка (имя, статус, «Сайт ↗»), 5 чисел и две вкладки — «Товары» и «Фиды» (вкладка — в адресе `?tab=`).
// Зачем числа: «сколько активных, в наличии, с готовой моделью» — по ним решают, чинить ли магазин (наличие «нет данных», если фид его не отдаёт; «Не годен» без акцента — это в основном архив и пропавшие из фида); «Фиды» — здоровье загрузки каталога.

import { useRouter, useSearchParams } from "next/navigation";
import { HelpCircle } from "@untitledui/icons";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { TabList, TabPanel, Tabs } from "@/components/application/tabs/tabs";
import { ExternalButton, Failed, Freshness, TABS_44, Loading, PageHead, Pill, StampText, StatusPills, Stats, useLoad } from "@/components/admin/magaziny/bits";
import { ProductsList } from "@/components/admin/magaziny/ProductsList";
import { isNotFound, realApi, type Api } from "@/components/admin/magaziny/api";
import { noCatalogSnapshot } from "@/components/admin/magaziny/ShopsView";
import { ITOG_COLOR, ITOG_LABEL, SHOPS_HREF, feedHref, feedName, num, numOrNone, prinyatoNote, runStamp, safeUrl, stampOf } from "@/components/admin/magaziny/model";
import type { FidyOtvet, Magazin, MagaziniOtvet, Svezhest } from "@/contracts/magaziny";

export type ShopTab = "tovary" | "fidy";

/** Одна строка вместо кнопки «Принять всё равно» (владелец TG 872): чтобы никто не искал кнопку. */
const FEED_RULE = "Неполный фид берём сразу, что читается; пропавшие товары не удаляем";
/** Подсказка «?» у правила (макет M4, состояние «Фиды»): то же правило полнее — слова макета. */
export const FEED_TIP = "Берём сразу то, что читается; пропавшие из фида товары из каталога не удаляем";
/** Строка под названием магазина в карантине (макет M4, «Фиды»): почему статус жёлтый. */
export const QUARANTINE_LEAD = "фид принят не полностью";

function FeedRule({ className }: { className?: string }) {
  return (
    <div className={className}>
      <div className="flex items-center gap-1.5 text-sm text-tertiary">
        <p data-testid="fid-pravilo">{FEED_RULE}</p>
        <Tooltip title={FEED_TIP} placement="top">
          <TooltipTrigger aria-label="Подсказка" data-testid="fid-podskazka" className="inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center text-fg-quaternary transition duration-200 hover:text-fg-quaternary_hover focus:text-fg-quaternary_hover md:min-h-0 md:min-w-0">
            <HelpCircle className="size-4" />
          </TooltipTrigger>
        </Tooltip>
      </div>
    </div>
  );
}

/** «было 16 774» — сколько принимали при прошлом успешном запуске (поле `bylo` ручки); 0 — сравнивать не с чем. */
const byloText = (f: { bylo: number }): string | null => (f.bylo > 0 ? `было ${num(f.bylo)}` : null);
/** Хвост карточки на телефоне: «(было 16 774 · 74 %)». */
function acceptedTail(f: { bylo: number; dolya_pct: number | null }): string {
  const parts = [byloText(f), f.dolya_pct !== null ? `${Math.round(f.dolya_pct)} %` : null].filter((p): p is string => p !== null);
  return parts.length > 0 ? ` (${parts.join(" · ")})` : "";
}

/** `vtorojNePodklyuchen` — поле ручки (`vtoroj_fid_ne_podklyuchen`): серая строка «Второй фид: не подключён» рисуется по нему, а не по числу фидов. */
export function FeedsList({ mid, feeds, vtorojNePodklyuchen = false }: { mid: number; feeds: FidyOtvet["fidy"]; vtorojNePodklyuchen?: boolean }) {
  if (feeds.length === 0) return <div className="flex flex-col gap-3"><FeedRule /><div className="card"><p className="text-md font-semibold text-primary">Фидов нет</p><p className="mt-1 text-sm text-tertiary" data-testid="fidov-net-podskazka">У магазина пока нет ни одного подключённого фида — выгружать нечего.</p></div></div>;
  const label = (i: number) => feedName(i, feeds.length);
  return (
    <>
      <FeedRule className="mb-3" />
      <div className="hidden md:block">
        <TableCard.Root size="sm">
          <Table aria-label="Фиды магазина" size="sm">
            <Table.Header>
              <Table.Head id="f" isRowHeader label="Фид" />
              <Table.Head id="at" label="Обновлён" />
              <Table.Head id="st" label="Итог" />
              <Table.Head id="n" label="Принято" className="text-right" />
            </Table.Header>
            <Table.Body items={feeds.map((f, i) => ({ ...f, _name: label(i) }))}>
              {(f) => (
                <Table.Row id={f.id} href={feedHref(mid, f.id)}>
                  <Table.Cell className="text-sm font-semibold text-primary"><Table.CellLink href={feedHref(mid, f.id)}>{f._name}</Table.CellLink></Table.Cell>
                  <Table.Cell><StampText stamp={stampOf(f.zagruzhen)} /></Table.Cell>
                  <Table.Cell><Pill color={ITOG_COLOR[f.itog]}>{ITOG_LABEL[f.itog]}</Pill></Table.Cell>
                  <Table.Cell className="text-right tabular-nums">
                    {num(f.prinyato)}
                    {byloText(f) && <div className="text-xs text-tertiary" data-testid="fid-bylo">{byloText(f)}</div>}
                    {f.dolya_pct !== null && <div className="text-xs text-tertiary">{Math.round(f.dolya_pct)} %</div>}
                  </Table.Cell>
                </Table.Row>
              )}
            </Table.Body>
          </Table>
        </TableCard.Root>
      </div>
      <div className="flex flex-col gap-4 md:hidden">
        {feeds.map((f, i) => (
          <RowCard key={f.id} href={feedHref(mid, f.id)} label={`${label(i)}: ${ITOG_LABEL[f.itog]}`} className="gap-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-semibold text-primary">{label(i)}</span>
              <Pill color={ITOG_COLOR[f.itog]}>{ITOG_LABEL[f.itog]}</Pill>
            </div>
            <p className="text-xs text-tertiary">
              <StampText stamp={stampOf(f.zagruzhen)} /> · принято {num(f.prinyato)}{acceptedTail(f)}
            </p>
          </RowCard>
        ))}
      </div>
      {vtorojNePodklyuchen && <p className="mt-3 text-sm text-tertiary" data-testid="vtoroj-fid">Второй фид: не подключён</p>}
    </>
  );
}

export function ShopPage({ shop, feeds, vtorojNePodklyuchen = false, tab, onTab, api, svezhest, now, initialFid, csv = false }: { /** «Скачать список (CSV)» — только владельцу. */ csv?: boolean; shop: Magazin; feeds: FidyOtvet["fidy"]; vtorojNePodklyuchen?: boolean; tab: ShopTab; onTab: (t: ShopTab) => void; api: Api; svezhest: Svezhest; now?: Date; initialFid?: string }) {
  const site = safeUrl(shop.ssylka_sait);
  return (
    <div className="flex flex-col gap-6">
      <PageHead
        back="Магазины" backHref={SHOPS_HREF} title={shop.domain}
        lead={shop.status === "Карантин" ? QUARANTINE_LEAD : undefined}
        tags={<><StatusPills m={shop} /><Pill color="gray">{runStamp(shop.obnovlen)}</Pill></>}
        action={site ? <ExternalButton href={site}>Сайт</ExternalButton> : undefined}
      />
      <Freshness iso={svezhest.fidy} staleAfterH={svezhest.fidy_stale_after_h} now={now} />
      <Stats items={[
        { label: "Товаров", value: num(shop.tovarov) },
        { label: "Активных", value: num(shop.aktivnyh) },
        { label: "В наличии", value: numOrNone(shop.v_nalichii) },
      ]} />
      <Stats items={[
        { label: "Модель есть", value: num(shop.sostoyaniya.model_est), note: prinyatoNote(shop.sostoyaniya) },
        { label: "Годен", value: num(shop.sostoyaniya.goden) },
        { label: "Не годен", value: num(shop.sostoyaniya.ne_goden) },
        { label: "Не нужна", value: num(shop.sostoyaniya.ne_nuzhna) },
      ]} />
      <Tabs selectedKey={tab} onSelectionChange={(k) => onTab(k as ShopTab)}>
        <TabList type="underline" size="md" className={TABS_44} items={[{ id: "tovary", label: "Товары", badge: num(shop.tovarov) }, { id: "fidy", label: "Фиды", badge: shop.fidov }]} aria-label="Разделы магазина" />
        <TabPanel id="tovary" className="pt-4"><ProductsList mid={shop.id} feeds={feeds} api={api} initialFid={initialFid} csv={csv} /></TabPanel>
        <TabPanel id="fidy" className="pt-4"><FeedsList mid={shop.id} feeds={feeds} vtorojNePodklyuchen={vtorojNePodklyuchen} /></TabPanel>
      </Tabs>
    </div>
  );
}

type ShopData = { shops: MagaziniOtvet; feeds: FidyOtvet | null };

/** Ошибка ручки · загрузка · «Магазина нет» / «Снимка каталога ещё нет» · иначе страница магазина. Без своего состояния — отдельно проверяется тестом. */
export function ShopBody({ mid, data, failed, onRetry, tab, onTab, api, initialFid, now, csv = false }: {
  csv?: boolean; mid: number; data: ShopData | null; failed: boolean; onRetry: () => void; tab: ShopTab; onTab: (t: ShopTab) => void; api: Api; initialFid?: string; now?: Date;
}) {
  const head = <PageHead back="Магазины" backHref={SHOPS_HREF} title="Магазин" />;
  if (failed && !data) return <div className="flex flex-col gap-6">{head}<Failed what="магазин" onRetry={onRetry} /></div>;
  if (!data) return <div className="flex flex-col gap-6">{head}<Loading label="Загружаем магазин…" /></div>;
  const shop = data.shops.magaziny.find((m) => m.id === mid);
  if (!shop) {
    const noSnapshot = noCatalogSnapshot(data.shops);
    return (
      <div className="flex flex-col gap-6">
        {head}
        <div className="card">
          <p className="text-md font-semibold text-primary">{noSnapshot ? "Снимка каталога ещё нет" : "Магазина нет"}</p>
          {noSnapshot && <p className="mt-1 text-sm text-tertiary">Магазин появится после первой выгрузки каталога.</p>}
        </div>
      </div>
    );
  }
  return <ShopPage shop={shop} feeds={data.feeds?.fidy ?? []} vtorojNePodklyuchen={data.feeds?.vtoroj_fid_ne_podklyuchen ?? false} tab={tab} api={api} initialFid={initialFid} csv={csv} svezhest={data.shops.svezhest} onTab={onTab} now={now} />;
}

export function ShopView({ mid, api = realApi, csv = false }: { mid: number; api?: Api; csv?: boolean }) {
  const router = useRouter();
  const params = useSearchParams();
  const tab: ShopTab = params.get("tab") === "fidy" ? "fidy" : "tovary";
  const { data, failed, reload } = useLoad<ShopData>(async () => {
    // 404 у фидов — «нет такого магазина» (или снимка нет): это не поломка, экран скажет словами, без «Повторить».
    const [shops, feeds] = await Promise.all([api.magaziny(), api.fidy(mid).catch((e: unknown) => { if (isNotFound(e)) return null; throw e; })]);
    return { shops, feeds };
  }, [api, mid]);
  return (
    <ShopBody mid={mid} data={data} failed={failed} onRetry={reload} tab={tab} api={api} csv={csv} initialFid={params.get("fid") ?? undefined}
      onTab={(t) => router.replace(t === "fidy" ? `/admin/magaziny/${mid}?tab=fidy` : `/admin/magaziny/${mid}`, { scroll: false })} />
  );
}
