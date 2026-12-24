#!/usr/bin/env node
// Z119: инструкция партнёру и пример программы (`docs/partner-api-v1/`) → `lib/partner-api/doc-files.ts` для страницы «Документация API».
// Папка docs не входит в образ сайта (.dockerignore) — страница берёт тексты из этого модуля. Источник — README.md и primer.mjs:
// правите их и запускаете `node tools/ops/partner_api_doc_files.mjs`; `--check` — только сверить (тест `partner-docs` делает то же).
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "../..");
const DIR = path.join(ROOT, "docs/partner-api-v1");
const OUT = path.join(ROOT, "lib/partner-api/doc-files.ts");

const md = readFileSync(path.join(DIR, "README.md"), "utf8");
const primer = readFileSync(path.join(DIR, "primer.mjs"), "utf8");
const text =
  "// СОЗДАН tools/ops/partner_api_doc_files.mjs из docs/partner-api-v1/ — руками не править (тест partner-docs сверяет с источником).\n" +
  `export const PARTNER_API_DOC_MD: string = ${JSON.stringify(md)};\n` +
  `export const PARTNER_API_PRIMER: string = ${JSON.stringify(primer)};\n`;

if (process.argv.includes("--check")) {
  const cur = (() => {
    try {
      return readFileSync(OUT, "utf8");
    } catch {
      return "";
    }
  })();
  if (cur !== text) {
    console.error("lib/partner-api/doc-files.ts отстал от docs/partner-api-v1 — запустите node tools/ops/partner_api_doc_files.mjs");
    process.exit(1);
  }
  console.log("doc-files.ts совпадает с docs/partner-api-v1");
} else {
  writeFileSync(OUT, text);
  console.log("записан", path.relative(ROOT, OUT));
}
