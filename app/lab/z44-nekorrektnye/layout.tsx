import type { ReactNode } from "react";
import { LabRamka } from "@/components/lab/LabRamka";

// Вошедший админ на тест-сайте — внутри рамки «Админ», иначе как было (Z177-q24, `components/lab/LabRamka.tsx`).
// Страница сама спрашивает доступ (`reviewerOk`, он же пускает админа при флаге) — рамка только вокруг, вход не меняет.
export default function Layout({ children }: { children: ReactNode }) {
  return <LabRamka>{children}</LabRamka>;
}
