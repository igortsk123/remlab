import { FlatCompat } from "@eslint/eslintrc";
import tsParser from "@typescript-eslint/parser";
import tsPlugin from "@typescript-eslint/eslint-plugin";

const compat = new FlatCompat({ baseDirectory: import.meta.dirname });

export default [
  ...compat.config({ extends: ["next/core-web-vitals", "next/typescript"] }),
  { ignores: [".next/**", "node_modules/**"] },
  // Вход в «Админ» и кабинет — проверка асинхронная (isAdminRequest, partnerOfRequest): `!promise` всегда ложь, ручка пускает всех без входа
  // (Z130, CI 25.12, c9aeea63f: четыре вызова без await отдавали 200). Типизированные правила — только на ручках и коде входа, чтобы не удлинять lint всего сайта.
  {
    files: ["app/api/admin/**/*.ts", "app/api/lk/**/*.ts", "lib/admin/**/*.ts", "lib/lk/**/*.ts"],
    languageOptions: { parser: tsParser, parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname } },
    plugins: { "@typescript-eslint": tsPlugin },
    rules: {
      "@typescript-eslint/no-misused-promises": ["error", { checksConditionals: true, checksVoidReturn: false, checksSpreads: false }],
      "@typescript-eslint/no-floating-promises": "error",
    },
  },
];
