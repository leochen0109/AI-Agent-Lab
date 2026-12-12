// Copy the static export (out/) to ../web, replacing the previous build.
import { cpSync, existsSync, rmSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, "..", "out");
const dst = join(here, "..", "..", "web");
if (!existsSync(join(src, "index.html"))) { console.error("out/index.html missing: run next build first"); process.exit(1); }
rmSync(dst, { recursive: true, force: true });
cpSync(src, dst, { recursive: true });
// Next on Windows emits __next.route/__PAGE__.txt while the router requests a dotted filename.
for (const page of readdirSync(dst, { withFileTypes: true })) {
  if (!page.isDirectory()) continue;
  const dir = join(dst, page.name);
  const segment = "__next." + page.name;
  const nested = join(dir, segment, "__PAGE__.txt");
  if (existsSync(nested)) cpSync(nested, join(dir, segment + ".__PAGE__.txt"));
}
console.log(`published ${src} -> ${dst}`);
