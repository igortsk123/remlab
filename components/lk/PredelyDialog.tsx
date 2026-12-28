"use client";

// Окно «Пределы API» у партнёра (админ, Z139, макет z139/maket-2): одновременных загрузок, действующих ключей, порог «за 10 минут».
// Пустое поле — «по умолчанию» (40 / 10 / порог выключен). Каждое сохранение пишется в журнал «было → стало» (ручка `/api/admin/partners/<id>/predely`).

import { useEffect, useState } from "react";
import { XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import type { PartnerItem } from "@/lib/admin/partners";

type Info = {
  own: { concurrent: number | null; keys: number | null; rate10: number | null };
  now: { concurrent: number; keys: number; rate10: number | null };
  defaults: { concurrent: number; keys: number; rate10: number | null };
  activeKeys: number;
  testKeysInLive?: number;
};

const ERRORS: Record<string, string> = {
  bad_value: "Проверьте числа: целые, от 1 (порог — до миллиона, остальное — до тысячи). Пустое поле — «по умолчанию».",
  not_found: "Такого партнёра больше нет — обновите список.",
  server: "Не получилось. Попробуйте ещё раз.",
};

const text = (v: number | null) => (v === null ? "" : String(v));

export function PredelyDialog({ partner, onClose, onChanged }: { partner: PartnerItem | null; onClose: () => void; onChanged: () => void }) {
  return (
    <ModalOverlay isOpen={partner !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Пределы API">{partner && <Form key={partner.id} partner={partner} onClose={onClose} onChanged={onChanged} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Form({ partner, onClose, onChanged }: { partner: PartnerItem; onClose: () => void; onChanged: () => void }) {
  const url = `/api/admin/partners/${encodeURIComponent(partner.id)}/predely`;
  const [info, setInfo] = useState<Info | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [f, setF] = useState({ concurrent: "", keys: "", rate10: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const fill = (j: Info) => {
    setInfo(j);
    setF({ concurrent: text(j.own.concurrent), keys: text(j.own.keys), rate10: text(j.own.rate10) });
  };
  async function load() {
    setLoadError(false);
    try {
      const r = await fetch(url, { cache: "no-store" });
      if (!r.ok) throw new Error();
      fill((await r.json()) as Info);
    } catch {
      setLoadError(true);
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save(body: { concurrent: string; keys: string; rate10: string }) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
      if (!r.ok) setError(ERRORS[String(j.error ?? "server")] ?? ERRORS.server!);
      else {
        fill(j as unknown as Info);
        setSaved(true);
        onChanged();
      }
    } catch {
      setError(ERRORS.server!);
    }
    setBusy(false);
  }

  const changed = info !== null && (f.concurrent.trim() !== text(info.own.concurrent) || f.keys.trim() !== text(info.own.keys) || f.rate10.trim() !== text(info.own.rate10));
  const isDefault = info !== null && info.own.concurrent === null && info.own.keys === null && info.own.rate10 === null;
  const set = (k: keyof typeof f) => (v: string) => {
    setF((p) => ({ ...p, [k]: v }));
    setSaved(false);
    setError(null);
  };

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Пределы API</div>
          <p className="mt-0.5 text-sm text-tertiary">{partner.name}</p>
        </div>
        <button type="button" aria-label="Закрыть" onClick={onClose} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-fg-quaternary outline-focus-ring hover:bg-primary_hover hover:text-fg-quaternary_hover">
          <XClose className="size-5" />
        </button>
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
        <form
          noValidate
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            void save(f);
          }}
        >
          <Input
            label="Одновременных загрузок"
            inputMode="numeric"
            placeholder={String(info.defaults.concurrent)}
            hint={`Сколько планировок партнёр может загружать разом. Сейчас: ${info.now.concurrent}${info.own.concurrent === null ? " (по умолчанию)" : ""}. Лишняя получает отказ «слишком много загрузок».`}
            value={f.concurrent}
            onChange={set("concurrent")}
          />
          <Input
            label="Действующих ключей"
            inputMode="numeric"
            placeholder={String(info.defaults.keys)}
            hint={`Сколько рабочих ключей может быть сразу. Сейчас: ${info.now.keys}${info.own.keys === null ? " (по умолчанию)" : ""}; создано действующих: ${info.activeKeys}.${info.testKeysInLive ? ` Из них выданных как тестовые при боевом режиме: ${info.testKeysInLive} — они работают как боевые.` : ""}`}
            value={f.keys}
            onChange={set("keys")}
          />
          <Input
            label="Порог «запросов за 10 минут»"
            inputMode="numeric"
            placeholder={String(info.defaults.rate10 ?? "")}
            hint={`Пусто — по умолчанию (${info.defaults.rate10 ?? "без порога"}). Сейчас: ${info.now.rate10 === null ? "порога нет" : info.now.rate10}${info.own.rate10 === null ? " (по умолчанию)" : ""}.`}
            value={f.rate10}
            onChange={set("rate10")}
          />
          <p className="rounded-lg bg-secondary px-4 py-3 text-sm text-tertiary">
            Защита от перебора ключей работает отдельно и не меняется: с одного адреса до 600 запросов за 10 минут — только для неверных ключей.
            Каждое сохранение записывается в журнал: было → стало.
          </p>
          {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
          {saved && <p role="status" className="text-sm font-medium text-success-primary">Сохранено</p>}
          <div className="sticky bottom-0 -mx-5 -mb-5 flex flex-col-reverse gap-3 border-t border-secondary bg-primary px-5 py-4 sm:-mx-6 sm:-mb-6 sm:flex-row sm:justify-between sm:px-6">
            <Button type="button" size="md" color="secondary" isDisabled={busy || isDefault} onPress={() => void save({ concurrent: "", keys: "", rate10: "" })} className="w-full sm:w-auto">
              Вернуть по умолчанию
            </Button>
            <div className="flex flex-col-reverse gap-3 sm:flex-row">
              <Button type="button" size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Закрыть</Button>
              <Button type="submit" size="md" color="primary" isLoading={busy} isDisabled={!changed || busy} className="w-full sm:w-auto">Сохранить</Button>
            </div>
          </div>
        </form>
      )}
    </div>
  );
}
