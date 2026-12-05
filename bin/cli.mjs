#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import readline from "node:readline/promises";
import { stdin as input, stdout as output } from "node:process";
import fs from "node:fs";
import path from "node:path";

const REPO = "Venkatasai6789/linkedin-carousel-engine";

function run(cmd, args) {
  const res = spawnSync(cmd, args, { stdio: "inherit", shell: process.platform === "win32" });
  return res.status ?? 1;
}

async function main() {
  const args = process.argv.slice(2);
  console.log("\nSkill LinkedIn Carousel Automation (v2.0.0)");
  console.log("Installing IDE Skills via `npx skills add`...\n");

  const skillArgs = [
    "--yes",
    "skills",
    "add",
    fs.existsSync(path.resolve(".agents/skills/skill-linkedin-carousel-automation/SKILL.md")) ? "." : REPO,
    "--all",
    ...(args.includes("--global") || args.includes("-g") ? ["-g"] : []),
  ];
  const code = run("npx", skillArgs);
  if (code !== 0) {
    console.warn("Warning: `npx skills add` exited with non-zero status; continuing setup check.");
  }

  // If inside cloned Python project with uv available, offer interactive Drive vs Pinterest asset hydration
  if (fs.existsSync(path.resolve("pyproject.toml")) && fs.existsSync(path.resolve("src/carousel_engine"))) {
    let source = args.find((a) => a.startsWith("--source="))?.split("=")[1] ?? null;
    if (!source && input.isTTY) {
      const rl = readline.createInterface({ input, output });
      console.log("\nChoose layout & design-system asset source:");
      console.log("  [1] Download curated Design System pack from Google Drive (Recommended — 439 slides)");
      console.log("  [2] Scrape fresh layouts from Pinterest / Behance / PostNitro");
      console.log("  [3] Skip images for now (JSON telemetry & Skill .md only)");
      const ans = (await rl.question("Select [1/2/3] (default 1): ")).trim().toLowerCase();
      rl.close();
      source = ans === "2" || ans === "pinterest" ? "pinterest" : ans === "3" || ans === "skip" ? "skip" : "gdrive";
    }
    if (source) {
      process.exit(run("uv", ["run", "carousel-engine", "setup", "--source", source, "--yes"]));
    }
  } else {
    console.log("\nIDE Skills installed! To run the full Python engine + Google Drive hydration locally:");
    console.log(`  git clone https://github.com/${REPO}.git && cd linkedin-carousel-engine`);
    console.log("  uv sync && uv run carousel-engine setup\n");
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
