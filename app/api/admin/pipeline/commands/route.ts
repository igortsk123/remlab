// POST /api/admin/pipeline/commands — команда владельца конвейеру каталога (план Астры №1008): остановить, повторить, продолжить, передать на разбор.
// Только владелец (остальным 404); повтор той же команды не запускает вторую работу. Логика — `lib/admin/pipeline-command.ts`.

import { handlePipelineCommand } from "@/lib/admin/pipeline-command";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  return handlePipelineCommand(req);
}
