"use client";

// Э4, служебный блок улучшателя (T-try-S3, часть 2; план try-uluchshatel-01 «После чтения»; владелец TG 2376): «читали: исходник + улучшенное» / «только
// исходник — причина», «Посмотреть улучшенное» (крупно, `SheetZoom`) и общие служебные кнопки шага — «Задание» и «Комментарий» + «Сохранить» (`StepBox`;
// отметка `learn` с шагом `uluchshatel` — та же ручка, что в окне на Э2). Задание — ТЕКСТ, КАК УШЁЛ улучшателю (совет 110 § 1): шаг `uluchsh` из заданий
// задания-пробы (воркер берёт его из трассы вызова, `try_etazhi.zadanie_uluchsh`); улучшатель не звался (выключен, кэш, лимит) — задания нет, кнопок шага нет.
// Только на странице владельца (ключ `o`, ADR-0418); улучшателя не было (поля нет) — ничего не рисуется.

import { useCallback, useState } from "react";
import c from "@/components/trial/check.module.css";
import { SheetZoom } from "@/components/trial/SheetZoom";
import { StepBox, useOwnerZadaniya, zadanieHead } from "@/components/trial/StepTools";
import type { EtazhiBlock } from "@/contracts/trial";
import { ownerUluchshHref, uluchshenieLine } from "@/lib/trial/owner-check";

export function UluchshenieNote({ id, o, e }: { id: string; o: string; e: EtazhiBlock }) {
  const [zoom, setZoom] = useState(false);
  const closeZoom = useCallback(() => setZoom(false), []);
  const zad = useOwnerZadaniya(id, o)?.find((z) => z.shag === "uluchsh");
  const u = e.uluchshenie;
  if (!u) return null;
  const send = async (comment: string) => {
    const res = await fetch(`/api/trial/${encodeURIComponent(id)}/uluchsh?o=${encodeURIComponent(o)}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ comment }),
    });
    return res.ok;
  };
  return (
    <div className={c.uluch} data-testid="check-uluchsh">
      <p className={c.meta} data-testid="check-uluchsh-line">{uluchshenieLine(e)}</p>
      {u.chitali === "ishodnik+uluchshennoe" ? (
        <div className={c.uluchBtns}>
          <button type="button" className={c.linkBtn} onClick={() => setZoom(true)} data-testid="check-uluchsh-look">Посмотреть улучшенное</button>
        </div>
      ) : null}
      {zad ? <StepBox shag="uluchshatel" title={zad.nazvanie} head={zadanieHead(zad)} text={zad.text} send={send} /> : null}
      {zoom ? <SheetZoom src={ownerUluchshHref(id, o)} label="Улучшенный лист" onClose={closeZoom} /> : null}
    </div>
  );
}
