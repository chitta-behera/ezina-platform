import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const config = [
  ...nextVitals,
  ...nextTs,
  { ignores: [".next/**", "next-env.d.ts"] },
  // Documents are served by ezina-core behind the session cookie; next/image can't optimise them.
  { rules: { "@next/next/no-img-element": "off" } },
];

export default config;
