// Market Canopy Office: writeMacro reports what the editor did.
// Copyright (C) 2026 Market Canopy LLC
//
// This program is free software: you can redistribute it and/or modify it under
// the terms of the GNU Affero General Public License version 3 as published by
// the Free Software Foundation, together with the additional terms in the
// LICENSE file at the root of this repository.
//
// This program is distributed WITHOUT ANY WARRANTY; without even the implied
// warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
// AGPL at https://www.gnu.org/licenses/agpl-3.0.html.
//
// SPDX-License-Identifier: AGPL-3.0-only
//
// Loads the patched plugin's helpers into a fresh context with a fake editor
// and calls the writeMacro tool of each editor the way engine/register.js does.
// Upstream answered nothing (so the agent heard "Function executed
// successfully") when a macro returned no value, even when the editor never
// ran it; a person asking for a document edit then heard it was done.
//
//   AI_PLUGIN_DIR=<work>/onlyoffice.github.io/sdkjs-plugins/content/ai \
//     node --test tests/ai-plugin

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import vm from "node:vm";

const PLUGIN_DIR = process.env.AI_PLUGIN_DIR;
if (!PLUGIN_DIR) throw new Error("set AI_PLUGIN_DIR to the plugin folder (sdkjs-plugins/content/ai)");

class ToolError extends Error {
  constructor(message) {
    super(message);
    this.name = "ToolError";
  }
}

/** The helpers with an editor whose callCommand answers `answer(code)`. */
function load({ answer, info = {} }) {
  const context = {
    console,
    Asc: {
      scope: {},
      plugin: { info: { editorType: "word", ...info }, tr: (s) => s },
      Editor: {
        getType: () => "word",
        // The editor runs the command in the document and answers what it returned.
        callCommand: async (fn) => answer(fn, context.Asc.scope.macroCode),
      },
    },
  };
  context.window = context;
  context.window.AgentState = { ToolError };
  vm.createContext(context);
  for (const file of ["helperFuncs.js", "helpers.js"]) {
    const source = fs.readFileSync(path.join(PLUGIN_DIR, "scripts", "helpers", file), "utf8");
    vm.runInContext(source, context, { filename: file });
  }
  const writeMacro = (type) => vm.runInContext("HELPERS", context)[type].find((f) => f.name === "writeMacro");
  return { writeMacro };
}

/** An editor that runs the macro: evaluates the command with `Api` in scope. */
const runs = (api) => async (fn, code) => vm.runInNewContext(`(${fn.toString()})()`, { Asc: { scope: { macroCode: code } }, Api: api });

for (const type of ["word", "slide", "cell"]) {
  test(`${type}: a macro the editor never ran is an error, not a success`, async () => {
    const { writeMacro } = load({ answer: async () => undefined });
    await assert.rejects(writeMacro(type).call({ code: "Api.GetDocument().Push(Api.CreateParagraph())" }), (error) => {
      assert.equal(error.name, "ToolError");
      assert.match(error.message, /did not run the macro, so nothing changed/);
      return true;
    });
  });

  test(`${type}: a read-only document is refused before the macro runs`, async () => {
    let ran = false;
    const { writeMacro } = load({ info: { isViewMode: true }, answer: async () => ((ran = true), {}) });
    await assert.rejects(writeMacro(type).call({ code: "1" }), /open read-only/);
    assert.equal(ran, false);
  });

  test(`${type}: a write that returns nothing says it is unconfirmed`, async () => {
    const { writeMacro } = load({ answer: runs({}) });
    const result = await writeMacro(type).call({ code: "var touched = true;" });
    assert.match(result, /ran to the end without an error and returned no value/);
    assert.match(result, /read the changed part back/);
  });

  test(`${type}: a thrown error is reported`, async () => {
    const { writeMacro } = load({ answer: runs({}) });
    await assert.rejects(writeMacro(type).call({ code: "Api.Missing()" }), /TypeError: Api.Missing is not a function/);
  });

  test(`${type}: a read returns its value`, async () => {
    const { writeMacro } = load({ answer: runs({ Text: () => "Hello" }) });
    assert.equal(await writeMacro(type).call({ code: "Api.Text()" }), "Hello");
  });
}
