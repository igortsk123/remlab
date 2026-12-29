"use client";

// «Админ → Партнёры» (макет T-20261223-lk-dizajn, кадр 8): таблица на ПК, карточки на телефоне; поиск по названию и фильтр пакета.
// Состояния: загрузка, ошибка с «Повторить», пусто, «ничего не найдено», список. Кнопки «Добавить партнёра» и «Изменить» — когда страница передаёт действия.

import { useCallback, useEffect, useMemo, useState } from "react";
import { SearchLg } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Badge, BadgeWithDot } from "@/components/base/badges/badges";
import { ProgressBarBase } from "@/components/base/progress-indicators/progress-indicators";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { Dropdown } from "@/components/base/dropdown/dropdown";
import type { PartnerItem } from "@/lib/admin/partners";
import { STATUS_LABEL, num, type PartnerStatus } from "@/lib/admin/partners-view";

const STATUS_COLOR: Record<PartnerStatus, "success" | "warning" | "error" | "gray"> = { active: "success", low: "warning", exhausted: "error", stopped: "gray" };

const PACK_OPTIONS = [
  { label: "Все пакеты", value: "all" },
  { label: "Тестовые", value: "test" },
  { label: "Платные", value: "live" },
];

const packLabel = (p: PartnerItem): string => (p.mode === "live" ? "Платный" : "Тестовый");

function StatusBadge({ status }: { status: PartnerStatus }) {
  return (
    <BadgeWithDot type="pill-color" size="sm" color={STATUS_COLOR[status]}>
      {STATUS_LABEL[status]}
    </BadgeWithDot>
  );
}

/** Заявка партнёра на пополнение: видна в строке, пока админ не поднимет пакет. */
function RequestBadge({ p }: { p: PartnerItem }) {
  if (!p.request) return null;
  return (
    <Badge type="pill-color" size="sm" color="brand" className="whitespace-nowrap">
      {p.request.nomer ? `Счёт № ${p.request.nomer} на ${num(p.request.qty)}` : `Заявка на ${num(p.request.qty)}`}
    </Badge>
  );
}

function Left({ p }: { p: PartnerItem }) {
  const share = p.credited > 0 ? Math.min(100, Math.round((p.remaining / p.credited) * 100)) : 0;
  return (
    <div className="flex items-center justify-end gap-2">
      <ProgressBarBase value={share} className="h-1.5 w-10 shrink-0" progressClassName="bg-brand-solid" />
      <span className="whitespace-nowrap tabular-nums text-primary">
        {num(p.remaining)} из {num(p.credited)}
      </span>
    </div>
  );
}

/** Меню «⋯» у партнёра (макет r7 № 3, вариант А): «Начисления» (журнал, «Оплата пришла») и «Остановить доступ…» / «Вернуть доступ». */
function RowMenu({ p, up = false, onAccess, onEdit, onPredely, onStop }: { p: PartnerItem; up?: boolean; onAccess?: (p: PartnerItem) => void; onEdit?: (p: PartnerItem) => void; onPredely?: (p: PartnerItem) => void; onStop?: (p: PartnerItem) => void }) {
  return (
    <Dropdown.Root>
      <Dropdown.DotsButton className="flex size-11 items-center justify-center md:size-8" />
      <Dropdown.Popover className="w-56" placement={up ? "top end" : "bottom end"}>
        <Dropdown.Menu aria-label={`Действия: ${p.name}`}>
          {onAccess && <Dropdown.Item className="min-h-11 md:min-h-0" onAction={() => onAccess(p)}>Вход в кабинет</Dropdown.Item>}
          {onEdit && <Dropdown.Item className="min-h-11 md:min-h-0" onAction={() => onEdit(p)}>Изменить пакет</Dropdown.Item>}
          {onPredely && <Dropdown.Item className="min-h-11 md:min-h-0" onAction={() => onPredely(p)}>Пределы API</Dropdown.Item>}
          <Dropdown.Item className="min-h-11 md:min-h-0" href={`/admin/partners/${encodeURIComponent(p.id)}`}>Начисления</Dropdown.Item>
          <Dropdown.Item className="min-h-11 md:min-h-0" href="/admin/scheta">Выставленные счета</Dropdown.Item>
          {onStop && (
            <Dropdown.Item className="min-h-11 md:min-h-0" onAction={() => onStop(p)}>
              <span className={p.stopped ? "" : "text-error-primary"}>{p.stopped ? "Вернуть доступ" : "Остановить доступ…"}</span>
            </Dropdown.Item>
          )}
        </Dropdown.Menu>
      </Dropdown.Popover>
    </Dropdown.Root>
  );
}

type Props = { onAdd?: () => void; onEdit?: (p: PartnerItem) => void; onAccess?: (p: PartnerItem) => void; onPredely?: (p: PartnerItem) => void; onStop?: (p: PartnerItem) => void; reloadKey?: number; notice?: string | null };

/** Страница партнёра — куда ведут строка и карточка (Z177-n54 п.6); «…» остаётся быстрым путём. */
const partnerHref = (p: PartnerItem) => `/admin/partners/${encodeURIComponent(p.id)}`;

export function PartnersView({ onAdd, onEdit, onAccess, onPredely, onStop, reloadKey = 0, notice = null }: Props) {
  const [items, setItems] = useState<PartnerItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [pack, setPack] = useState("all");
  const [busy, setBusy] = useState(false);

  // При перечитывании (после «Сохранить пакет») старый список остаётся на месте, чтобы не терять место в нём; индикатор — только в первый раз.
  const load = useCallback(async () => {
    setFailed(false);
    setBusy(true);
    try {
      const r = await fetch("/api/admin/partners", { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      setItems(((await r.json()) as { partners: PartnerItem[] }).partners);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (items ?? []).filter((p) => (pack === "all" || p.mode === pack) && (!q || p.name.toLowerCase().includes(q)));
  }, [items, query, pack]);

  const header = (
    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Партнёры</div>
        <p className="mt-1 text-sm text-tertiary">Пакеты планировок: у кого какой размер, сколько осталось и когда закончится</p>
      </div>
      {onAdd && (
        <Button size="md" color="primary" onPress={onAdd} className="w-full md:w-auto min-h-11 md:min-h-0">
          Добавить партнёра
        </Button>
      )}
    </div>
  );

  if (failed && items === null) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить партнёров</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button className="min-h-11 md:min-h-0" size="md" color="secondary" onPress={() => void load()}>
            Повторить
          </Button>
        </div>
      </div>
    );
  }

  if (items === null) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем партнёров…" />
        </div>
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="card flex flex-col items-start gap-2">
          <p className="text-md font-semibold text-primary">Партнёров пока нет</p>
          <p className="text-sm text-tertiary">Добавьте первого — ему сразу откроется тестовый пакет.</p>
        </div>
      </div>
    );
  }

  const filters = (
    <div className="flex flex-col gap-3 md:flex-row md:px-5 md:py-4">
      <Input inputClassName="min-h-11 md:min-h-0" size="md" placeholder="Название партнёра" icon={SearchLg} value={query} onChange={setQuery} wrapperClassName="md:w-60" aria-label="Название партнёра" />
      <div className="md:w-48"><NativeSelect selectClassName="pr-9" aria-label="Пакет" size="md" value={pack} onChange={(e) => setPack(e.target.value)} options={PACK_OPTIONS} /></div>
    </div>
  );

  const none = shown.length === 0;
  return (
    <div className="flex flex-col gap-6">
      {header}
      {failed && (
        <p role="alert" className="note">
          Не удалось обновить список. <Button className="min-h-11 md:min-h-0" size="sm" color="link-color" onPress={() => void load()}>Повторить</Button>
        </p>
      )}
      {notice && (
        <p role="status" className="note">
          {notice}
        </p>
      )}

      <div className={busy ? "flex flex-col gap-6 opacity-70 transition-opacity" : "flex flex-col gap-6 transition-opacity"} aria-busy={busy}>
      {/* ПК: таблица */}
      <div className="hidden md:block">
        <TableCard.Root size="sm">
          <div className="flex flex-col gap-1 border-b border-secondary px-5 py-4">
            <div className="flex items-center gap-2">
              <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Все партнёры</div>
              <Badge type="modern" color="gray" size="sm">{items.length}</Badge>
            </div>
            <p className="text-sm text-tertiary">Показано {none ? 0 : `1–${shown.length}`} из {items.length}</p>
          </div>
          {filters}
          {none ? (
            <p className="px-5 pb-8 pt-4 text-sm text-tertiary">Ничего не найдено — измените название или пакет.</p>
          ) : (
            <Table aria-label="Партнёры" size="sm">
              <Table.Header>
                <Table.Head id="name" isRowHeader label="Партнёр" />
                <Table.Head id="pack" label="Пакет" className="px-3" />
                <Table.Head id="size" label="Размер" className="px-3 text-right" />
                <Table.Head id="left" label="Осталось" className="px-3 text-right" />
                <Table.Head id="enough" label="Хватит на" className="px-3" />
                <Table.Head id="status" label="Статус" className="px-3" />
                <Table.Head id="mail" label="Письмо" tooltip="Письмо партнёру, когда в пакете останется 15 %" className="px-3" />
                <Table.Head id="act" label="" className="px-3" />
              </Table.Header>
              <Table.Body items={shown}>
                {(p) => (
                  <Table.Row id={p.id} href={partnerHref(p)}>
                    <Table.Cell className="font-semibold text-primary">
                      <span className="block max-w-48 truncate" title={p.name}>{p.name}</span>
                      {p.request && <span className="mt-1 block"><RequestBadge p={p} /></span>}
                    </Table.Cell>
                    <Table.Cell className="px-3 text-tertiary">{packLabel(p)}</Table.Cell>
                    <Table.Cell className="px-3 text-right tabular-nums text-tertiary">{num(p.size)}</Table.Cell>
                    <Table.Cell className="px-3"><Left p={p} /></Table.Cell>
                    <Table.Cell className="whitespace-nowrap px-3 text-secondary">{p.left}</Table.Cell>
                    <Table.Cell className="px-3"><StatusBadge status={p.status} /></Table.Cell>
                    <Table.Cell className="whitespace-nowrap px-3 text-tertiary">{p.mail}</Table.Cell>
                    <Table.Cell className="whitespace-nowrap px-3 pr-4 text-right">
                      <div className="flex items-center justify-end">
                        <RowMenu p={p} onAccess={onAccess} onEdit={onEdit} onPredely={onPredely} onStop={onStop} />
                      </div>
                    </Table.Cell>
                  </Table.Row>
                )}
              </Table.Body>
            </Table>
          )}
        </TableCard.Root>
      </div>

      {/* Телефон: карточки */}
      <div className="flex flex-col gap-4 md:hidden">
        {filters}
        {none && <p className="text-sm text-tertiary">Ничего не найдено — измените название или пакет.</p>}
        {shown.map((p) => (
          <RowCard key={p.id} label={p.name} href={partnerHref(p)}>
            <div className="flex items-center justify-between gap-3">
              <div role="heading" aria-level={2} className="min-w-0 text-md font-semibold text-primary [overflow-wrap:anywhere]" data-testid="partner-card-name">{p.name}</div>
              <span className="shrink-0" data-testid="partner-card-status"><StatusBadge status={p.status} /></span>
            </div>
            {p.request && <div><RequestBadge p={p} /></div>}
            <Row k="Пакет" v={`${packLabel(p)} · ${num(p.size)}`} />
            <div className="flex items-center justify-between gap-3 text-sm">
              <span className="text-tertiary">Осталось</span>
              <Left p={p} />
            </div>
            <Row k="Хватит примерно на" v={p.left} />
            <Row k="Письмо при 15 %" v={p.mail} />
            {(onEdit || onAccess) && (
              <div className="mt-2 flex gap-2">
                {onEdit && (
                  <Button size="md" color="secondary" className="min-h-11 flex-1" onPress={() => onEdit(p)} aria-label={`Изменить пакет: ${p.name}`}>
                    Изменить
                  </Button>
                )}
                {onAccess && (
                  <Button size="md" color="secondary" className="min-h-11 flex-1" onPress={() => onAccess(p)} aria-label={`Вход в кабинет: ${p.name}`}>
                    Вход
                  </Button>
                )}
                <RowMenu p={p} up onPredely={onPredely} onStop={onStop} />
              </div>
            )}
          </RowCard>
        ))}
      </div>
      </div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-center justify-between gap-3 text-sm">
      <span className="text-tertiary">{k}</span>
      <span className="font-semibold text-primary">{v}</span>
    </div>
  );
}
