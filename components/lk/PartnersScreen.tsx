"use client";

// «Админ → Партнёры» целиком: список + окна «Пакет партнёра» и «Добавить партнёра». После сохранения список перечитывается, сверху — строка о результате.

import { useState } from "react";
import { PartnersView } from "@/components/lk/PartnersView";
import { AccessDialog } from "@/components/lk/AccessDialog";
import { PredelyDialog } from "@/components/lk/PredelyDialog";
import type { PartnerItem } from "@/lib/admin/partners";
import { PackageDialog, type PackageTarget, type Saved } from "@/components/lk/PackageDialog";
import { num } from "@/lib/admin/partners-view";
import { AccessDialog as StopDialog, type AccessTarget } from "@/components/lk/NachisleniyaDialogs";

export function PartnersScreen() {
  const [target, setTarget] = useState<PackageTarget | null>(null);
  const [access, setAccess] = useState<PartnerItem | null>(null);
  const [predely, setPredely] = useState<PartnerItem | null>(null);
  const [stop, setStop] = useState<AccessTarget | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [done, setDone] = useState<string | null>(null);

  return (
    <>
      <PartnersView onAdd={() => setTarget({ kind: "add" })} onEdit={(p) => setTarget({ kind: "edit", partner: p })} onAccess={setAccess} onPredely={setPredely} onStop={(p) => setStop({ id: p.id, name: p.name, stopped: p.stopped })} reloadKey={reloadKey} notice={done} />
      <StopDialog target={stop} onClose={() => setStop(null)} onDone={(m) => { setStop(null); setReloadKey((k) => k + 1); setDone(m); }} />
      <PredelyDialog partner={predely} onClose={() => setPredely(null)} onChanged={() => setReloadKey((k) => k + 1)} />
      <AccessDialog partner={access} onClose={() => setAccess(null)} onChanged={() => setReloadKey((k) => k + 1)} />
      <PackageDialog
        target={target}
        onClose={() => setTarget(null)}
        onSaved={(s: Saved) => {
          setTarget(null);
          setReloadKey((k) => k + 1);
          setDone(`${s.added ? "Партнёр добавлен" : "Пакет сохранён"}: ${s.name} — осталось ${num(s.remaining)} из ${num(s.size)}.`);
        }}
      />
    </>
  );
}
