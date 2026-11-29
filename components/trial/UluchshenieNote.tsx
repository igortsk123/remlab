"use client";

// Э4, служебная строка улучшателя (T-try-S3, часть 2; план try-uluchshatel-01 «После чтения»): «читали: исходник + улучшенное» / «только исходник — причина»,
// «Посмотреть улучшенное» (крупно, `SheetZoom`) и «Посмотреть задание» (текст, ушедший улучшателю и читателю). Только на странице владельца (ключ `o`, ADR-0418);
// улучшателя не было (поля нет) — ничего не рисуется.

import { useCallback, useState } from "react";
import c from "@/components/trial/check.module.css";
import { SheetZoom } from "@/components/trial/SheetZoom";
import type { EtazhiBlock } from "@/contracts/trial";
import { ownerUluchshHref, uluchshenieLine, uluchshenieTask } from "@/lib/trial/owner-check";

export function UluchshenieNote({ id, o, e }: { id: string; o: string; e: EtazhiBlock }) {
  const [zoom, setZoom] = useState(false);
  const [task, setTask] = useState(false);
  const closeZoom = useCallback(() => setZoom(false), []);
  const u = e.uluchshenie;
  if (!u) return null;
  const text = uluchshenieTask(u);
  return (
    <div className={c.uluch} data-testid="check-uluchsh">
      <p className={c.meta} data-testid="check-uluchsh-line">{uluchshenieLine(e)}</p>
      <div className={c.uluchBtns}>
        {u.chitali === "ishodnik+uluchshennoe" ? (
          <button type="button" className={c.linkBtn} onClick={() => setZoom(true)} data-testid="check-uluchsh-look">Посмотреть улучшенное</button>
        ) : null}
        <button type="button" className={c.linkBtn} aria-expanded={task} onClick={() => setTask((v) => !v)} data-testid="check-uluchsh-task">
          {task ? "Скрыть задание" : "Посмотреть задание"}
        </button>
      </div>
      {task ? (
        <pre className={c.taskText} data-testid="check-uluchsh-task-text">{text ?? `Задание версии ${u.versiya} в этой сборке не хранится.`}</pre>
      ) : null}
      {zoom ? <SheetZoom src={ownerUluchshHref(id, o)} label="Улучшенный лист" onClose={closeZoom} /> : null}
    </div>
  );
}
