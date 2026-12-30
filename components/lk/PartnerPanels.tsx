"use client";

// Вкладки страницы партнёра (Z177-n56, цикл 2 по приёмке a1 29.12): «Доступ» — администратор и сотрудники, «API» — ключи, сообщения о готовности
// и пределы числами, «Договор» — поля карточки и сканы. Только отрисовка по готовым данным (ручки грузит PartnerPage), чтобы проверять тестом отрисовки.
// Чего у базы пока нет — элемент макета остаётся с честной пометкой «скоро: что будет» / «появится позже» — словами владельца, без имён направлений (c5 29.12) (владелец TG 735: ничего не убираем).

import type { ReactNode } from "react";
import { Button } from "@/components/base/buttons/button";
import { Badge, BadgeWithDot } from "@/components/base/badges/badges";
import { RowCard, Table, TableCard } from "@/components/application/table/table";
import { ACT_BTN, ACT_CELL } from "@/components/lk/table-actions";
import type { AccessStaff } from "@/lib/admin/login-access";
import type { PredelyInfo } from "@/lib/admin/predely";
import type { FajlItem } from "@/lib/partner/dogovor-repo";
import { POLYA, POLE_LABEL, type Tekushchee } from "@/lib/partner/dogovor-polya";
import { num } from "@/lib/admin/partners-view";
import { DOGOVOR_STATUS, maskPhone, shortDay, plural, ruDate, sverka } from "@/lib/admin/partner-page";
import { CELI44_H } from "@/components/base/celi44";
import { cx } from "@/utils/cx";

/** Строки «подпись — значение» (настройки списком, правило Д). */
export function Fields({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-secondary rounded-xl bg-primary ring-1 ring-inset ring-secondary">
      {rows.map(([k, v]) => (
        <div key={k} className="flex items-center justify-between gap-4 px-4 py-3 text-sm">
          <dt className="text-tertiary">{k}</dt>
          <dd className="min-w-0 text-right font-semibold text-primary [overflow-wrap:anywhere]">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex min-h-9 items-center justify-between gap-3">
        <div role="heading" aria-level={2} className="text-md font-semibold text-primary">{title}</div>
        {action}
      </div>
      {children}
    </section>
  );
}

/** Элемент макета, данных для которого у базы пока нет: «скоро» и что здесь будет — словами владельца, без имён направлений и заданий (c5, 29.12). */
export function Soon({ what }: { what: string }) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-xl bg-secondary p-4 text-sm" data-testid="skoro">
      <Badge type="pill-color" size="sm" color="gray">скоро</Badge>
      <p className="text-secondary">{what}</p>
    </div>
  );
}

/** Значение поля, которого нет в базе: честная пометка вместо пропуска строки. */
export const Pozzhe = () => <span className="font-normal text-tertiary">появится позже</span>;
const Net = () => <span className="font-normal text-tertiary">нет данных</span>;
const yes = (ok: boolean, t: string, f: string) => <BadgeWithDot type="pill-color" size="sm" color={ok ? "success" : "gray"}>{ok ? t : f}</BadgeWithDot>;


/** «Доступ»: администратор (телефон, код, бот) и таблица сотрудников. Код выдаётся в окне «Вход в кабинет» — на странице его не видно. */
export function DostupPanel({ phone, hasCode, tgBound, staff, onIssue }: { phone: string | null; hasCode: boolean; tgBound: boolean; staff: AccessStaff[] | null; onIssue: () => void }) {
  const admin = staff?.find((s) => s.role === "admin" && s.active) ?? null;
  const codeBtn = (m: AccessStaff) => (
    <Button size="sm" color="secondary" className={ACT_BTN} onPress={onIssue} isDisabled={!m.active || !m.phone} aria-label={`${m.hasCode ? "Новый код" : "Выдать код"}: ${m.name ?? m.roleLabel}`}>
      {m.hasCode ? "Новый код" : "Выдать код"}
    </Button>
  );

  return (
    <div className="flex flex-col gap-6">
      <Section title="Администратор" action={<Button size="sm" color="secondary" onPress={onIssue}>Выдать код</Button>}>
        <Fields
          rows={[
            ["Телефон", phone ? maskPhone(phone) : "—"],
            ["Постоянный код", yes(hasCode, admin?.codeAt ? `выдан ${shortDay(admin.codeAt)}` : "выдан", "нет")],
            ["Бот", yes(tgBound, "подключён", "нет")],
          ]}
        />
      </Section>
      <Section title="Сотрудники">
        {staff === null ? (
          <p role="alert" className="text-sm text-tertiary">Список сотрудников не загрузился — обновите страницу.</p>
        ) : staff.length === 0 ? (
          <p className="text-sm text-tertiary">Сотрудников нет — их заводит администратор партнёра в разделе «Компания».</p>
        ) : (
          <>
            <div className="hidden xl:block">
              <TableCard.Root size="sm">
                <Table aria-label="Сотрудники партнёра" size="sm">
                  <Table.Header>
                    <Table.Head id="name" isRowHeader label="Сотрудник" />
                    <Table.Head id="role" label="Роль" />
                    <Table.Head id="phone" label="Телефон" />
                    <Table.Head id="code" label="Код" />
                    <Table.Head id="vhod" label="Вход" />
                    <Table.Head id="act" label="" />
                  </Table.Header>
                  <Table.Body items={staff}>
                    {(m) => (
                      <Table.Row id={m.id}>
                        <Table.Cell className="font-semibold text-primary">{m.name ?? "—"}{m.active ? "" : " · отключён"}</Table.Cell>
                        <Table.Cell>{m.roleLabel}</Table.Cell>
                        <Table.Cell className="tabular-nums">{m.phone ? maskPhone(m.phone) : "—"}</Table.Cell>
                        <Table.Cell>{m.hasCode ? `есть · ${shortDay(m.codeAt)}` : "нет"}</Table.Cell>
                        <Table.Cell><Net /></Table.Cell>
                        <Table.Cell className={ACT_CELL}>{codeBtn(m)}</Table.Cell>
                      </Table.Row>
                    )}
                  </Table.Body>
                </Table>
              </TableCard.Root>
            </div>
            <div className="flex flex-col gap-3 xl:hidden">
              {staff.map((m) => (
                <RowCard key={m.id} label={m.name ?? m.roleLabel} className="gap-2">
                  <div className="flex items-center justify-between gap-3 text-sm">
                    <span className="font-semibold text-primary">{m.name ?? "—"}</span>
                    <span className="text-secondary">{m.roleLabel}</span>
                  </div>
                  <div className="flex items-center justify-between gap-3 text-sm text-secondary">
                    <span className="tabular-nums">{m.phone ? maskPhone(m.phone) : "—"}</span>
                    <span>код: {m.hasCode ? `есть · ${shortDay(m.codeAt)}` : "нет"}</span>
                  </div>
                  <div className="flex items-center justify-between gap-3 text-sm text-secondary">
                    <span>вход: <Net /></span>
                    {codeBtn(m)}
                  </div>
                </RowCard>
              ))}
            </div>
          </>
        )}
        <p className="text-sm text-tertiary">«Вход» — когда сотрудник последний раз входил: появится позже.</p>
      </Section>
    </div>
  );
}

/** Строка «зачем» под заголовком вкладки «Подключение сайта» (владелец TG 870: заголовок + «зачем»). */
export const PODKL_ZACHEM = "Как сайт партнёра сам присылает планировки: чем он входит (ключи), куда ему сообщаем о готовности и сколько можно присылать — чтобы понять, почему у партнёра не уходят планировки.";

/** «Подключение сайта» (адрес ?tab=api): ключи, сообщения о готовности, пределы числами (своё значение партнёра или «по умолчанию»). */
export function ApiPanel({ predely, onEdit }: { predely: PredelyInfo | null; onEdit: () => void }) {
  const own = (v: number | null) => (v === null ? " · по умолчанию" : "");
  return (
    <div className="flex flex-col gap-6">
      <div>
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Подключение сайта</div>
        <p className="mt-1 text-sm text-tertiary" data-testid="zachem">{PODKL_ZACHEM}</p>
      </div>
      <Section title="Ключи">
        {predely && <Fields rows={[["Действующих ключей", `${num(predely.activeKeys)} из ${num(predely.now.keys)}`]]} />}
        <Soon what="Таблица ключей партнёра: название, когда начал работать, чей, последний запрос — чтобы видеть, каким ключом шлёт сайт партнёра." />
      </Section>
      <Section title="Сообщения о готовности">
        <Soon what="Адрес, на который сайт партнёра получает «планировка готова», и ответ на последнее сообщение — чтобы сразу видеть, если сайт партнёра их не принимает." />
      </Section>
      <Section title="Пределы" action={<Button size="sm" color="secondary" onPress={onEdit}>Изменить</Button>}>
        {predely ? (
          <Fields
            rows={[
              ["Загрузок сразу", `${num(predely.now.concurrent)}${own(predely.own.concurrent)}`],
              ["Ключей", `${num(predely.now.keys)}${own(predely.own.keys)}`],
              ["Запросов за 10 мин", predely.now.rate10 === null ? "без предела" : `${num(predely.now.rate10)}${own(predely.own.rate10)}`],
            ]}
          />
        ) : (
          <p role="alert" className="text-sm text-tertiary">Пределы не загрузились — обновите страницу.</p>
        )}
      </Section>
    </div>
  );
}

/** «Договор»: поля карточки партнёра (то, что идёт в счёт и УПД), сканы со ссылкой на файл и сверка последнего скана. */
export function DogovorPanel({ partnerId, tekushchee, faily, fallback, onEdit }: {
  partnerId: string; tekushchee: Tekushchee | null; faily: FajlItem[] | null; fallback: { no: string; date: string }; onEdit: () => void;
}) {
  const val = (k: (typeof POLYA)[number]): ReactNode => {
    const v = tekushchee ? tekushchee[k] : k === "nomer" ? fallback.no || null : k === "data" ? fallback.date || null : null;
    if (v === null || v === "") return "—";
    return k === "data" ? ruDate(v) : v;
  };
  const top = faily?.[0] ?? null;
  const sv = top ? sverka(top.stroki, top.podpisan) : null;
  const scanHref = (f: FajlItem) => `/api/admin/partners/${encodeURIComponent(partnerId)}/dogovor/${f.id}`;
  return (
    <div className="flex flex-col gap-6">
      <Section title="Договор" action={<Button size="sm" color="secondary" onPress={onEdit}>Изменить</Button>}>
        <Fields
          rows={[
            ...POLYA.map((k): [string, ReactNode] => [POLE_LABEL[k], val(k)]),
            ["ЭДО", <Pozzhe key="edo" />],
            ["Цена (ступень)", <Pozzhe key="cena" />],
          ]}
        />
      </Section>
      <Section title="Скан" action={<Button size="sm" color="secondary" onPress={onEdit}>Загрузить скан</Button>}>
        {faily === null ? (
          <p role="alert" className="text-sm text-tertiary">Сканы не загрузились — обновите страницу.</p>
        ) : faily.length === 0 ? (
          <p className="text-sm text-tertiary">Скана нет. Загрузите подписанный договор — номер, дату и реквизиты сверим с карточкой.</p>
        ) : (
          <Fields
            rows={[
              ...faily.slice(0, 5).map((f): [string, ReactNode] => [
                `${shortDay(f.uploadedAt)} · ${DOGOVOR_STATUS[f.status]}`,
                f.fileRemoved ? <span className="font-normal text-tertiary">{f.name} · файл убран</span> : <a href={scanHref(f)} download className={cx("text-brand-secondary hover:underline max-sm:inline-flex max-sm:items-center", CELI44_H)}>{f.name}</a>,
              ]),
              ...(sv ? [["Сверка", <span key="sv" className="font-normal text-secondary">{sv}</span>] as [string, ReactNode]] : []),
            ]}
          />
        )}
      </Section>
    </div>
  );
}

/** Счётчик вкладки: «7», без нуля и без «—» (нет данных — без счётчика). */
export const tabBadge = (n: number | null | undefined): string | undefined => (n ? num(n) : undefined);

/** «2 ключа» — для строки «API» в «Обзоре». */
export const keysLine = (n: number) => `${num(n)} ${plural(n, "ключ", "ключа", "ключей")}`;
