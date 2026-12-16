// ESLint 9 flat config for the KinkVault frontend (CRA/craco, plain JavaScript + JSX).
// Real bugs are errors; style and minor issues are warnings or off.
// The production build is unaffected: cloudflare_build.py builds with DISABLE_ESLINT_PLUGIN=true.
const js = require("@eslint/js");
const react = require("eslint-plugin-react");
const reactHooks = require("eslint-plugin-react-hooks");
const globals = require("globals");

module.exports = [
  {
    ignores: [
      "build/**",
      "node_modules/**",
      "public/**",
      "coverage/**",
      "dist/**",
      "**/*.min.js",
    ],
  },
  js.configs.recommended,
  react.configs.flat.recommended,
  react.configs.flat["jsx-runtime"],
  {
    files: ["**/*.{js,jsx,mjs,cjs}"],
    plugins: { "react-hooks": reactHooks },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      // `process.env.*` is replaced at build time by CRA, so `process` is a known global.
      globals: { ...globals.browser, ...globals.es2021, process: "readonly" },
    },
    settings: { react: { version: "detect" } },
    rules: {
      // Real bugs: errors
      "no-undef": "error",
      "no-unreachable": "error",
      "no-dupe-keys": "error",
      "no-dupe-args": "error",
      "no-duplicate-case": "error",
      "no-const-assign": "error",
      "no-func-assign": "error",
      "no-import-assign": "error",
      "no-unsafe-finally": "error",
      "no-unsafe-optional-chaining": "error",
      "use-isnan": "error",
      "valid-typeof": "error",
      "react-hooks/rules-of-hooks": "error",
      "react/jsx-key": "error",
      "react/jsx-no-duplicate-props": "error",
      "react/jsx-no-undef": "error",
      "react/no-direct-mutation-state": "error",
      // Minor / style: warnings or off
      "react-hooks/exhaustive-deps": "warn",
      "no-unused-vars": ["warn", { args: "none", caughtErrors: "none", ignoreRestSiblings: true }],
      "react/prop-types": "off",
      "react/display-name": "off",
      "react/no-unescaped-entities": "off",
      "no-empty": ["warn", { allowEmptyCatch: true }],
      "no-prototype-builtins": "off",
      "no-case-declarations": "warn",
      "no-useless-escape": "warn",
      "no-cond-assign": ["error", "except-parens"],
      "no-control-regex": "warn",
      "no-misleading-character-class": "warn",
      "no-async-promise-executor": "warn",
      "no-constant-binary-expression": "warn",
      "no-sparse-arrays": "warn",
      "no-extra-boolean-cast": "warn",
      "getter-return": "error",
      "react/jsx-no-target-blank": "warn",
      "react/no-unknown-property": "warn",
    },
  },
  {
    // Node-side CommonJS config and build plugin files
    files: ["*.config.js", "*.config.cjs", "plugins/**/*.js", "scripts/**/*.{js,cjs}"],
    languageOptions: {
      sourceType: "commonjs",
      globals: { ...globals.node },
    },
  },
  {
    // The flat config itself is CommonJS
    files: ["eslint.config.js"],
    languageOptions: { sourceType: "commonjs", globals: { ...globals.node } },
  },
];
