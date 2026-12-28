#!/usr/bin/env node
// Start the JSON bridge and the Next.js UI together.
// From the repo root: pnpm dev

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createConnection, createServer } from "node:net";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as sleep } from "node:timers/promises";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const BRIDGE_PORT = 8765;
const UI_PORT = 3001;
const isWin = process.platform === "win32";

const children = [];
let shuttingDown = false;

function findPython() {
  const candidates = isWin
    ? [
        join(ROOT, ".venv", "Scripts", "python.exe"),
        join(ROOT, "venv", "Scripts", "python.exe"),
      ]
    : [
        join(ROOT, ".venv", "bin", "python"),
        join(ROOT, "venv", "bin", "python"),
      ];
  return candidates.find((path) => existsSync(path)) ?? null;
}

function portBusy(port) {
  return new Promise((resolve) => {
    const server = createServer();
    server.once("error", () => resolve(true));
    server.once("listening", () => {
      server.close(() => resolve(false));
    });
    server.listen(port, "127.0.0.1");
  });
}

function portOpen(port) {
  return new Promise((resolve) => {
    const socket = createConnection({ host: "127.0.0.1", port });
    socket.setTimeout(250);
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("timeout", () => {
      socket.destroy();
      resolve(false);
    });
    socket.once("error", () => resolve(false));
  });
}

function prefixStream(stream, prefix) {
  let buf = "";
  stream.setEncoding("utf8");
  stream.on("data", (chunk) => {
    buf += chunk;
    const lines = buf.split(/\r?\n/);
    buf = lines.pop() ?? "";
    for (const line of lines) {
      process.stdout.write(`${prefix}${line}\n`);
    }
  });
  stream.on("end", () => {
    if (buf) process.stdout.write(`${prefix}${buf}\n`);
  });
}

function start(command, args, options) {
  const child = spawn(command, args, {
    cwd: ROOT,
    env: process.env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
    ...options,
  });
  children.push(child);
  return child;
}

function killTree(child) {
  if (!child?.pid || child.exitCode !== null) return;
  if (isWin) {
    spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
      stdio: "ignore",
      windowsHide: true,
    });
    return;
  }
  try {
    child.kill("SIGTERM");
  } catch {
    // already gone
  }
}

function shutdown(code = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  for (const child of children) killTree(child);
  setTimeout(() => process.exit(code), 250);
}

function fail(message) {
  console.error(message);
  shutdown(1);
}

function waitForLogs() {
  return sleep(150);
}

const python = findPython();
if (!python) {
  fail(
    "Missing a virtualenv Python. Create .venv or venv, then install with: pip install -e \".[dev]\"",
  );
}

if (!existsSync(join(ROOT, "web", "node_modules"))) {
  fail("Missing web/node_modules. Run: npm install --prefix web");
}

const nextBin = join(ROOT, "web", "node_modules", "next", "dist", "bin", "next");
if (!existsSync(nextBin)) {
  fail("Missing Next.js in web/node_modules. Run: npm install --prefix web");
}

if (await portBusy(BRIDGE_PORT)) {
  fail(`Port ${BRIDGE_PORT} is already in use. Stop the existing bridge, then run pnpm dev again.`);
}

if (await portBusy(UI_PORT)) {
  fail(`Port ${UI_PORT} is already in use. Stop the existing UI, then run pnpm dev again.`);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
if (isWin) process.on("SIGBREAK", () => shutdown(0));

console.log(`Starting bridge on http://127.0.0.1:${BRIDGE_PORT}`);
const bridge = start(python, ["-m", "outreach", "ui"], {
  env: {
    ...process.env,
    PYTHONUNBUFFERED: "1",
    PYTHONPATH: [join(ROOT, "src"), process.env.PYTHONPATH].filter(Boolean).join(isWin ? ";" : ":"),
  },
});
prefixStream(bridge.stdout, "[bridge] ");
prefixStream(bridge.stderr, "[bridge] ");
bridge.on("exit", async (code) => {
  if (shuttingDown) return;
  await waitForLogs();
  fail(`Bridge stopped${code ? ` with exit code ${code}` : "."}`);
});

let ready = false;
for (let i = 0; i < 40; i += 1) {
  if (await portOpen(BRIDGE_PORT)) {
    ready = true;
    break;
  }
  if (bridge.exitCode !== null) {
    fail(`Bridge exited before it started listening on port ${BRIDGE_PORT}.`);
  }
  await sleep(250);
}

if (!ready) {
  fail(`Bridge did not start listening on port ${BRIDGE_PORT}.`);
}

console.log(`Starting UI on http://127.0.0.1:${UI_PORT}`);
const ui = start(process.execPath, [nextBin, "dev", "-H", "127.0.0.1", "-p", String(UI_PORT)], {
  cwd: join(ROOT, "web"),
});
prefixStream(ui.stdout, "[ui] ");
prefixStream(ui.stderr, "[ui] ");
ui.on("exit", async (code) => {
  if (shuttingDown) return;
  await waitForLogs();
  fail(`UI stopped${code ? ` with exit code ${code}` : "."}`);
});

console.log(`Open http://127.0.0.1:${UI_PORT}`);
console.log("Press Ctrl+C to stop both.");
