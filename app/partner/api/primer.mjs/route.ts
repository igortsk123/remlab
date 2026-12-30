import { PARTNER_API_PRIMER } from "@/lib/partner-api/doc-files";

// Пример программы партнёра (`docs/partner-api-v1/primer.mjs`) — скачивание со страницы «Инструкция для программиста» (Z119). Открыто без входа, как и страница.
export function GET(): Response {
  return new Response(PARTNER_API_PRIMER, {
    headers: {
      "content-type": "text/javascript; charset=utf-8",
      "content-disposition": 'attachment; filename="primer.mjs"',
      "cache-control": "no-store",
      "x-robots-tag": "noindex, nofollow",
    },
  });
}
