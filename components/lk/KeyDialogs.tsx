"use client";

// Окна экрана «Секрет подписи» (макет, кадры 3, 3б): «Новый ключ» (название), «Показ один раз» (ключ или секрет) и «Отозвать ключ».
// Окна с полем и окно с показом секрета не закрываются кликом мимо; показ ключа и секрета не закрывается и клавишей Esc — закрывает только «Готово» (иначе ключ потерян навсегда).

import { CloseButton } from "@/components/base/buttons/close-button";
import { useEffect, useState } from "react";
import { AlertTriangle } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { Input } from "@/components/base/input/input";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { KEY_LABEL_MAX, cleanKeyLabel } from "@/lib/lk/keys-view";
import { DLG_ACTIONS, DLG_ACTIONS_STACK } from "@/components/lk/dialog-actions";

export const KEY_ERRORS: Record<string, string> = {
  bad_label: `Название — любой текст до ${KEY_LABEL_MAX} знаков, без переносов и знаков < >.`,
  bad_url: "Этот адрес открывается только внутри вашей сети. Нужен адрес, который открывается из интернета.",
  too_many: "Достигнут предел действующих ключей. Отзовите ненужный ключ или напишите нам — мы увеличим.",
  no_url: "Сначала сохраните адрес для сообщений.",
  rate: "Слишком много действий подряд. Подождите несколько минут.",
  unauthorized: "Вы вышли из кабинета — войдите снова.",
  forbidden_role: "Подключение сайта меняет только администратор кабинета.",
  not_found: "Такого ключа уже нет. Обновите страницу.",
  bad_staff: "Личный ключ можно выдать только действующему агенту с правом «API».",
  forbidden_perm: "Это действие вам не разрешено.",
  company_stopped: "Работа с вашей компанией остановлена: изменения недоступны.",
  server: "Не получилось. Попробуйте ещё раз.",
};

export type CallResult<T> = { ok: true; data: T } | { ok: false; error: string };

export async function call<T = Record<string, never>>(url: string, init: RequestInit): Promise<CallResult<T>> {
  try {
    const r = await fetch(url, { ...init, cache: "no-store" });
    const j = (await r.json().catch(() => ({}))) as T & { error?: string };
    if (r.ok) return { ok: true, data: j };
    return { ok: false, error: KEY_ERRORS[j.error ?? "server"] ?? KEY_ERRORS.server! };
  } catch {
    return { ok: false, error: KEY_ERRORS.server! };
  }
}

function Close({ onClick }: { onClick: () => void }) {
  return (
    <CloseButton size="md" label="Закрыть" slot={null} onPress={onClick} className="-mr-2 -mt-2 shrink-0" />
  );
}

export type Shown = { kind: "key" | "secret"; value: string };

/** Показ один раз: ключ сайта или секрет подписи. Закрыли — увидеть снова нельзя. */
export function ShownDialog({ shown, onClose }: { shown: Shown | null; onClose: () => void }) {
  const { copy: copyValue, copied, manual, closeManual } = useCopyText();
  useEffect(() => closeManual(), [shown, closeManual]);
  const isKey = shown?.kind === "key";
  return (
    <ModalOverlay isOpen={shown !== null} isDismissable={false} isKeyboardDismissDisabled onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label={isKey ? "Ключ создан" : "Пароль для сообщений"}>
          {shown && (
            <div className="flex flex-col gap-4 p-5 sm:p-6">
              <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{isKey ? "Ключ создан" : "Новый пароль для сообщений"}</div>
              <div role="alert" className="flex items-start gap-3 rounded-lg bg-secondary p-3 text-sm text-primary">
                <AlertTriangle aria-hidden className="size-5 shrink-0 text-warning-primary" />
                <p>
                  {isKey ? "Ключ показывается один раз." : "Пароль показывается один раз."} Закроете окно — увидеть его снова нельзя; потеряли — {isKey ? "создайте новый" : "смените пароль"}.
                </p>
              </div>
              <p className="select-all break-all rounded-lg bg-secondary px-4 py-3 font-mono text-sm font-semibold text-primary" aria-label={isKey ? "Ключ" : "Пароль"}>{shown.value}</p>
              {!isKey && <p className="text-sm text-tertiary">Передайте его программисту вашего сайта — он вставит его в настройки. Прежний пароль ещё 24 часа действует — успеете заменить без пропусков.</p>}
              <div className={DLG_ACTIONS}>
                <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Готово</Button>
                <Button
                  type="button"
                  size="md"
                  color="primary"
                  className="w-full sm:w-auto"
                  onPress={() => void copyValue(shown.value, "value")}
                >
                  {copied === "value" ? "Скопировано ✓" : isKey ? "Копировать ключ" : "Копировать пароль"}
                </Button>
              </div>
              {manual && <ManualCopyField text={manual.text} label={isKey ? "Ключ" : "Пароль"} onClose={closeManual} />}
            </div>
          )}
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

/** `staff` — личный ключ агента с правом API (Z177): ключ привязан к человеку, действует, пока он действующий агент с API. */
export type KeyOwner = { id: number; name: string };

export function NewKeyDialog({ open, onClose, onCreated, staff = null }: { open: boolean; onClose: () => void; onCreated: (key: string) => void; staff?: KeyOwner | null }) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label={staff ? "Личный ключ агента" : "Новый ключ"}>{open && <NewKeyForm onClose={onClose} onCreated={onCreated} staff={staff} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function NewKeyForm({ onClose, onCreated, staff }: { onClose: () => void; onCreated: (key: string) => void; staff: KeyOwner | null }) {
  const [text, setText] = useState(staff ? `API · ${staff.name}`.slice(0, KEY_LABEL_MAX) : "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setError(null), [text]);
  const clean = cleanKeyLabel(text);
  const problem = clean === undefined ? KEY_ERRORS.bad_label! : null;
  async function save() {
    if (clean === undefined) return;
    setSaving(true);
    setError(null);
    const r = await call<{ key: string }>("/api/lk/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label: clean, ...(staff ? { staffId: staff.id } : {}) }) });
    if (!r.ok) {
      setError(r.error);
      setSaving(false);
      return;
    }
    onCreated(r.data.key);
  }
  return (
    <form
      noValidate
      className="flex flex-col gap-4 p-5 sm:p-6"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{staff ? "Личный ключ агента" : "Новый ключ"}</div>
          {staff && <p className="mt-0.5 text-sm text-tertiary">Для {staff.name}. Загрузки по этому ключу запишутся на него; остановите агента или уберите «API» — ключ перестанет работать сразу.</p>}
        </div>
        <Close onClick={onClose} />
      </div>
      <Input label="Название" placeholder="Например, сайт" value={text} onChange={setText} isInvalid={!!problem} hint={problem ?? "Чтобы потом узнать ключ в списке. Можно оставить пустым."} />
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className={DLG_ACTIONS}>
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        <Button type="submit" size="md" color="primary" isDisabled={clean === undefined} isLoading={saving} className="w-full sm:w-auto">Создать ключ</Button>
      </div>
    </form>
  );
}

export function RevokeKeyDialog({ target, onClose, onDone }: { target: { id: string; label: string; service?: boolean } | null; onClose: () => void; onDone: () => void }) {
  return (
    <ModalOverlay isOpen={target !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label="Отозвать ключ">{target && <RevokeForm target={target} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

/** Служебный ключ «Проверка подключения» (Z177-n47 ч.3) — не про сайт: одна фраза вместо «сайт не сможет…» и «поставить на сайт». */
export const SERVICE_KEY_REVOKE = "Этот ключ нужен только странице «Проверка подключения». Он не стоит ни на каком сайте; при отзыве страница сама выпустит новый.";

export function RevokeForm({ target, onClose, onDone }: { target: { id: string; label: string; service?: boolean }; onClose: () => void; onDone: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go() {
    setSaving(true);
    setError(null);
    const r = await call(`/api/lk/keys/${encodeURIComponent(target.id)}`, { method: "DELETE" });
    if (!r.ok) {
      setError(r.error);
      setSaving(false);
      return;
    }
    onDone();
  }
  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Отозвать ключ «{target.label}»?</div>
        <Close onClick={onClose} />
      </div>
      {target.service ? (
        <p className="text-sm font-semibold text-primary" data-testid="otozvat-sluzhebnyj">{SERVICE_KEY_REVOKE}</p>
      ) : (
        <>
          <p className="text-sm font-semibold text-primary">С этой минуты сайт с этим ключом не сможет отправлять планировки.</p>
          <p className="text-sm text-tertiary">Вернуть ключ нельзя — понадобится создать новый и поставить его на сайт. Уже отправленные задания не пропадут.</p>
        </>
      )}
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className={DLG_ACTIONS}>
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        <Button type="button" size="md" color="primary-destructive" onPress={() => void go()} isLoading={saving} className="w-full sm:w-auto">Отозвать ключ</Button>
      </div>
    </div>
  );
}

/** Подтверждение смены секрета: случайное нажатие запускает отсчёт — через 24 часа сайт перестанет принимать наши сообщения, если не заменить секрет. */
export function RotateSecretDialog({ until, onClose, onConfirm }: { until: string | null; onClose: () => void; onConfirm: (revokeOld: boolean) => void }) {
  return (
    <ModalOverlay isOpen={until !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label="Сменить пароль сообщений">
          {until && (
            <div className="flex flex-col gap-4 p-5 sm:p-6">
              <div className="flex items-start justify-between gap-4">
                <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Сменить пароль сообщений?</div>
                <Close onClick={onClose} />
              </div>
              <p className="text-sm text-tertiary">Выдадим новый. Прежний будет работать ещё 24 часа — до {until} (по Москве); за это время поставьте новый на сайт.</p>
              <p className="text-sm text-tertiary">Пароль утёк? Выберите «Сменить и отозвать старый сейчас»: прежний перестанет подписывать сразу, новый на сайт придётся поставить быстро.</p>
              <div className={DLG_ACTIONS_STACK}>
                <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full">Отмена</Button>
                <Button type="button" size="md" color="secondary-destructive" onPress={() => onConfirm(true)} className="w-full">Сменить и отозвать старый сейчас</Button>
                <Button type="button" size="md" color="primary" onPress={() => onConfirm(false)} className="w-full">Сменить пароль сообщений</Button>
              </div>
            </div>
          )}
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}
