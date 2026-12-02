**Repository:** cdxgen/cdxgen

**Title:** Container scan never looks inside pnpm's `node_modules/.pnpm` virtual store

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

For an installed Node application without a lockfile in the image, the `node_modules` fallback collects
`**/node_modules/**/package.json`, but the file search runs with `dot: false` (`getAllFiles(..., includeDot)`), so the
dot-directory `node_modules/.pnpm`, where pnpm keeps every real package, is never traversed. Packages that exist only
in a pnpm store are therefore never reported, independently of the hard-link issue (#…).

In `ghost:6-alpine`, 1,128 npm package identities exist only inside a `.pnpm` store; cdxgen 13.9.0 reports none
of them. The few ghost-cli packages it does report are also installed globally outside `.pnpm`.

**Expected**

The image scanner also searches `node_modules/.pnpm/*/node_modules/*/package.json` (or reads
`node_modules/.pnpm/lock.yaml` / `node_modules/.modules.yaml`, which pnpm writes into every install).

**Reproduce**

```sh
docker pull ghost:6-alpine@sha256:baa6dbff91a28ba36c526d1f6e761deb2efe3c238c630c3f318b62f258c2d76e
docker save -o ghost.tar ghost:6-alpine
cdxgen -t docker ghost.tar -o bom.json
jq '[.components[] | select(.purl|startswith("pkg:npm"))] | length' bom.json
find <exported rootfs>/var/lib/ghost -path '*node_modules/.pnpm/*/node_modules/*/package.json' | wc -l
```

**Context**

Found while comparing SBOM generators against a verified ground truth of container images. Related: #4890 (pnpm
store names in lock files).
