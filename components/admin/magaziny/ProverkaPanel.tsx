"use client";

// Статус проверки на карточке товара и кнопки владельца (владелец TG 872, ❓530/❓531).
// Плашка видна всем; кнопки — только владельцу: «Проверен» и «Брак» у ожидающих проверки, «Не брак» у ожидающих переделки.
// Нажатие не отправляет сразу: сперва вопрос «Отметить «Брак»?» с «Отметить брак»/«Отмена»; после — сообщение. Откат — обратной отметкой («Не брак»), второй кнопки «Отменить» нет.
// Зачем: чтобы ошибочный клик по фабричной отметке не остался незамеченным, а сотрудник случайно ничего не поменял.

import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { TextArea } from "@/components/base/textarea/textarea";
import { StatusPlashka } from "@/components/admin/magaziny/bits";
import { realApi, type Api } from "@/components/admin/magaziny/api";
import { ApiError } from "@/components/admin/magaziny/api";
import { COMMENT_MAX, ITOG_KNOPKI, ITOG_LABEL, KNOPKA_LABEL, PODTVERDI_LABEL, itogOf, kommentarOf, itogOfStatus, otmetkaOshibka, stanet, type Deystvie, type Itog, type Rol, type StatusProverki } from "@/components/admin/magaziny/proverka";

type Act = Deystvie;
type Msg = { kind: "ok"; text: string } | { kind: "err"; text: string } | null;

/** Чистая часть (без состояния) — проверяется тестом: плашка, кнопки по роли, вопрос подтверждения, сообщение. */
export function ProverkaView({ status, itog, gk = null, rol, ask, msg, busy, comment = "", prichina = null, onComment, onAsk, onYes, onNo }: {
  status: StatusProverki | null; itog?: Itog | null; /** Ключ модели из карточки: без него отметить нельзя — кнопок нет. */ gk?: string | null; rol: Rol; ask: Act | null; msg: Msg; busy: boolean; /** Текст «Что не так» (только в окне «Брак»). */ comment?: string; /** Причина брака, уже сохранённая (≤300): «Брак: …» под плашкой, только при браке/замене. */ prichina?: string | null; onComment?: (t: string) => void; onAsk: (a: Act) => void; onYes: () => void; onNo: () => void;
}) {
  const v = itog ?? itogOfStatus(status);
  const knopki = v && rol === "vladelec" && gk ? ITOG_KNOPKI[v] : [];
  const netVPriemke = v && rol === "vladelec" && !gk && ITOG_KNOPKI[v].length > 0;
  return (
    <div className="flex flex-col gap-2" data-testid="proverka">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-tertiary">Проверка</span>
        <StatusPlashka status={status} itog={itog} />
      </div>
      {prichina && (v === "brak" || v === "zamena") && <p className="text-sm text-secondary" data-testid="prichina-braka">{`Брак: ${prichina}`}</p>}
      {knopki.length > 0 && !ask && (
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="knopki-vladelca">
          {knopki.map((a) => <Button key={a} size="md" color={a === "brak" ? "secondary-destructive" : "secondary"} isDisabled={busy} onPress={() => onAsk(a)}>{KNOPKA_LABEL[a]}</Button>)}
        </div>
      )}
      {netVPriemke && <p className="note" data-testid="net-v-priemke">Отметить пока нельзя — этого товара ещё нет в приёмке мешей.</p>}
      {ask && (
        <div role="alertdialog" aria-label="Подтверждение отметки" className="flex flex-col gap-2 rounded-xl border border-secondary px-4 py-3" data-testid="podtverzhdenie">
          <p className="text-sm text-primary">{`Отметить «${KNOPKA_LABEL[ask]}»? Станет: ${stanet(ask, v)}.`}</p>
          {ask === "brak" && (
            <div className="flex flex-col gap-1" data-testid="chto-ne-tak">
              <TextArea label="Что не так (по желанию)" rows={3} maxLength={COMMENT_MAX} value={comment} onChange={onComment} isDisabled={busy} placeholder="Например: не тот цвет, кривые ножки" />
              <span className="text-xs text-tertiary">{comment.length > COMMENT_MAX - 100 ? `${comment.length}/${COMMENT_MAX}` : "Не больше 300 символов. Можно оставить пустым."}</span>
            </div>
          )}
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="podtverzhdenie-knopki">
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

/** Состояние панели после нажатия. */
export type Sostoyanie = { status: StatusProverki | null; itog: Itog | null; gk: string | null; msg: Msg };

/**
 * Одна отметка: POST с ключом модели `gk`; успех — новый статус, итог и ключ из ответа; отказ — фраза по коду (не по числу), состояние прежнее.
 * Код `stale` (модель пересобрали) — ещё и перечитываем карточку: свежий ключ, статус и итог, чтобы повторное нажатие прошло.
 */
export async function otmetit(api: Api, mid: number, id: string, d: Deystvie, gk: string, bylo: { status: StatusProverki | null; itog: Itog | null }, comment?: string): Promise<Sostoyanie> {
  try {
    const r = await api.otmetka(mid, id, d, gk, d === "brak" ? kommentarOf(comment) : undefined);
    const to = itogOf(r) ?? itogOfStatus(r.status_proverki);
    return { status: r.status_proverki, itog: to, gk: r.gk, msg: { kind: "ok", text: `Отмечено: «${KNOPKA_LABEL[d]}»${to ? ` — ${ITOG_LABEL[to].toLowerCase()}` : ""}.` } };
  } catch (e) {
    const code = e instanceof ApiError ? e.code : null;
    const msg: Msg = { kind: "err", text: otmetkaOshibka(code, e instanceof ApiError ? e.status : null) };
    if (code === "stale") {
      try {
        const k = (await api.tovar(mid, id)).tovar;
        return { status: k.status_proverki, itog: itogOf(k), gk: k.gk, msg };
      } catch { /* карточку не перечитали — ключ прежний, повтор снова даст «Модель обновилась» */ }
    }
    return { ...bylo, gk, msg };
  }
}

export function ProverkaPanel({ mid, id, status: initial, itog: initialItog = null, gk: initialGk = null, prichina: initialPrichina = null, rol = "sotrudnik", api = realApi }: { mid: number; id: string; status: StatusProverki | null; itog?: Itog | null; gk?: string | null; /** Причина брака из карточки (`proverka.brak_comment`). */ prichina?: string | null; rol?: Rol; api?: Api }) {
  const [status, setStatus] = useState<StatusProverki | null>(initial);
  const [itog, setItog] = useState<Itog | null>(initialItog);
  const [gk, setGk] = useState<string | null>(initialGk);
  const [ask, setAsk] = useState<Act | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");
  const [prichina, setPrichina] = useState<string | null>(initialPrichina);

  const send = async (d: Deystvie) => {
    if (!gk) return;
    setBusy(true);
    const r = await otmetit(api, mid, id, d, gk, { status, itog }, comment);
    setStatus(r.status);
    setItog(r.itog);
    setGk(r.gk);
    setMsg(r.msg);
    // отметка прошла: «Брак» с причиной — показываем её сразу (повтор «Брак» сервер не перезаписывает — остаётся прежняя); любая другая отметка причину снимает
    if (r.msg?.kind === "ok") setPrichina(d === "brak" ? (itog === "brak" || itog === "zamena" ? prichina : kommentarOf(comment) ?? null) : null);
    setBusy(false);
    setAsk(null);
    setComment("");
  };

  return (
    <ProverkaView
      status={status} itog={itog} gk={gk} rol={rol} ask={ask} msg={msg} busy={busy} comment={comment} prichina={prichina} onComment={setComment}
      onAsk={(a) => { setMsg(null); setComment(""); setAsk(a); }}
      onNo={() => { setAsk(null); setComment(""); }}
      onYes={() => { if (ask) void send(ask); }}
    />
  );
}
