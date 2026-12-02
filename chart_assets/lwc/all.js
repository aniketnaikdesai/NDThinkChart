// all.js — the directory entry point for the node gate.
//
// `node --test chart_assets/lwc/` resolves a directory through this
// package.json's `main`, so before Q-9 that command executed only the
// envelope suite and the core-chart suite was never part of it. This file
// loads every suite in the tree, so the documented command actually runs
// them all; each suite stays runnable on its own file too.
//
// The suites were written to run one per process: each one installs its own
// fake `document` / `window` / `LightweightCharts` globals and boots its own
// copy of chart.js (suite-local module state). Requiring them all flat into
// one process made every root hook fire for every suite and left the last
// suite's globals in place, so the gate failed wholesale. Each suite is
// therefore loaded inside its own `describe`, from a fresh module cache, and
// its globals are restored before each of its tests — the same isolation
// `node --test <file>` would give it.
const fs = require("node:fs");
const path = require("node:path");
const { describe, beforeEach } = require("node:test");

// The globals the suites install and swap while they run.
const GLOBALS = ["window", "document", "LightweightCharts",
    "requestAnimationFrame", "navigator", "localStorage"];

function snapshotGlobals() {
    const snap = {};
    for (const key of GLOBALS) {
        snap[key] = Object.prototype.hasOwnProperty.call(globalThis, key)
            ? { present: true, value: globalThis[key] }
            : { present: false };
    }
    return snap;
}

function restoreGlobals(snap) {
    for (const key of GLOBALS) {
        const entry = snap[key];
        if (entry.present) globalThis[key] = entry.value;
        else delete globalThis[key];
    }
}

// Drop this directory's modules so the next suite boots its own chart.js.
function freshModules() {
    for (const name of fs.readdirSync(__dirname)) {
        if (name.endsWith(".js") && name !== "all.js") {
            delete require.cache[path.join(__dirname, name)];
        }
    }
}

// Enumerate every suite in this directory instead of listing them by hand:
// a hand-maintained list silently dropped five suites (controls,
// follow_offset, historical_row, interaction.controls, tz_format) from the
// gate, so the gate's coverage must equal the files on disk.
const suites = fs.readdirSync(__dirname)
    .filter((name) => name.endsWith(".test.js"))
    .sort();

for (const suite of suites) {
    describe(`suite: ${suite}`, () => {
        let globals = null;
        // Registered before the suite's own hooks, so it runs first.
        beforeEach(() => {
            if (globals) restoreGlobals(globals);
        });
        freshModules();
        require(path.join(__dirname, suite));
        globals = snapshotGlobals();
    });
}
