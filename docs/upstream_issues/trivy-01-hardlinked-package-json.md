**Repository:** aquasecurity/trivy

**Title:** npm packages are not detected when their `package.json` is a hard link in the image layer (pnpm installs)

**Version:** Trivy 0.76.2

**What happens**

Trivy skips hard-link entries when it reads image layers (introduced in #2634, "symlinks and hardlinks have no
content in tar reader"). For files whose content is needed, such as a package's `package.json`, this drops the
package. pnpm installs produce exactly this layout: pnpm hard-links package files out of its content-addressed
store, and when the store sorts first in the layer, the `package.json` files under `node_modules/.pnpm/` are stored as
hard-link entries. In the official `ghost:6-alpine` image, 1,302 of the 1,322 `package.json` files under the
application's `.pnpm` directory are hard links, and `trivy image` reports 5 of the application's 890 npm packages.

**Expected**

A hard link is resolved to its target (which appears earlier in the same layer tar) and read like a regular file.
Syft 1.57.2 reports both packages of the probe below.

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
trivy image --input probe.tar --format cyclonedx | jq -r '.components[].purl' | grep npm
```

Actual: only `pkg:npm/regular-pkg@1.0.0`. Expected: also `pkg:npm/linked-pkg@2.0.0`.

**Context**

Found while comparing SBOM generators against a verified ground truth of container images.
