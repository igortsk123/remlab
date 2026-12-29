"use client";

// Статус проверки на карточке товара и кнопки владельца (владелец TG 872, ❓530/❓531).
// Плашка видна всем; кнопки — только владельцу: «Проверен» и «Брак» у ожидающих проверки, «Не брак» у ожидающих переделки.
// Нажатие не отправляет сразу: сперва вопрос «Отметить «Брак»?» с «Отметить брак»/«Отмена»; после — сообщение. Откат — обратной отметкой («Не брак»), второй кнопки «Отменить» нет.
// Зачем: чтобы ошибочный клик по фабричной отметке не остался незамеченным, а сотрудник случайно ничего не поменял.

import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { StatusPlashka } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import { ApiError } from "@/components/admin/magaziny/api";
import { KNOPKI, KNOPKA_LABEL, PODTVERDI_LABEL, POSLE, STATUS_LABEL, otmetkaOshibka, type Deystvie, type Rol, type StatusProverki } from "@/components/admin/magaziny/proverka";

type Act = Deystvie;
type Msg = { kind: "ok"; text: string } | { kind: "err"; text: string } | null;

/** Чистая часть (без состояния) — проверяется тестом: плашка, кнопки по роли, вопрос подтверждения, сообщение. */
export function ProverkaView({ status, rol, ask, msg, busy, onAsk, onYes, onNo }: {
  status: StatusProverki | null; rol: Rol; ask: Act | null; msg: Msg; busy: boolean; onAsk: (a: Act) => void; onYes: () => void; onNo: () => void;
}) {
  const knopki = status && rol === "vladelec" ? KNOPKI[status] : [];
  return (
    <div className="flex flex-col gap-2" data-testid="proverka">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-tertiary">Проверка</span>
        <StatusPlashka status={status} />
      </div>
      {knopki.length > 0 && !ask && (
        <div className="flex flex-col gap-2 sm:flex-row [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="knopki-vladelca">
          {knopki.map((a) => <Button key={a} size="md" color={a === "brak" ? "secondary-destructive" : "secondary"} isDisabled={busy} onPress={() => onAsk(a)}>{KNOPKA_LABEL[a]}</Button>)}
        </div>
      )}
      {ask && (
        <div role="alertdialog" aria-label="Подтверждение отметки" className="flex flex-col gap-2 rounded-xl border border-secondary px-4 py-3" data-testid="podtverzhdenie">
          <p className="text-sm text-primary">{`Отметить «${KNOPKA_LABEL[ask]}»? Станет: ${STATUS_LABEL[POSLE[ask]].toLowerCase()}.`}</p>
          <div className="flex flex-col gap-2 sm:flex-row [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="podtverzhdenie-knopki">
            <Button size="md" color={ask === "brak" ? "primary-destructive" : "primary"} isDisabled={busy} onPress={onYes} className="sm:w-48">{PODTVERDI_LABEL[ask]}</Button>
            <Button size="md" color="secondary" isDisabled={busy} onPress={onNo} className="sm:w-48">Отмена</Button>
          </div>
        </div>
      )}
      {msg?.kind === "ok" && (
        <p role="status" className="note" data-testid="otmetka-ok">{msg.text}</p>
      )}
      {msg?.kind === "err" && <p role="alert" className="note" data-testid="otmetka-err">{msg.text}</p>}
    </div>
  );
}

export function ProverkaPanel({ mid, id, status: initial, rol = "sotrudnik", api = realApi }: { mid: number; id: string; status: StatusProverki | null; rol?: Rol; api?: Api }) {
  const [status, setStatus] = useState<StatusProverki | null>(initial);
  const [ask, setAsk] = useState<Act | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);

  const send = async (d: Deystvie) => {
    setBusy(true);
    try {
      const r = await api.otmetka(mid, id, d);
      setStatus(r.status_proverki);
      setMsg({ kind: "ok", text: `Отмечено: «${KNOPKA_LABEL[d]}» — ${STATUS_LABEL[r.status_proverki].toLowerCase()}.` });
    } catch (e) {
      setMsg({ kind: "err", text: otmetkaOshibka(e instanceof ApiError ? e.status : null) });
    } finally {
      setBusy(false);
      setAsk(null);
    }
  };

  return (
    <ProverkaView
      status={status} rol={rol} ask={ask} msg={msg} busy={busy}
      onAsk={(a) => { setMsg(null); setAsk(a); }}
      onNo={() => setAsk(null)}
      onYes={() => { if (ask) void send(ask); }}
    />
  );
}
