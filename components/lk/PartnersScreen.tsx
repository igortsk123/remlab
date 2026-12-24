"use client";

// «Админ → Партнёры» целиком: список + окна «Пакет партнёра» и «Добавить партнёра». После сохранения список перечитывается, сверху — строка о результате.

import { useState } from "react";
import { PartnersView } from "@/components/lk/PartnersView";
import { PackageDialog, type PackageTarget, type Saved } from "@/components/lk/PackageDialog";
import { num } from "@/lib/admin/partners-view";

export function PartnersScreen() {
  const [target, setTarget] = useState<PackageTarget | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [done, setDone] = useState<string | null>(null);

  return (
    <>
      <PartnersView onAdd={() => setTarget({ kind: "add" })} onEdit={(p) => setTarget({ kind: "edit", partner: p })} reloadKey={reloadKey} notice={done} />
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
