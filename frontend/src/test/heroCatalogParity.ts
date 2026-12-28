/// <reference types="node" />
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const invalidCatalog = () => new Error("Invalid simulator hero catalog");

function stringEnd(source: string, start: number): number {
  for (let index = start + 1; index < source.length; index++) {
    if (source[index] === "\\") index++;
    else if (source[index] === '"') return index + 1;
  }
  throw invalidCatalog();
}

// Skip values structurally without decoding, inspecting or retaining their fields.
function valueEnd(source: string, start: number): number {
  if (source[start] === '"') return stringEnd(source, start);
  if (source[start] !== "[" && source[start] !== "{") {
    let end = start;
    while (end < source.length && !/[\s,}\]]/.test(source[end])) end++;
    if (end === start) throw invalidCatalog();
    return end;
  }
  const closing: string[] = [];
  for (let index = start; index < source.length; index++) {
    const character = source[index];
    if (character === '"') index = stringEnd(source, index) - 1;
    else if (character === "[") closing.push("]");
    else if (character === "{") closing.push("}");
    else if (character === "]" || character === "}") {
      if (closing.pop() !== character) throw invalidCatalog();
      if (closing.length === 0) return index + 1;
    }
  }
  throw invalidCatalog();
}

/** Decode ONLY the selected top-level field, never the complete artifact.
 * This is a canonical-field projector, not a general JSON validator. Escaped
 * top-level keys fail closed, including aliases of the authorized field name.
 * Errors deliberately omit input excerpts, even for malformed selected JSON.
 */
export function extractSimulatorHeroes(source: string): string[] {
  let cursor = 0;
  const whitespace = () => {
    while (/\s/.test(source[cursor] ?? "") && cursor < source.length) cursor++;
  };
  whitespace();
  if (source[cursor++] !== "{") throw invalidCatalog();
  whitespace();
  let selected: string | undefined;
  while (source[cursor] !== "}") {
    if (source[cursor] !== '"') throw invalidCatalog();
    const keyEnd = stringEnd(source, cursor);
    const key = source.slice(cursor, keyEnd);
    if (key.includes("\\")) throw invalidCatalog();
    cursor = keyEnd;
    whitespace();
    if (source[cursor++] !== ":") throw invalidCatalog();
    whitespace();
    const start = cursor;
    cursor = valueEnd(source, start);
    if (key === '"simulator_heroes"') {
      if (selected !== undefined) throw invalidCatalog();
      selected = source.slice(start, cursor);
    }
    whitespace();
    if (source[cursor] === "}") break;
    if (source[cursor++] !== ",") throw invalidCatalog();
    whitespace();
    if (source[cursor] === "}") throw invalidCatalog();
  }
  cursor++;
  whitespace();
  if (cursor !== source.length || selected === undefined || selected[0] !== "[") throw invalidCatalog();
  let names: unknown;
  try {
    names = JSON.parse(selected);
  } catch {
    throw invalidCatalog();
  }
  if (!Array.isArray(names) || names.length === 0 || names.some((name) => typeof name !== "string")) {
    throw invalidCatalog();
  }
  return names;
}

/** #140 owner authorization: this read projects simulator_heroes only.
 * Path resolution is source-relative and ignores all runtime pool overrides.
 * Node fs is used instead of a Vite JSON import or asset URL transformation.
 */
export function readCommittedSimulatorHeroes(
  readFile: (path: string, encoding: "utf8") => string = readFileSync,
): string[] {
  const artifact = resolve(dirname(fileURLToPath(import.meta.url)),
    "../../../backend/services/modeling/mvp_artifacts/contextual-v1-dori.json");
  return extractSimulatorHeroes(readFile(artifact, "utf8"));
}

export function compareCatalogs(frontend: readonly string[], backend: readonly string[]) {
  const duplicates = (names: readonly string[]) => {
    const seen = new Set<string>();
    const repeated = new Set<string>();
    for (const name of names) {
      if (seen.has(name)) repeated.add(name);
      seen.add(name);
    }
    return [...repeated].sort();
  };
  const frontendNames = new Set(frontend);
  const backendNames = new Set(backend);
  return {
    frontendDuplicates: duplicates(frontend),
    backendDuplicates: duplicates(backend),
    missingFromFrontend: [...backendNames].filter((name) => !frontendNames.has(name)).sort(),
    extraInFrontend: [...frontendNames].filter((name) => !backendNames.has(name)).sort(),
  };
}
