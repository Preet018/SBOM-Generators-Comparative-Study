**Repository:** cdxgen/cdxgen

**Title:** Container scan misses npm packages whose `package.json` is stored as a hard link in the image layer

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

When an image layer stores a package's `package.json` as a tar hard-link entry, `cdxgen -t docker` does not report
that package. pnpm installs produce exactly this layout: pnpm hard-links package files out of its content-addressed
store, and when the store sorts first in the layer, every `package.json` under `node_modules/.pnpm/` becomes a
hard-link entry. In the official `ghost:6-alpine` image, 1,302 of the 1,322 `package.json` files under the
application's `.pnpm` directory are hard links, and cdxgen reports none of the application's 890 npm packages.

**Expected**

A hard-linked `package.json` is read like a regular one (its content is the content of the link target, which is
earlier in the same layer). Syft 1.57.2 reports both packages of the probe below.

**Reproduce**

```dockerfile
FROM alpine:3.22
RUN mkdir -p /app/node_modules/regular-pkg /app/node_modules/linked-pkg /a-store \
 && printf '{"name":"regular-pkg","version":"1.0.0"}\n' > /app/node_modules/regular-pkg/package.json \
 && printf '{"name":"linked-pkg","version":"2.0.0"}\n' > /a-store/linked-pkg.json \
 && ln /a-store/linked-pkg.json /app/node_modules/linked-pkg/package.json
```

```sh
docker build -t hardlink-probe . && docker save -o probe.tar hardlink-probe
cdxgen -t docker probe.tar -o bom.json
jq -r '.components[].purl' bom.json | grep npm
```

Actual: only `pkg:npm/regular-pkg@1.0.0`. Expected: also `pkg:npm/linked-pkg@2.0.0`.

**Context**

Found while comparing SBOM generators against a verified ground truth of container images.
