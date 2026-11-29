import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// Untrusted text (LLM answers, chunks, transcripts) is rendered as text only: no raw HTML sinks.
const noHtmlSinks = {
  rules: {
    "react/no-danger": "error",
    "no-restricted-properties": [
      "error",
      { property: "innerHTML", message: "Render untrusted text as text, never as HTML." },
      { property: "outerHTML", message: "Render untrusted text as text, never as HTML." },
    ],
    "no-restricted-syntax": [
      "error",
      { selector: "CallExpression[callee.property.name='insertAdjacentHTML']", message: "No HTML sinks." },
    ],
  },
};

const config = [
  ...nextVitals,
  ...nextTs,
  noHtmlSinks,
  { ignores: [".next/**", "node_modules/**", "templates/**", "lib/openapi.d.ts", "next-env.d.ts"] },
];

export default config;
