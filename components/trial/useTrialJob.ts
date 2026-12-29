"use client";

// Опрос задания пробы раз в 1,5 с (`app/api/trial/[id]/route.ts`) до финального статуса. Сбой сети — повтор с паузой до 10 с
// и кнопка «Retry now»; 404 — нет такого, 410 — снят по сроку. Таймер — от `elapsedSec` сервера плюс время с ответа
// (часы телефона не участвуют: совпадает с `finished_at − created_at`).

import { useCallback, useEffect, useRef, useState } from "react";
import { trialJobViewS1, type TrialJobViewS1 } from "@/contracts/trial";

export type JobState =
  | { kind: "loading" } | { kind: "missing" } | { kind: "expired" } | { kind: "error" }
  | { kind: "ok"; job: TrialJobViewS1; at: number };

/** Ключ правки из ссылки загрузившего (`?k=`): с ним сервер отдаёт таблицу комнат Э2 (С1). Нет — без таблицы. */
const keyQuery = (): string => {
  if (typeof window === "undefined") return "";
  const k = new URLSearchParams(window.location.search).get("k");
  return k ? `?k=${encodeURIComponent(k)}` : "";
};

const POLL_MS = 1500;
const FINAL = new Set(["done", "failed", "cancelled", "expired"]);

export function useTrialJob(id: string): { state: JobState; offline: boolean; retry(): void } {
  const [state, setState] = useState<JobState>({ kind: "loading" });
  const [offline, setOffline] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fails = useRef(0);
  const alive = useRef(true);

  const poll = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    let next: number | null = POLL_MS;
    try {
      const res = await fetch(`/api/trial/${encodeURIComponent(id)}${keyQuery()}`, { cache: "no-store" });
      if (res.status === 404) { setState({ kind: "missing" }); next = null; }
      else if (res.status === 410) { setState({ kind: "expired" }); next = null; }
      // Z177 n31б (a6): ссылка агента без сеанса кабинета (TRY_LOGIN=1) — 401 login_required: ведём на вход и обратно на свою ссылку (`/try/<id>/open`), а не «Нет связи с сервером»
      else if (res.status === 401) { next = null; window.location.replace(`/lk/vhod?next=${encodeURIComponent(`/try/${id}/open`)}`); }
      else if (!res.ok) throw new Error(String(res.status));
      else {
        const body = (await res.json()) as { job?: unknown };
        const job = trialJobViewS1.parse(body.job);
        setState({ kind: "ok", job, at: performance.now() });
        // текст агента «размеры своими словами» ещё ждёт или применяется — опрос не бросаем и после `done` (Р2-текст)
        if (FINAL.has(job.status) && job.listing !== "accepted" && job.listing !== "applying") next = null;
      }
      fails.current = 0;
      setOffline(false);
    } catch {
      fails.current += 1;
      setOffline(true);
      setState((s) => (s.kind === "loading" && fails.current >= 3 ? { kind: "error" } : s));
      next = Math.min(10_000, POLL_MS * 2 ** fails.current);
    }
    if (alive.current && next !== null) timer.current = setTimeout(() => void poll(), next);
  }, [id]);

  useEffect(() => {
    alive.current = true;
    void poll();
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [poll]);

  const retry = useCallback(() => {
    fails.current = 0;
    setState((s) => (s.kind === "error" ? { kind: "loading" } : s));
    void poll();
  }, [poll]);
  return { state, offline, retry };
}

/** Секунды с загрузки «сейчас»: тикает раз в секунду, пока задание не финальное. */
export function useElapsed(state: JobState): number {
  const [, tick] = useState(0);
  const running = state.kind === "ok" && !FINAL.has(state.job.status);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [running]);
  if (state.kind !== "ok") return 0;
  return running ? state.job.elapsedSec + (performance.now() - state.at) / 1000 : state.job.elapsedSec;
}

// Метка «таблица комнат показана» (секунды от загрузки): время, пока таблица у человека, в таймер не входит (`lib/trial/steps.ts:pauseOf`).
// Сервер момент показа не отдаёт — ставим по тому опросу, на котором страница САМА увидела переход в «ждёт Далее» (до него видела другое состояние);
// страницу открыли уже на таблице — метки нет, `pauseOf` возьмёт начало последней стадии первого захода. Живёт во вкладке (sessionStorage).
const markKey = (id: string) => `remlab-trial-tbl:${id}`;
export function useTableMark(id: string, state: JobState): number | null {
  const [mark, setMark] = useState<number | null>(null);
  const seenOther = useRef(false);
  useEffect(() => {
    try {
      const v = Number(sessionStorage.getItem(markKey(id)));
      if (Number.isFinite(v) && v > 0) setMark(v);
    } catch { /* нет хранилища — без метки */ }
  }, [id]);
  useEffect(() => {
    if (state.kind !== "ok") return;
    if (state.job.komnaty?.state !== "wait") { seenOther.current = true; return; }
    if (!seenOther.current || mark !== null) return;
    const v = state.job.elapsedSec;
    setMark(v);
    try { sessionStorage.setItem(markKey(id), String(v)); } catch { /* нет хранилища */ }
  }, [state, mark, id]);
  return mark;
}

// Имя файла для строки «Plan received» (как в макете): сервер его не отдаёт, помним в этой вкладке. Хранилище может
// быть недоступно (приватный режим) — тогда строки просто нет.
const fileKey = (id: string) => `remlab-trial-file:${id}`;
export function rememberFileName(id: string, name: string): void {
  try { sessionStorage.setItem(fileKey(id), name.slice(0, 120)); } catch { /* нет хранилища — без имени */ }
}
export function useFileName(id: string): string | undefined {
  const [name, setName] = useState<string | undefined>(undefined);
  useEffect(() => {
    try { setName(sessionStorage.getItem(fileKey(id)) ?? undefined); } catch { /* нет хранилища */ }
  }, [id]);
  return name;
}
