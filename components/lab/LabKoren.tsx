"use client";

import { createContext, useContext, type ReactNode } from "react";

// Корень страницы конвейера (Z177-q24). Вне рамки «Админ» — свой <main> с прежними полями и шириной (вид не меняется).
// В рамке <main>, поля и ширину даёт каркас (`components/lk/Shell.tsx`) — здесь <div> без них (заголовок — стилем рамки по метке).
const VRamke = createContext(false);

export function LabRamkaFlag({ children }: { children: ReactNode }) {
  return <VRamke.Provider value>{children}</VRamke.Provider>;
}

export const useLabRamka = (): boolean => useContext(VRamke);

// Метка `data-lab-koren` — по ней стиль рамки (`LabRamka.tsx`, LAB_RAMKA_CSS) делает заголовок как у страниц Админа.
export const LAB_KOREN_V_RAMKE = "flex flex-col gap-4";

export function LabKoren({ className, children }: { className: string; children: ReactNode }) {
  return useLabRamka() ? <div data-lab-koren className={LAB_KOREN_V_RAMKE}>{children}</div> : <main className={className}>{children}</main>;
}
