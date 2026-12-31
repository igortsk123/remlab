import type { ReactNode } from "react";
import { LabRamka } from "@/components/lab/LabRamka";

// Вошедший админ на тест-сайте — внутри рамки «Админ», иначе как было (Z177-q24, `components/lab/LabRamka.tsx`; Z3184, план Астры №123).
export default function Layout({ children }: { children: ReactNode }) {
  return <LabRamka>{children}</LabRamka>;
}
