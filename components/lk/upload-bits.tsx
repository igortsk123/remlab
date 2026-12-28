// Общие мелочи экранов «Все загрузки», карточки и журнала просмотров: цвета меток, прочерк, плашка с точкой.

import { BadgeWithDot } from "@/components/base/badges/badges";
import type { Activation, UploadStatus } from "@/lib/admin/uploads-view";

export type Color = "success" | "warning" | "error" | "gray";
export const STATUS_COLOR: Record<UploadStatus, Color> = { done: "success", running: "warning", queued: "gray", failed: "error", cancelled: "gray", expired: "warning", revoked: "gray" };
export const ACT_COLOR: Record<Activation, Color> = { yes: "success", no: "gray", open: "gray" };

export const dash = (v: string | null | undefined): string => v ?? "—";

export function Pill({ color, children }: { color: Color; children: string }) {
  return (
    <BadgeWithDot type="pill-color" size="sm" color={color}>
      {children}
    </BadgeWithDot>
  );
}
