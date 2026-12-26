"use client";

// Окна «Заданий» по макету r7 № 1: «Загрузить планировку» (файл → `POST /api/lk/plans`) и «Чертёж» (SVG готового задания, скачать SVG или JSON).
// Окно с выбранным файлом не закрывается кликом мимо — чтобы не потерять выбор; кнопки внизу всегда на виду.

import { useRef, useState } from "react";
import { UploadCloud02, XClose } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { num } from "@/lib/admin/partners-view";

export const MAX_MB = 15;
// Фото с iPhone (HEIC/HEIF) сервер принимает и сам переводит в JPEG (Z106, Z134): без них в `accept` окно выбора файла серит такие снимки.
export const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,image/heif,application/pdf,.jpg,.jpeg,.png,.webp,.heic,.heif,.pdf";
/** Какие файлы принимаем — одна фраза для подсказки в окне и для ответа «тип не подходит». */
export const FORMATS_TEXT = "JPEG, PNG, WebP, PDF или фото с iPhone (HEIC)";

const UPLOAD_ERRORS: Record<string, string> = {
  limit_exhausted: "В пакете не осталось планировок — пополните пакет, и можно будет загрузить.",
  too_large: `Файл больше ${MAX_MB} МБ. Сожмите его или пришлите другой.`,
  unsupported_type: `Подойдёт ${FORMATS_TEXT}.`,
  heic_unreadable: "Файл HEIC не читается: сохраните его как JPEG или PNG.",
  file_damaged: "Файл повреждён или устроен непривычно — пересохраните его и загрузите снова.",
  no_file: "Выберите файл.",
  one_file_only: "Один файл на планировку.",
  too_many_uploads: "Уже идут две загрузки — дождитесь их конца.",
  busy: "Сейчас много заданий в очереди. Повторите через пару минут.",
  rate: "Слишком много загрузок подряд. Подождите несколько минут.",
  forbidden: "Откройте кабинет заново и повторите.",
  unauthorized: "Сессия закончилась — войдите снова.",
  upload_aborted: "Загрузка оборвалась. Повторите.",
  server: "Не получилось. Попробуйте ещё раз.",
};

export const uploadError = (code: string | undefined): string => UPLOAD_ERRORS[code ?? "server"] ?? UPLOAD_ERRORS.server!;

const mb = (n: number): string => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} КБ` : `${(n / 1024 / 1024).toFixed(1).replace(".", ",")} МБ`);

function Close({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" aria-label="Закрыть" onClick={onClick} className="-mr-2 -mt-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-tertiary outline-focus-ring hover:bg-primary_hover focus-visible:outline-2">
      <XClose className="size-5" />
    </button>
  );
}

export function UploadPlanDialog({ open, remaining, onClose, onDone }: { open: boolean; remaining: number; onClose: () => void; onDone: (short: string) => void }) {
  return (
    <ModalOverlay isOpen={open} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[520px]">
        <Dialog aria-label="Загрузить планировку">{open && <UploadForm remaining={remaining} onClose={onClose} onDone={onDone} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function UploadForm({ remaining, onClose, onDone }: { remaining: number; onClose: () => void; onDone: (short: string) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const none = remaining <= 0;
  const tooBig = file !== null && file.size > MAX_MB * 1024 * 1024;

  async function go() {
    if (!file || saving || tooBig || none) return;
    setSaving(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await fetch("/api/lk/plans", { method: "POST", body: fd, cache: "no-store" });
      const j = (await r.json().catch(() => ({}))) as { error?: string; short?: string };
      if (r.ok) {
        onDone(j.short ?? "");
        return;
      }
      if (r.status === 401) {
        window.location.assign("/lk/vhod");
        return;
      }
      setError(uploadError(j.error));
    } catch {
      setError(uploadError("server"));
    }
    setSaving(false);
  }

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Загрузить планировку</div>
        <Close onClick={onClose} />
      </div>
      <p className="text-sm text-tertiary">Фото или скан плана квартиры — через минуту-две вы получите чертёж и 3D-тур.</p>
      <input ref={input} type="file" accept={ACCEPT} className="sr-only" aria-label="Файл планировки" tabIndex={-1} onChange={(e) => { setFile(e.target.files?.[0] ?? null); setError(null); }} />
      <button
        type="button"
        onClick={() => input.current?.click()}
        disabled={saving || none}
        className="flex min-h-28 w-full cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-secondary bg-secondary px-4 py-5 text-center outline-focus-ring hover:bg-primary_hover focus-visible:outline-2 disabled:cursor-not-allowed disabled:opacity-60"
      >
        <UploadCloud02 aria-hidden className="size-6 text-tertiary" />
        {file ? (
          <>
            <span className="max-w-full break-all text-sm font-semibold text-primary">{file.name}</span>
            <span className="text-sm text-tertiary">{mb(file.size)} · нажмите, чтобы выбрать другой</span>
          </>
        ) : (
          <>
            <span className="text-sm font-semibold text-primary">Выбрать файл</span>
            <span className="text-sm text-tertiary">{FORMATS_TEXT} до {MAX_MB} МБ</span>
          </>
        )}
      </button>
      {tooBig && <p role="alert" className="text-sm font-medium text-error-primary">{uploadError("too_large")}</p>}
      <p className="text-sm text-tertiary">
        {none ? "В пакете не осталось планировок — пополните пакет." : `Планировка спишется из пакета, как и при отправке с сайта. Осталось ${num(remaining)}.`}
      </p>
      {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={saving} className="w-full sm:w-auto">Отмена</Button>
        {none ? (
          <Button size="md" color="primary" href="/lk/limit" className="w-full sm:w-auto">Пополнить пакет</Button>
        ) : (
          <Button type="button" size="md" color="primary" onPress={() => void go()} isLoading={saving} isDisabled={!file || tooBig} className="w-full sm:w-auto">Загрузить</Button>
        )}
      </div>
    </div>
  );
}

export type VectorTarget = { id: string; short: string; yourNumber: string };

export function VectorDialog({ target, onClose }: { target: VectorTarget | null; onClose: () => void }) {
  return (
    <ModalOverlay isOpen={target !== null} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[760px]">
        <Dialog aria-label="Чертёж">{target && <VectorBody target={target} onClose={onClose} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function VectorBody({ target, onClose }: { target: VectorTarget; onClose: () => void }) {
  const [broken, setBroken] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const base = `/api/lk/plans/${encodeURIComponent(target.id)}/vector`;
  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Чертёж {target.short}{target.yourNumber ? ` · ${target.yourNumber}` : ""}</div>
        <Close onClick={onClose} />
      </div>
      <div className="relative flex min-h-48 items-center justify-center overflow-hidden rounded-xl bg-secondary ring-1 ring-inset ring-secondary">
        {broken ? (
          <p role="alert" className="p-6 text-sm text-tertiary">Чертёж не открывается: задание снято или срок вышел. Обновите список.</p>
          ) : (
          <>
            {!loaded && <p role="status" className="absolute p-6 text-sm text-tertiary">Загружаем чертёж…</p>}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`${base}?format=svg`} alt={`Чертёж планировки ${target.short}`} className={`max-h-[60vh] w-full object-contain ${loaded ? "" : "opacity-0"}`} onLoad={() => setLoaded(true)} onError={() => setBroken(true)} />
          </>
        )}
      </div>
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button size="md" color="secondary" onPress={onClose} className="w-full sm:w-auto">Закрыть</Button>
        <Button size="md" color="secondary" href={`${base}?format=json&download=1`} download className="w-full sm:w-auto" isDisabled={broken}>Скачать JSON</Button>
        <Button size="md" color="primary" href={`${base}?format=svg&download=1`} download className="w-full sm:w-auto" isDisabled={broken}>Скачать SVG</Button>
      </div>
    </div>
  );
}
