#!/usr/bin/env node
"use strict";

/**
 * Renders init.sql (which contains a __FLAG__ placeholder) into
 * init.final.sql, which the Dockerfile then feeds to the `sqlite3` CLI to
 * produce directory.db at build time. Kept as a standalone script (not part
 * of the TS build) since it only ever runs once, during the Docker build.
 */

const fs = require("node:fs");
const path = require("node:path");

const FLAG_PLACEHOLDER = "__FLAG__";
const DEFAULT_FLAG = "WPCTF{redacted}";

/**
 * Substitutes every occurrence of the FLAG placeholder in `template` with
 * `flag`, escaping single quotes so the result is always a safe SQL string
 * literal. Flags are organizer-controlled, not attacker input, but escaping
 * costs nothing and keeps this correct for any flag text.
 */
function renderInitSql(template, flag) {
  const escaped = flag.replace(/'/g, "''");
  return template.split(FLAG_PLACEHOLDER).join(escaped);
}

function main() {
  const templatePath = process.argv[2] ?? path.join(__dirname, "..", "..", "init.sql");
  const outputPath = process.argv[3] ?? path.join(__dirname, "..", "..", "init.final.sql");

  const flag =
    process.env.FLAG && process.env.FLAG.length > 0 ? process.env.FLAG : DEFAULT_FLAG;

  const template = fs.readFileSync(templatePath, "utf8");
  const rendered = renderInitSql(template, flag);
  fs.writeFileSync(outputPath, rendered);

  console.log(`Rendered ${templatePath} -> ${outputPath} (flag length: ${flag.length})`);
}

if (require.main === module) {
  main();
}

module.exports = { renderInitSql, FLAG_PLACEHOLDER, DEFAULT_FLAG };
