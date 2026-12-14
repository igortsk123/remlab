import type { ReactNode } from "react";
import "@/styles/try-dizajn.css";

// Вид страниц /try до тура — тема показа (владелец 14.12, TG 3283). Сам тур `/try/<id>/tour/` — не страница Next, его макет не касается.
export default function TryLayout({ children }: { children: ReactNode }) {
  return <div className="try-dizajn">{children}</div>;
}
