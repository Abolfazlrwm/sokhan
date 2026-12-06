// ESLint flat config (audit WEB-01): Next.js core-web-vitals and TypeScript
// rules. Run with `npm run lint`; `npm run check` adds type-checking and the
// message-catalogue parity check.
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { FlatCompat } from "@eslint/eslintrc";

const compat = new FlatCompat({ baseDirectory: dirname(fileURLToPath(import.meta.url)) });

const config = [
  { ignores: [".next/**", "node_modules/**", "out/**", "next-env.d.ts"] },
  ...compat.extends("next/core-web-vitals", "next/typescript"),
];

export default config;
