"use client";

// Окно «Договор партнёра» (Z179): владелец загружает подписанный договор (PDF / фото), модель предлагает поля, владелец видит «было → станет»
// и жмёт «Подставить отмеченное». До этого нажатия карточка партнёра не меняется. Мобильный вид 375×667: строки идут карточками.
// Вставка в «Партнёры»: `<DogovorDialog partner={…} onClose={…} onChanged={…} />` — пункт меню строки партнёра ставит зона «Админ».

import { useCallback, useEffect, useState } from "react";
import { FileTrigger } from "react-aria-components";
import { Button } from "@/components/base/buttons/button";
import { DLG_ACTIONS, DLG_ACTIONS_STACK } from "@/components/lk/dialog-actions";
import { Checkbox } from "@/components/base/checkbox/checkbox";
import { Dialog, Modal, ModalOverlay } from "@/components/application/modals/modal";
import { POLYA, POLE_LABEL, type Pole, type Stroka, type Tekushchee } from "@/lib/partner/dogovor-polya";
import type { FajlItem } from "@/lib/partner/dogovor-repo";

export type DogovorPartner = { id: string; name: string };
type Data = { partner: { id: string; name: string }; tekushchee: Tekushchee; faily: FajlItem[] };

const ERRORS: Record<string, string> = {
  bad_file: "Файл пустой.",
  bad_type: "Нужен PDF, JPG или PNG. Другие файлы не принимаем.",
  too_big: "Файл больше 10 МБ. Сожмите или сфотографируйте попроще.",
  rate_partner: "Для этого партнёра сегодня уже 5 разборов. Продолжим завтра или впишите договор руками (Партнёры → Пакет).",
  rate_all: "Сегодня уже много разборов. Попробуйте позже или впишите договор руками.",
  not_found: "Такого партнёра больше нет — обновите список.",
  scan_not_found: "Эта загрузка не найдена — обновите окно.",
  not_proposed: "Это предложение уже обработано — обновите окно.",
  bad_pole: "Выберите хотя бы одно поле, которое можно подставить.",
  pole_problema: "В отмеченных полях есть ошибка проверки — снимите эти галочки.",
  nuzhno_podtverzhdenie: "Подпись на договоре не подтверждена — поставьте отметку «Всё равно подставить».",
  no_file: "Файл уже убран.",
  forbidden: "Не получилось: откройте «Админ» заново.",
  server: "Не получилось. Попробуйте ещё раз.",
};
const STATUS_TEXT: Record<FajlItem["status"], string> = { razbor: "Идёт разбор", predlozheno: "Ждёт вашего решения", primeneno: "Подставлено", otkloneno: "Отклонено", oshibka: "Не разобрано" };
const UV_TEXT: Record<string, string> = { srednyaya: "уверенность средняя", nizkaya: "уверенность низкая" };

const dt = (iso: string): string => new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow" });
const mb = (n: number): string => (n >= 1048576 ? `${(n / 1048576).toFixed(1).replace(".", ",")} МБ` : `${Math.max(1, Math.round(n / 1024))} КБ`);
const dash = (v: string | null): string => (v === null || v === "" ? "—" : v);

export function DogovorDialog({ partner, onClose, onChanged }: { partner: DogovorPartner | null; onClose: () => void; onChanged: () => void }) {
  return (
    <ModalOverlay isOpen={partner !== null} isDismissable={false} onOpenChange={(o) => !o && onClose()}>
      <Modal className="max-w-[680px]">
        <Dialog aria-label="Договор партнёра">{partner && <Body key={partner.id} partner={partner} onClose={onClose} onChanged={onChanged} />}</Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function Body({ partner, onClose, onChanged }: { partner: DogovorPartner; onClose: () => void; onChanged: () => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState<null | "upload" | "act">(null);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [podtverdil, setPodtverdil] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const base = `/api/admin/partners/${encodeURIComponent(partner.id)}/dogovor`;

  const load = useCallback(async () => {
    try {
      const r = await fetch(base, { cache: "no-store" });
      const j = (await r.json().catch(() => ({}))) as Partial<Data> & { error?: string };
      if (!r.ok || !j.faily || !j.tekushchee || !j.partner) {
        setLoadError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
        return;
      }
      setLoadError(null);
      setData(j as Data);
      const top = j.faily[0];
      setSel(top?.status === "predlozheno" && top.stroki ? Object.fromEntries(top.stroki.map((s) => [s.pole, s.galochka])) : {});
      setPodtverdil(false);
    } catch {
      setLoadError(ERRORS.server!);
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);

  async function upload(file: File) {
    setBusy("upload");
    setError(null);
    setDone(null);
    try {
      const r = await fetch(base, { method: "POST", body: file, headers: { "x-file-name": encodeURIComponent(file.name) } });
      const j = (await r.json().catch(() => ({}))) as { error?: string };
      if (!r.ok) setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
    } catch {
      setError(ERRORS.server!);
    }
    setBusy(null);
    await load();
  }

  async function act(scanId: number, body: Record<string, unknown>, okText: string, changed = false) {
    setBusy("act");
    setError(null);
    setDone(null);
    try {
      const r = await fetch(`${base}/${scanId}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json().catch(() => ({}))) as { error?: string };
      if (!r.ok) setError(ERRORS[j.error ?? "server"] ?? ERRORS.server!);
      else {
        setDone(okText);
        if (changed) onChanged();
      }
    } catch {
      setError(ERRORS.server!);
    }
    setBusy(null);
    await load();
  }

  const top = data?.faily[0] ?? null;
  const proposal = top?.status === "predlozheno" && top.stroki ? top : null;
  const chosen = proposal?.stroki?.filter((s) => s.status === "izmenit" && sel[s.pole]).map((s) => s.pole) ?? [];
  const needSign = !!proposal && proposal.podpisan !== "da";
  const canApply = !!proposal && chosen.length > 0 && (!needSign || podtverdil) && busy === null;

  return (
    <div className="flex flex-col gap-4 p-5 sm:p-6">
      <div>
        <h2 className="text-lg font-semibold text-primary">Договор партнёра</h2>
        <p className="text-sm text-tertiary">{partner.name}</p>
      </div>

      {loadError && (
        <p role="alert" className="text-sm font-medium text-error-primary">
          {loadError}
        </p>
      )}
      {!data && !loadError && <p className="text-sm text-tertiary">Загружаю…</p>}

      {data && (
        <>
          <section aria-label="Сейчас в карточке" className="rounded-lg bg-secondary px-4 py-3">
            <div className="text-sm font-semibold text-primary">Сейчас в карточке</div>
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              {POLYA.map((p) => (
                <div key={p} className="contents">
                  <dt className="text-tertiary">{POLE_LABEL[p]}</dt>
                  <dd className="break-words text-primary">{dash(data.tekushchee[p])}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section aria-label="Загрузка" className="flex flex-col gap-2">
            <FileTrigger
              acceptedFileTypes={["application/pdf", "image/jpeg", "image/png", ".pdf", ".jpg", ".jpeg", ".png"]}
              onSelect={(list) => {
                const f = list?.[0];
                if (f) void upload(f);
              }}
            >
              <Button size="md" color="primary" aria-label="Файл подписанного договора" className="min-h-11 w-full sm:w-auto sm:self-start" isLoading={busy === "upload"} isDisabled={busy !== null}>
                {busy === "upload" ? "Разбираю договор…" : "Загрузить подписанный договор"}
              </Button>
            </FileTrigger>
            <p className="text-sm text-tertiary">PDF, JPG или PNG, до 10 МБ. Разбор занимает до минуты. В карточку ничего не запишется, пока вы не нажмёте «Подставить».</p>
          </section>

          {error && (
            <p role="alert" className="text-sm font-medium text-error-primary">
              {error}
            </p>
          )}
          {done && (
            <p role="status" className="text-sm font-medium text-success-primary">
              {done}
            </p>
          )}

          {top && (
            <section aria-label="Последняя загрузка" className="flex flex-col gap-3 border-t border-secondary pt-4">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <div className="min-w-0 break-words text-sm font-semibold text-primary">{top.name}</div>
                <div className="text-sm text-tertiary">
                  {dt(top.uploadedAt)} · {mb(top.size)} · {STATUS_TEXT[top.status]}
                </div>
              </div>

              {top.status === "oshibka" && <p className="text-sm text-error-primary">{top.error ?? "Разбор не удался."} Договор можно вписать руками: Партнёры → Пакет.</p>}
              {top.status === "razbor" && <p className="text-sm text-tertiary">Разбор ещё идёт. Подождите минуту и нажмите «Обновить».</p>}
              {top.status === "otkloneno" && <p className="text-sm text-tertiary">Предложение отклонено, карточка не менялась.</p>}
              {top.status === "primeneno" && top.appliedFields && (
                <div className="rounded-lg bg-secondary px-4 py-3 text-sm">
                  <p className="font-semibold text-primary">Подставлено{top.appliedAt ? ` ${dt(top.appliedAt)}` : ""}:</p>
                  <ul className="mt-1 flex flex-col gap-0.5">
                    {Object.entries(top.appliedFields).map(([p, v]) => (
                      <li key={p} className="break-words text-primary">
                        {POLE_LABEL[p as Pole] ?? p}: <span className="text-tertiary">{dash(v.bylo)}</span> → {dash(v.stalo)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {proposal && (
                <>
                  {proposal.podpisan !== "da" && (
                    <div role="alert" className="rounded-lg border border-secondary bg-warning-primary px-4 py-3 text-sm text-primary">
                      <p className="font-semibold">{proposal.podpisan === "net" ? "На скане не видно подписи обеих сторон." : "По скану нельзя понять, подписан ли договор."}</p>
                      <div className="mt-2">
                        <Checkbox size="sm" isSelected={podtverdil} onChange={setPodtverdil} label="Всё равно подставить: договор подписан, я проверил сам" />
                      </div>
                    </div>
                  )}
                  {proposal.predupr?.oplachennye && (
                    <p role="status" className="rounded-lg bg-secondary px-4 py-3 text-sm text-primary">
                      У партнёра уже есть оплаченные счета: новые реквизиты попадут и в УПД по ним. Проверьте название, ИНН и КПП.
                    </p>
                  )}
                  <ul className="flex flex-col gap-2" aria-label="Что найдено в договоре">
                    {proposal.stroki!.map((s) => (
                      <Row key={s.pole} s={s} checked={!!sel[s.pole]} onChange={(v) => setSel((o) => ({ ...o, [s.pole]: v }))} />
                    ))}
                  </ul>
                </>
              )}

              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                {!top.fileRemoved && (
                  <Button size="md" color="link-color" href={`${base}/${top.id}`} download>
                    Скачать файл
                  </Button>
                )}
                {!top.fileRemoved && top.status !== "razbor" && (
                  <Button size="md" color="link-gray" isDisabled={busy !== null} onPress={() => void act(top.id, { action: "ubrat" }, "Файл убран.")}>
                    Убрать файл
                  </Button>
                )}
                {top.status === "razbor" && (
                  <Button size="md" color="link-color" onPress={() => void load()}>
                    Обновить
                  </Button>
                )}
              </div>
            </section>
          )}

          {data.faily.length > 1 && (
            <section aria-label="Прошлые загрузки" className="border-t border-secondary pt-3 text-sm text-tertiary">
              <div className="font-semibold text-primary">Прошлые загрузки</div>
              <ul className="mt-1 flex flex-col gap-0.5">
                {data.faily.slice(1, 6).map((f) => (
                  <li key={f.id} className="break-words">
                    {dt(f.uploadedAt)} · {f.name} · {STATUS_TEXT[f.status]}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      <div className="sticky bottom-0 -mx-5 -mb-5 mt-1 flex flex-col-reverse gap-3 border-t border-secondary bg-primary px-5 py-4 sm:-mx-6 sm:-mb-6 sm:flex-row sm:justify-end sm:px-6">
        <div className={proposal ? DLG_ACTIONS_STACK : DLG_ACTIONS}>
        <Button type="button" size="md" color="secondary" onPress={onClose} isDisabled={busy === "upload"} className="min-h-11 w-full sm:w-auto">
          Закрыть
        </Button>
        {proposal && (
          <>
            <Button type="button" size="md" color="secondary" isDisabled={busy !== null} onPress={() => void act(proposal.id, { action: "otklonit" }, "Предложение отклонено.")} className="min-h-11 w-full sm:w-auto">
              Отклонить
            </Button>
            <Button
              type="button"
              size="md"
              color="primary"
              isDisabled={!canApply}
              isLoading={busy === "act"}
              onPress={() => void act(proposal.id, { action: "podstavit", polya: chosen, podtverdil }, `Подставлено полей: ${chosen.length}.`, true)}
              className="min-h-11 w-full sm:w-auto"
            >
              Подставить отмеченное{chosen.length > 0 ? ` (${chosen.length})` : ""}
            </Button>
          </>
        )}
        </div>
      </div>
    </div>
  );
}

function Row({ s, checked, onChange }: { s: Stroka; checked: boolean; onChange: (v: boolean) => void }) {
  const can = s.status === "izmenit";
  return (
    <li className={`rounded-lg border px-4 py-3 text-sm ${s.status === "oshibka" ? "border-error" : "border-secondary"}`} data-pole={s.pole} data-status={s.status}>
      <div className="flex items-start gap-3">
        <div className="pt-0.5">
          <Checkbox size="sm" aria-label={`Подставить: ${s.label}`} isSelected={can && checked} isDisabled={!can} onChange={onChange} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-primary">{s.label}</div>
          {s.status === "net" && <div className="text-tertiary">В договоре не найдено. В карточке: {dash(s.bylo)}</div>}
          {s.status === "sovpalo" && <div className="break-words text-tertiary">Совпадает с карточкой: {dash(s.stanet)}</div>}
          {(s.status === "izmenit" || s.status === "oshibka") && (
            <div className="mt-0.5 flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:gap-2">
              <span className="break-words text-tertiary">{dash(s.bylo)}</span>
              <span aria-hidden="true" className="hidden text-tertiary sm:inline">→</span>
              <span className="sr-only">станет</span>
              <span className="break-words font-medium text-primary">
                <span aria-hidden="true" className="sm:hidden">→ </span>
                {dash(s.stanet)}
              </span>
            </div>
          )}
          {s.problema && <div className="mt-1 font-medium text-error-primary">{s.problema}. Подставить нельзя — впишите руками.</div>}
          {s.evidence && s.status !== "net" && (
            <div className="mt-1 break-words text-xs text-tertiary">
              В договоре{s.stranica ? `, стр. ${s.stranica}` : ""}: «{s.evidence}»{UV_TEXT[s.uverennost] ? ` · ${UV_TEXT[s.uverennost]}` : ""}
            </div>
          )}
        </div>
      </div>
    </li>
  );
}
