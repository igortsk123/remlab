"use client";

// «Компания» партнёра (Z139, макет z139/maket-1): реквизиты для счёта и УПД и сотрудники. ПК — карточки и таблица, 375×667 — карточки друг под другом.
// Сотрудник = телефон + имя + роль («Администратор» — всё; «Бухгалтер» — деньги и просмотр заданий, права — `lib/access/roles.ts`). Не удаляем, а останавливаем вход; себя и последнего администратора остановить нельзя.
// Бухгалтеру раздела нет (меню его скрывает; страница на прямой адрес — «только администратор»).

import { useCallback, useEffect, useState } from "react";
import { CloseButton } from "@/components/base/buttons/close-button";
import { Button } from "@/components/base/buttons/button";
import { Badge } from "@/components/base/badges/badges";
import { Input } from "@/components/base/input/input";
import { Dropdown } from "@/components/base/dropdown/dropdown";
import { Checkbox } from "@/components/base/checkbox/checkbox";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { ROLE_LABEL, STAFF_NAME_MAX, type Company, type StaffRole } from "@/lib/lk/company-view";
import { NewKeyDialog, ShownDialog, call, type KeyOwner, type Shown } from "@/components/lk/KeyDialogs";
import type { CompanyData, StaffItem } from "@/lib/lk/company";
import { fmtStamp } from "@/lib/lk/plans-view";
import { DLG_ACTIONS } from "@/components/lk/dialog-actions";
import { rlCode } from "@/lib/subscription/naznachenie";

type Data = CompanyData & { meId: number | null };

const ERRORS: Record<string, string> = {
  bad_name: "Проверьте название: от 2 до 150 знаков.",
  bad_inn: "ИНН не подходит: 10 цифр у организации или 12 у ИП, с верными контрольными цифрами.",
  bad_kpp: "КПП — 9 цифр, и только у организации (ИНН из 10 цифр).",
  bad_ogrn: "ОГРН не подходит: 13 цифр у организации, 15 у ИП (ОГРНИП), с верной контрольной цифрой.",
  bad_address: "Юридический адрес — от 5 до 300 знаков.",
  bad_phone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  phone_taken: "Этот номер уже подключён — у вас или у другой компании. Один номер — одна компания.",
  bad_role: "Выберите роль.",
  too_many: "В компании уже 20 человек — это предел. Остановите тех, кому вход не нужен.",
  self: "Себя остановить нельзя — попросите другого администратора.",
  last_admin: "Это последний администратор: сначала назначьте другого.",
  forbidden_role: "Раздел «Компания» — только для администратора.",
  forbidden_perm: "Это действие вам не разрешено.",
  company_stopped: "Работа с вашей компанией остановлена: изменения недоступны.",
  rate: "Слишком часто. Подождите немного.",
  server: "Не получилось. Попробуйте ещё раз.",
};

async function send(url: string, body: unknown): Promise<{ data: Data } | { error: string }> {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.status === 401) {
      window.location.assign("/lk/vhod");
      return { error: "server" };
    }
    const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
    return r.ok ? { data: j as unknown as Data } : { error: String(j.error ?? "server") };
  } catch {
    return { error: "server" };
  }
}

export function CompanyView() {
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);
  const [denied, setDenied] = useState(false);
  const [edit, setEdit] = useState(false);
  const [add, setAdd] = useState(false);
  const [keyFor, setKeyFor] = useState<KeyOwner | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const r = await fetch("/api/lk/company", { cache: "no-store" });
      if (r.status === 401) {
        window.location.assign("/lk/vhod");
        return;
      }
      if (r.status === 403) {
        setDenied(true);
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      setData((await r.json()) as Data);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const header = (
    <div>
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Компания</div>
      <p className="mt-1 text-sm text-tertiary">Реквизиты для счетов и закрывающих документов (УПД) и те, кто входит в кабинет</p>
    </div>
  );

  if (denied)
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card">
          <p className="text-md font-semibold text-primary">Раздел только для администратора</p>
          <p className="mt-1 text-sm text-tertiary">Бухгалтеру доступны счета и история. Реквизиты и сотрудников меняет администратор компании.</p>
        </div>
      </div>
    );
  if (failed && !data)
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      </div>
    );
  if (!data)
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем…" />
        </div>
      </div>
    );

  const c = data.company;
  const active = data.staff.filter((s) => s.active).length;
  const done = (d: Data, text: string) => {
    setData(d);
    setNote({ ok: true, text });
  };

  return (
    <div className="flex flex-col gap-6">
      {header}
      {note && (
        <p role={note.ok ? "status" : "alert"} className={`text-sm font-medium ${note.ok ? "text-success-primary" : "text-error-primary"}`}>{note.text}</p>
      )}

      <section aria-label="Реквизиты" className="card flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-md font-semibold text-primary">Реквизиты</h2>
          <Button size="md" color="secondary" onPress={() => setEdit(true)}>Изменить</Button>
        </div>
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 text-sm md:grid-cols-2">
          <Fact k="Название" v={c.name} />
          <Fact k="Код партнёра" v={rlCode(data.code)} mono hint="Назовите его, когда пишете нам, и укажите в платёжке" />
          <Fact k="ИНН / КПП" v={c.inn ? `${c.inn}${c.kpp ? ` / ${c.kpp}` : ""}` : ""} />
          <Fact k="ОГРН" v={c.ogrn} />
          <div className="md:col-span-2"><Fact k="Юридический адрес" v={c.address} /></div>
        </dl>
        {data.missing.length === 0 ? (
          <p className="text-sm font-medium text-success-primary">✓ Для счёта и УПД нужны название, ИНН, КПП, ОГРН и адрес. Всё заполнено.</p>
        ) : (
          <p role="status" className="text-sm font-medium text-warning-primary">Для счёта и УПД не хватает: {data.missing.join(", ")}.</p>
        )}
      </section>

      <section aria-label="Сотрудники" className="card flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-md font-semibold text-primary">Сотрудники · {data.staff.length}</h2>
          <Button size="md" color="primary" onPress={() => setAdd(true)}>Добавить сотрудника</Button>
        </div>
        <ul className="flex flex-col divide-y divide-secondary rounded-lg border border-secondary">
          {data.staff.map((s) => (
            <StaffRow key={s.id} s={s} me={s.id === data.meId} onChanged={(d, t) => done(d, t)} onError={(e) => setNote({ ok: false, text: ERRORS[e] ?? ERRORS.server! })} onNote={(text) => setNote({ ok: true, text })} onKey={() => setKeyFor({ id: s.id, name: s.name ?? s.phone ?? "агент" })} active={active} />
          ))}
        </ul>
        <p className="text-sm text-tertiary">
          <b className="font-semibold text-secondary">Администратор</b> — всё, включая ключи и сотрудников. <b className="font-semibold text-secondary">Бухгалтер</b> — деньги: лимит, история, отчёт, счета и подписка; задания только смотрит, ключей и сотрудников не видит. <b className="font-semibold text-secondary">Агент</b> — загружает планировки и видит только свои задания; денег и ключей компании не видит.
        </p>
      </section>

      <EditDialog open={edit} company={c} onClose={() => setEdit(false)} onSaved={(d) => { setEdit(false); done(d, "Реквизиты сохранены."); }} />
      <NewKeyDialog
        open={keyFor !== null}
        staff={keyFor}
        onClose={() => setKeyFor(null)}
        onCreated={(key) => { setKeyFor(null); setShown({ kind: "key", value: key }); }}
      />
      <ShownDialog shown={shown} onClose={() => setShown(null)} />
      <AddDialog open={add} onClose={() => setAdd(false)} onAdded={(d) => { setAdd(false); done(d, "Сотрудник добавлен: он войдёт по своему номеру."); }} />
    </div>
  );
}

function Fact({ k, v, mono, hint }: { k: string; v: string; mono?: boolean; hint?: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-tertiary">{k}</dt>
      <dd className={`font-semibold text-primary ${mono ? "font-mono" : ""}`}>{v || <span className="font-normal text-quaternary">не заполнено</span>}</dd>
      {hint && <dd className="text-xs text-tertiary">{hint}</dd>}
    </div>
  );
}

/** Что агенту разрешено — одной строкой под именем. */
const agentCan = (s: StaffItem): string => (s.canTry || s.canApi ? [s.canTry && "загрузка на сайте и в кабинете", s.canApi && "отправка из своей программы"].filter(Boolean).join(", ") : "загрузка выключена");

function StaffRow({ s, me, active, onChanged, onError, onNote, onKey }: { s: StaffItem; me: boolean; active: number; onChanged: (d: Data, text: string) => void; onError: (e: string) => void; onNote: (text: string) => void; onKey: () => void }) {
  const others = (["admin", "accountant", "agent"] as const).filter((r) => r !== s.role);
  async function act(body: Record<string, unknown>, text: string) {
    const r = await send(`/api/lk/staff/${s.id}`, body);
    if ("data" in r) onChanged(r.data, text);
    else onError(r.error);
  }
  async function revokeCode() {
    const r = await call<{ had: boolean }>(`/api/lk/staff/${s.id}/code`, { method: "POST" });
    if (!r.ok) onError(r.error);
    else onNote(r.data.had ? "Постоянный код отозван: прежние входы закрыты, вход кодом из бота остаётся." : "Постоянного кода у сотрудника не было.");
  }
  return (
    <li className="flex items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-sm font-semibold text-primary">{s.name ?? s.phone ?? "—"}</span>
          {me && <Badge size="sm" type="pill-color" color="brand">это вы</Badge>}
          {!s.active && <Badge size="sm" type="pill-color" color="gray">остановлен</Badge>}
        </div>
        <p className="mt-0.5 text-sm text-tertiary">
          {s.name ? `${s.phone ?? ""} · ` : ""}{ROLE_LABEL[s.role]}
          {s.active && s.lastLogin ? ` · вход ${fmtStamp(s.lastLogin)}` : ""}
          {s.role === "agent" && <span className="block">{agentCan(s)}</span>}
        </p>
      </div>
      <Dropdown.Root>
        <Dropdown.DotsButton className="flex size-11 items-center justify-center md:size-8" />
        <Dropdown.Popover className="w-72" placement="bottom end">
          <Dropdown.Menu aria-label={`Действия: ${s.name ?? s.phone ?? "сотрудник"}`}>
            {s.active && others.map((r) => <Dropdown.Item key={r} onAction={() => void act({ role: r }, `Роль изменена: ${ROLE_LABEL[r]}.`)}>Сменить роль на «{ROLE_LABEL[r]}»</Dropdown.Item>)}
            {s.active && s.role === "agent" && (
              <Dropdown.Item onAction={() => void act({ canTry: !s.canTry }, s.canTry ? "Загрузка выключена." : "Загрузка разрешена.")}>{s.canTry ? "Запретить загрузку планировок" : "Разрешить загрузку планировок"}</Dropdown.Item>
            )}
            {s.active && s.role === "agent" && (
              <Dropdown.Item onAction={() => void act({ canApi: !s.canApi }, s.canApi ? "Отправка из программы выключена: личные ключи не работают." : "Отправка из программы разрешена: можно выдать личный ключ.")}>{s.canApi ? "Запретить отправку из программы" : "Разрешить отправку из программы"}</Dropdown.Item>
            )}
            {s.active && s.role === "agent" && s.canApi && <Dropdown.Item onAction={onKey}>Выдать личный ключ для программы</Dropdown.Item>}
            {s.active && <Dropdown.Item onAction={() => void revokeCode()}>Отозвать постоянный код</Dropdown.Item>}
            {s.active ? (
              <Dropdown.Item onAction={() => void act({ active: false }, "Вход остановлен.")}>
                <span className={me || (s.role === "admin" && active < 2) ? "" : "text-error-primary"}>Остановить вход</span>
              </Dropdown.Item>
            ) : (
              <Dropdown.Item onAction={() => void act({ active: true }, "Вход возвращён.")}>Вернуть вход</Dropdown.Item>
            )}
          </Dropdown.Menu>
        </Dropdown.Popover>
      </Dropdown.Root>
    </li>
  );
}

function Shellx({ open, title, sub, onClose, children }: { open: boolean; title: string; sub?: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label={title}>
          <div className="flex flex-col gap-4 p-5 sm:p-6">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{title}</div>
                {sub && <p className="mt-0.5 text-sm text-tertiary">{sub}</p>}
              </div>
              <CloseButton size="md" label="Закрыть" slot={null} onPress={onClose} className="-mr-2 -mt-2 shrink-0" />
            </div>
            {children}
          </div>
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function EditDialog({ open, company, onClose, onSaved }: { open: boolean; company: Company; onClose: () => void; onSaved: (d: Data) => void }) {
  return (
    <Shellx open={open} title="Реквизиты компании" sub="Для счёта и УПД" onClose={onClose}>
      {open && <EditForm key={JSON.stringify(company)} company={company} onClose={onClose} onSaved={onSaved} />}
    </Shellx>
  );
}

function EditForm({ company, onClose, onSaved }: { company: Company; onClose: () => void; onSaved: (d: Data) => void }) {
  const [f, setF] = useState(company);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof Company) => (v: string) => { setF((p) => ({ ...p, [k]: v })); setError(null); };
  const field = (code: string) => (error === code ? ERRORS[code] : undefined);
  async function save() {
    setBusy(true);
    const r = await send("/api/lk/company", f);
    setBusy(false);
    if ("data" in r) onSaved(r.data);
    else setError(r.error);
  }
  return (
    <form noValidate className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <Input label="Название" placeholder="ООО «Ромашка»" value={f.name} onChange={set("name")} isInvalid={error === "bad_name"} hint={field("bad_name")} />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Input label="ИНН" inputMode="numeric" placeholder="10 или 12 цифр" value={f.inn} onChange={set("inn")} isInvalid={error === "bad_inn"} hint={field("bad_inn")} />
        <Input label="КПП" inputMode="numeric" placeholder="9 цифр (у ИП нет)" value={f.kpp} onChange={set("kpp")} isInvalid={error === "bad_kpp"} hint={field("bad_kpp")} />
      </div>
      <Input label="ОГРН" inputMode="numeric" placeholder="13 цифр; у ИП — ОГРНИП, 15" value={f.ogrn} onChange={set("ogrn")} isInvalid={error === "bad_ogrn"} hint={field("bad_ogrn")} />
      <Input label="Юридический адрес" placeholder="Индекс, область, город, улица, дом" value={f.address} onChange={set("address")} isInvalid={error === "bad_address"} hint={field("bad_address")} />
      {error && !["bad_name", "bad_inn", "bad_kpp", "bad_ogrn", "bad_address"].includes(error) && <p role="alert" className="text-sm font-medium text-error-primary">{ERRORS[error] ?? ERRORS.server}</p>}
      <div className={DLG_ACTIONS}>
        <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Отмена</Button>
        <Button type="submit" size="md" color="primary" isLoading={busy} className="w-full sm:w-auto">Сохранить</Button>
      </div>
    </form>
  );
}

function AddDialog({ open, onClose, onAdded }: { open: boolean; onClose: () => void; onAdded: (d: Data) => void }) {
  return (
    <Shellx open={open} title="Добавить сотрудника" sub="Он войдёт в кабинет по своему номеру: код придёт в Telegram-бота" onClose={onClose}>
      {open && <AddForm onClose={onClose} onAdded={onAdded} />}
    </Shellx>
  );
}

function AddForm({ onClose, onAdded }: { onClose: () => void; onAdded: (d: Data) => void }) {
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<StaffRole>("accountant");
  const [canTry, setCanTry] = useState(true);
  const [canApi, setCanApi] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true);
    const r = await send("/api/lk/staff", { phone, name, role, ...(role === "agent" ? { canTry, canApi } : {}) });
    setBusy(false);
    if ("data" in r) onAdded(r.data);
    else setError(r.error);
  }
  const phoneErr = error === "bad_phone" || error === "phone_taken" ? ERRORS[error] : undefined;
  return (
    <form noValidate className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <Input label="Телефон" type="tel" inputMode="tel" placeholder="+7 900 123-45-67" value={phone} onChange={(v) => { setPhone(v); setError(null); }} isInvalid={phoneErr !== undefined} hint={phoneErr ?? "Один номер — одна компания. Если номер уже у другой компании, мы скажем об этом."} />
      <Input label="Имя (необязательно)" placeholder="Как к нему обращаться" maxLength={STAFF_NAME_MAX} value={name} onChange={(v) => { setName(v); setError(null); }} isInvalid={error === "bad_name"} hint={error === "bad_name" ? "Имя — до 60 знаков, без значков." : undefined} />
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium text-secondary">Роль</legend>
        <div role="group" aria-label="Роль" className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {(["admin", "accountant", "agent"] as const).map((r) => (
            <Button key={r} size="md" color={role === r ? "primary" : "secondary"} aria-pressed={role === r} onPress={() => setRole(r)}>
              {ROLE_LABEL[r]}
            </Button>
          ))}
        </div>
      </fieldset>
      {role === "agent" && (
        <fieldset className="flex flex-col gap-3 rounded-lg border border-secondary p-3">
          <legend className="px-1 text-sm font-medium text-secondary">Что агенту разрешено</legend>
          <Checkbox size="md" isSelected={canTry} onChange={setCanTry} label="Загружать планировки" hint="На сайте /try и в кабинете. Видит только свои задания." />
          <Checkbox size="md" isSelected={canApi} onChange={setCanApi} label="Работать через API" hint="Личный ключ вы выдадите после добавления — в меню сотрудника." />
        </fieldset>
      )}
      {error && !phoneErr && error !== "bad_name" && <p role="alert" className="text-sm font-medium text-error-primary">{ERRORS[error] ?? ERRORS.server}</p>}
      <div className={DLG_ACTIONS}>
        <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Отмена</Button>
        <Button type="submit" size="md" color="primary" isLoading={busy} className="w-full sm:w-auto">Добавить</Button>
      </div>
    </form>
  );
}
