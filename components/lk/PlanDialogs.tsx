"use client";

// Окна экрана «Задания»: «Снять публикацию» (кадр 2а) и «Ваш номер» (правка своего номера). Оба — на ручки `/api/lk/plans/[id]`.
// Окно с полем ввода не закрывается кликом мимо (чтобы не потерять набранное); кнопки внизу всегда на виду.

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { num } from "@/lib/admin/partners-view";
import { LABEL_MAX, cleanLabel, fmtDate } from "@/lib/lk/plans-view";

type Target = { id: string; short: string; label: string | null; yourNumber: string };

const ERRORS: Record<string, string> = {
  bad_label: `Номер — любой текст до ${LABEL_MAX} знаков, без переносов и знаков < >.`,
  rate: "Слишком много действий подряд. Подождите несколько минут.",
  unauthorized: "Сессия закончилась — войдите снова.",
  not_found: "Такого задания уже нет. Обновите список.",
  not_done: "Это задание нельзя снять или продлить: оно не готово, уже снято или срок тура вышел.",
  changed: "Срок тура уже изменился (возможно, его только что продлили). Обновите список.",
  limit_exhausted: "В пакете не осталось планировок — пополните пакет, и тур можно будет продлить.",
  server: "Не получилось. Попробуйте ещё раз.",
};

async function call(url: string, init: RequestInit): Promise<string | null> {
  try {
    const r = await fetch(url, { ...init, cache: "no-store" });
    if (r.ok) return null;
    const j = (await r.json().catch(() => ({}))) as { error?: string };
    return ERRORS[j.error ?? "server"] ?? ERRORS.server!;
  } catch {
    return ERRORS.server!;
  }
}

function Close({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" aria-label="Закрыть" onClick={onClick} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-tertiary outline-focus-ring hover:bg-primary_hover focus-visible:outline-2">
      <XClose className="size-5" />
    </button>
  );
}

export function RevokeDialog({ target, onClose, onDone }: { target: Target | null; onClose: () => void; onDone: () => void }) {
  return (
    <ModalOverlay isOpen={target !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label="Снять публикацию">{target && <RevokeForm target={target} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function RevokeForm({ target, onClose, onDone }: { target: Target; onClose: () => void; onDone: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go() {
    setSaving(true);
    setError(null);
    const e = await call(`/api/lk/plans/${encodeURIComponent(target.id)}`, { method: "DELETE" });
    if (e) {
      setError(e);
      setSaving(false);
      return;
    }
    onDone();
  }
  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Снять публикацию {target.short}?</div>
        <Close onClick={onClose} />
      </div>
      <p className="text-sm font-semibold text-primary">Результат и ссылка на 3D-тур этой планировки перестанут открываться сразу — и у вас, и у покупателей.</p>
      <p className="text-sm text-tertiary">Вернуть тур нельзя: понадобится отправить планировку заново, и она уменьшит пакет.</p>
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        <Button type="button" size="md" color="primary-destructive" onPress={() => void go()} isLoading={saving} className="w-full sm:w-auto">Снять публикацию</Button>
      </div>
    </div>
  );
}

type ExtendTarget = Target & { tourUntil: string | null };

const YEAR_MS = 365 * 24 * 3600 * 1000;

/** «Продлить тур на 365 дней» (договор п. 3.4): тур хранится 365 дней с готовности, ещё 365 — за 1 планировку из пакета. Срок в запросе — тот, что человек видит (защита от двойного клика). */
export function ExtendDialog({ target, remaining, onClose, onDone }: { target: ExtendTarget | null; remaining: number; onClose: () => void; onDone: (until: string) => void }) {
  return (
    <ModalOverlay isOpen={target !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label="Продлить тур">{target && <ExtendForm target={target} remaining={remaining} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function ExtendForm({ target, remaining, onClose, onDone }: { target: ExtendTarget; remaining: number; onClose: () => void; onDone: (until: string) => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const empty = remaining < 1;
  const next = target.tourUntil ? fmtDate(new Date(Date.parse(target.tourUntil) + YEAR_MS).toISOString()) : null;
  async function go() {
    if (!target.tourUntil) return;
    setSaving(true);
    setError(null);
    try {
      const r = await fetch(`/api/lk/plans/${encodeURIComponent(target.id)}/extend`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expiresAt: target.tourUntil }), cache: "no-store" });
      const j = (await r.json().catch(() => ({}))) as { error?: string; expiresAt?: string };
      if (!r.ok) {
        setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
        setSaving(false);
        return;
      }
      onDone(j.expiresAt ?? target.tourUntil);
    } catch {
      setError(ERRORS.server!);
      setSaving(false);
    }
  }
  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Продлить тур {target.short} на 365 дней?</div>
        <Close onClick={onClose} />
      </div>
      <p className="text-sm font-semibold text-primary">
        {target.tourUntil ? `Тур и чертёж открываются до ${fmtDate(target.tourUntil)}.` : "Тур открывается."} {next ? `После продления — до ${next}.` : ""}
      </p>
      <p className="text-sm text-tertiary">
        За продление спишется 1 планировка из пакета. {empty ? "В пакете их не осталось — сначала пополните пакет." : `Сейчас в пакете ${num(remaining)}, останется ${num(remaining - 1)}.`}
      </p>
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        <Button type="button" size="md" color="primary" onPress={() => void go()} isLoading={saving} isDisabled={empty || !target.tourUntil} className="w-full sm:w-auto">Продлить, спишется 1</Button>
      </div>
    </div>
  );
}

export function LabelDialog({ target, onClose, onDone }: { target: Target | null; onClose: () => void; onDone: () => void }) {
  return (
    <ModalOverlay isOpen={target !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[480px]">
        <Dialog aria-label="Ваш номер">{target && <LabelForm target={target} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function LabelForm({ target, onClose, onDone }: { target: Target; onClose: () => void; onDone: () => void }) {
  const [text, setText] = useState(target.label ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setError(null), [text]);
  const clean = cleanLabel(text);
  const problem = clean === undefined ? ERRORS.bad_label! : null;
  async function save() {
    if (clean === undefined) return;
    setSaving(true);
    setError(null);
    const e = await call(`/api/lk/plans/${encodeURIComponent(target.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label: clean }) });
    if (e) {
      setError(e);
      setSaving(false);
      return;
    }
    onDone();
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
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Ваш номер для {target.short}</div>
        <Close onClick={onClose} />
      </div>
      <Input
        label="Ваш номер"
        placeholder="Например, заказ 7714"
        value={text}
        onChange={setText}
        isInvalid={!!problem}
        hint={problem ?? "Любой ваш номер или заметка. Пусто — покажем номер, который пришёл от вашего сайта."}
      />
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        <Button type="submit" size="md" color="primary" isDisabled={clean === undefined} isLoading={saving} className="w-full sm:w-auto">Сохранить</Button>
      </div>
    </form>
  );
}
