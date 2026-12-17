"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import s from "./z44.module.css";

// «Разобрано» + заметка владельца → POST /api/lab/z44-nekorrektnye/<id>; разобранный случай показывает заметку и время.
export function Razobrano({ id, status, note, razobranaAt }: { id: string; status: "novaya" | "razobrana"; note: string | null; razobranaAt: string | null }) {
  const router = useRouter();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (status === "razobrana") {
    return (
      <div className={s.razbor} data-testid="z44-razobrano-uzhe">
        <span className={s.bDone}>разобран</span>
        <span>{razobranaAt ?? ""}</span>
        <span data-testid="z44-zametka">{note ? `Заметка: ${note}` : "Заметки нет."}</span>
      </div>
    );
  }

  async function send() {
    setBusy(true);
    setErr(null);
    try {
      const r = await fetch(`/api/lab/z44-nekorrektnye/${encodeURIComponent(id)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note: text }) });
      if (!r.ok) throw new Error(r.status === 401 ? "нужно войти заново" : `не сохранилось (${r.status})`);
      router.refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "не сохранилось");
      setBusy(false);
    }
  }

  return (
    <div className={s.razbor}>
      <input aria-label="Заметка" placeholder="Заметка (что с этим случаем)" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} data-testid="z44-zametka-pole" />
      <button type="button" onClick={() => void send()} disabled={busy} data-testid="z44-razobrano">Разобрано</button>
      {err && <p className={s.err} role="alert">{err}</p>}
    </div>
  );
}
