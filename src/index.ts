#!/usr/bin/env node
import { execSync } from "child_process";

function getDiff(): string {
  try { return execSync("git diff --cached", { encoding: "utf-8" }); }
  catch { return "No staged changes found."; }
}

function generateCommitMessage(diff: string): string {
  const lines = diff.split("\n").filter(l => l.startsWith("+") || l.startsWith("-"));
  const files = diff.match(/^\+\+\+ b\/(.+)/gm)?.map(f => f.replace("+++ b/", "")) || [];
  const hasFeature = diff.toLowerCase().includes("feat");
  const hasFix = diff.toLowerCase().includes("fix");
  const type = hasFeature ? "feat" : hasFix ? "fix" : "chore";
  const scope = files[0]?.split("/")[0] || "general";
  const desc = `update ${files.length} file(s) with ${lines.length} change(s)`;
  return `${type}(${scope}): ${desc}`;
}

const diff = getDiff();
console.log(generateCommitMessage(diff));
