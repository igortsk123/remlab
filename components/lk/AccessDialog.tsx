"use client";

// Окно «Вход в кабинет» у партнёра (админ): телефон для входа, подключён ли Телеграм-бот, постоянный код (6 цифр, виден один раз) — любому сотруднику компании, с отзывом (Z177).
// Код показываем только сразу после выдачи — повторно его не увидеть (в базе только подпись); закрыл окно — потерял, выдайте новый.

import { CloseButton } from "@/components/base/buttons/close-button";
import { useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import type { PartnerItem } from "@/lib/admin/partners";
import type { AccessStaff } from "@/lib/admin/login-access";
import { fmtDate } from "@/lib/lk/dates";
import { LK_BOT_LABEL } from "@/lib/lk/bot-name";

type Info = { phone: string | null; tgBound: boolean; hasCode: boolean; codeAt: string | null; staff: AccessStaff[] };

const ERRORS: Record<string, string> = {
  bad_phone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  phone_taken: "Этот номер уже подключён к другому партнёру.",
  no_phone: "Сначала сохраните телефон.",
  not_found: "Такого партнёра больше нет — обновите список.",
  no_key: "Коды входа сейчас не выдаются (настройка сервера). Напишите в чат разработки.",
  bad_staff: "Такого сотрудника в этой компании нет — обновите окно.",
  inactive: "Вход сотрудника остановлен: сначала верните вход в «Компания».",
  server: "Не получилось. Попробуйте ещё раз.",
};

export function AccessDialog({ partner, onClose, onChanged }: { partner: PartnerItem | null; onClose: () => void; onChanged: () => void }) {
  return (
    <ModalOverlay isOpen={partner !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Вход в кабинет">{partner && <Form key={partner.id} partner={partner} onClose={onClose} onChanged={onChanged} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ partner, onClose, onChanged }: { partner: PartnerItem; onClose: () => void; onChanged: () => void }) {
  const url = `/api/admin/partners/${encodeURIComponent(partner.id)}/access`;
  const [info, setInfo] = useState<Info | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [code, setCode] = useState<{ staffId: number; who: string; value: string } | null>(null);
  const [revoked, setRevoked] = useState<string | null>(null);
  const { copy: copyCode, copied, manual, closeManual } = useCopyText();

  async function load() {
    setLoadError(false);
    try {
      const r = await fetch(url, { cache: "no-store" });
      if (!r.ok) throw new Error();
      const j = (await r.json()) as Info;
      setInfo(j);
      setPhone(j.phone ?? "");
    } catch {
      setLoadError(true);
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function post(body: unknown): Promise<Record<string, unknown> | null> {
    setError(null);
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
      if (!r.ok) {
        setError(ERRORS[String(j.error ?? "server")] ?? ERRORS.server!);
        return null;
      }
      return j;
    } catch {
      setError(ERRORS.server!);
      return null;
    }
  }

  async function savePhone() {
    if (busy) return;
    setBusy("phone");
    setSaved(false);
    const j = await post({ action: "phone", phone });
    if (j) {
      const next = j as unknown as Info;
      setInfo(next);
      setPhone(next.phone ?? "");
      setSaved(true);
      setCode(null);
      setRevoked(null);
      onChanged();
    }
    setBusy(null);
  }

  const whoIs = (m: AccessStaff) => m.name ?? m.phone ?? `сотрудник №${m.id}`;

  async function issue(m: AccessStaff) {
    if (busy) return;
    setBusy(`code:${m.id}`);
    setSaved(false);
    setRevoked(null);
    const j = await post({ action: "code", staffId: m.id });
    if (j && typeof j.code === "string") {
      setCode({ staffId: m.id, who: whoIs(m), value: j.code });
      closeManual();
      await load();
      onChanged();
    }
    setBusy(null);
  }

  async function revoke(m: AccessStaff) {
    if (busy) return;
    setBusy(`revoke:${m.id}`);
    setSaved(false);
    const j = await post({ action: "revoke", staffId: m.id });
    if (j) {
      setCode((c) => (c && c.staffId === m.id ? null : c));
      setRevoked(`Код сотрудника ${whoIs(m)} отозван: прежние входы закрыты. Вход кодом из бота остаётся.`);
      await load();
      onChanged();
    }
    setBusy(null);
  }

  const phoneChanged = info !== null && phone.trim() !== (info.phone ?? "");
  // Ошибка телефона — под полем вместо подсказки (дизайнер d1, п. 5); остальное — строкой внизу окна.
  const fieldError = error === ERRORS.bad_phone || error === ERRORS.phone_taken ? error : null;

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Вход в кабинет</div>
          <p className="mt-0.5 text-sm text-tertiary">{partner.name}</p>
        </div>
        <CloseButton size="md" label="Закрыть" slot={null} onPress={onClose} className="-mr-2 -mt-2 shrink-0" />
      </div>

      {!info && !loadError && (
        <div className="flex items-center justify-center py-8">
          <LoadingIndicator type="line-simple" size="md" label="Загружаем…" />
        </div>
      )}
      {loadError && (
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="note">Не получилось загрузить. Проверьте соединение.</p>
          <Button type="button" size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      )}

      {info && (
        <>
          <form
            noValidate
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              void savePhone();
            }}
          >
            <Input
              label="Телефон для входа"
              type="tel"
              inputMode="tel"
              placeholder="+7 900 123-45-67"
              hint={fieldError ?? "Партнёр входит по этому номеру: код придёт в Телеграм-бота. Пусто — вход закрыт."}
              value={phone}
              onChange={(v) => {
                setPhone(v);
                setSaved(false);
                setError(null);
              }}
              isInvalid={fieldError !== null}
            />
            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" size="md" color="secondary" isLoading={busy === "phone"} isDisabled={!phoneChanged || busy !== null} className="w-full sm:w-auto">
                Сохранить телефон
              </Button>
              {saved && <span role="status" className="text-sm font-medium text-success-primary">Сохранено</span>}
            </div>
          </form>

          <div className="rounded-lg bg-secondary px-4 py-3 text-sm">
            <p className="font-semibold text-primary">Телеграм-бот: {info.phone ? (info.tgBound ? "подключён" : "ещё не подключён") : "—"}</p>
            <p className="mt-0.5 text-tertiary">
              {info.phone
                ? info.tgBound
                  ? "Код для входа придёт человеку в Телеграм."
                  : `Человек один раз открывает бота ${LK_BOT_LABEL} — бот спросит номер один раз («Поделиться номером»), после этого коды приходят в Телеграм. До этого — только постоянный код.`
                : "Укажите телефон администратора — тогда можно подключить бота. Постоянный код сотрудникам — ниже."}
            </p>
          </div>

          <div className="flex flex-col gap-3">
            <div>
              <p className="text-sm font-semibold text-primary">Постоянный код (6 цифр) — по сотрудникам</p>
              <p className="mt-0.5 text-sm text-tertiary">
                Нужен, пока у человека не подключён бот, или как второй способ входа. Новый код отменяет прежний. Показывается один раз — сразу передайте его человеку.
              </p>
            </div>
            {code && (
              <div className="flex flex-col gap-2 rounded-lg border border-secondary bg-secondary px-4 py-3" role="status">
                <p className="text-sm text-tertiary">Код для {code.who}</p>
                <div className="flex items-center justify-between gap-3">
                  <span className="flex h-10 items-center font-mono text-display-xs font-semibold tracking-[0.3em] text-primary" aria-label={`Код ${code.value.split("").join(" ")}`}>{code.value}</span>
                  <Button
                    type="button"
                    size="md"
                    color="secondary"
                    onPress={() => void copyCode(code.value, "code")}
                  >
                    {copied === "code" ? "Скопировано ✓" : "Копировать"}
                  </Button>
                </div>
                {manual && <ManualCopyField text={manual.text} label="Код" onClose={closeManual} />}
              </div>
            )}
            {revoked && <p role="status" className="text-sm font-medium text-success-primary">{revoked}</p>}
            {info.staff.length === 0 ? (
              <p className="text-sm text-tertiary">В компании пока нет сотрудников — укажите телефон администратора выше.</p>
            ) : (
              <ul className="flex flex-col divide-y divide-secondary rounded-lg border border-secondary">
                {info.staff.map((m) => (
                  <li key={m.id} className="flex flex-col gap-2 p-3 sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-primary">{whoIs(m)}{!m.active && <span className="ml-2 font-normal text-tertiary">остановлен</span>}</p>
                      <p className="text-sm text-tertiary">
                        {m.roleLabel}{m.phone && m.name ? ` · ${m.phone}` : ""} · {m.hasCode ? `код выдан ${m.codeAt ? fmtDate(m.codeAt) : ""}`.trim() : "кода нет"}{!m.phone ? " · нет телефона" : ""}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button type="button" size="sm" color="secondary" onPress={() => void issue(m)} isLoading={busy === `code:${m.id}`} isDisabled={!m.phone || !m.active || phoneChanged || busy !== null} aria-label={`${m.hasCode ? "Выдать новый код" : "Выдать код"}: ${whoIs(m)}`}>
                        {m.hasCode ? "Новый код" : "Выдать код"}
                      </Button>
                      {m.hasCode && (
                        <Button type="button" size="sm" color="link-destructive" onPress={() => void revoke(m)} isLoading={busy === `revoke:${m.id}`} isDisabled={busy !== null} aria-label={`Отозвать код: ${whoIs(m)}`}>
                          Отозвать
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {phoneChanged && info.phone && <p className="text-sm text-tertiary">Сначала сохраните новый телефон.</p>}
          </div>
        </>
      )}

      {error && !fieldError && (
        <p role="alert" className="text-sm font-medium text-error-primary">
          {error}
        </p>
      )}

      <div className="sticky bottom-0 -mx-5 -mb-5 mt-1 flex flex-col-reverse gap-3 border-t border-secondary bg-primary px-5 py-4 sm:-mx-6 sm:-mb-6 sm:flex-row sm:justify-end sm:px-6">
        <Button type="button" size="md" color="primary" onPress={onClose} className="w-full sm:w-auto">
          Готово
        </Button>
      </div>
    </div>
  );
}
