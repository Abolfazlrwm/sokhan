// ESLint flat config (audit WEB-01): Next.js core-web-vitals and TypeScript
// rules. eslint-config-next 16 ships native flat configs, so no
// FlatCompat/eslintrc bridge is needed. Run with `npm run lint`;
// `npm run check` adds type-checking and the message-catalogue parity check.
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypeScript from "eslint-config-next/typescript";

const config = [
  { ignores: [".next/**", "node_modules/**", "out/**", "test-results/**", "next-env.d.ts"] },
  ...nextVitals,
  ...nextTypeScript,
];

export default config;
