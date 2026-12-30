"use strict";
// REN-343: ESLint's one config, read by bin/health.py (eslint_items) and by nothing the server runs. The rules are
// @eslint/js's recommended set and nothing else: no style rule, and no rule of the set is switched off. A rule is
// switched off only here, on one line with its reason; the code holds no eslint-disable comment, and bin/health.py
// runs ESLint with --no-inline-config, so one written there hides nothing.
// CommonJS, so that an ESLint named by JOBSEARCHAI_ESLINT (a tree without node_modules/) finds the two packages below
// through NODE_PATH, which bin/health.py sets to that ESLint's node_modules.
const js = require("@eslint/js");
const globals = require("globals");

module.exports = [
  // Never linted as files: the page's parts are fragments of one script (live.js begins inside the function the
  // parts share) and are linted joined, as served, under the name web/page-script.js (no such file exists);
  // axe.min.js is axe-core's code, not the project's; demo/site/ is the built demo (not in git).
  { ignores: ["web/scripts/**", "bin/fixtures/axe.min.js", "demo/site/**"] },
  js.configs.recommended,
  // The page's script as served: ES2018, the lowest version it parses at (the \p{..} classes in its regular
  // expressions). The browser's globals; the page takes no name from outside its own script (its lists come in its
  // first line, `var LISTS = {...};`, which jobsearchai.page.assemble writes and which is linted with it).
  { files: ["web/page-script.js"], languageOptions: { ecmaVersion: 2018, sourceType: "script", globals: { ...globals.browser } } },
  // The demo's stand-in server, a script of its own in the demo's page: ES2020, for globalThis.
  { files: ["demo/standin.js"], languageOptions: { ecmaVersion: 2020, sourceType: "script", globals: { ...globals.browser } } },
  // The demo's probe, run by Node in the harness: ES2020, for globalThis.
  { files: ["bin/fixtures/demo-probe.js"], languageOptions: { ecmaVersion: 2020, sourceType: "script", globals: { ...globals.node } } },
];
