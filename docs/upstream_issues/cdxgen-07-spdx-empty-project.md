**Repository:** cdxgen/cdxgen

**Title:** `--format cyclonedx,spdx` on a project without components aborts and writes no SBOM at all

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

For a directory in which cdxgen finds no components (for example a C project without a package manager), requesting
both formats makes the SPDX 3.0.1 export fail its own validation ("SpdxDocument ... must include element refs"), and
the whole run exits 1. The CycloneDX file is not written either, although it would be valid on its own.

**Expected**

The CycloneDX output is written regardless, and the SPDX export of an empty BOM is either valid or skipped with a
warning.

**Reproduce**

```sh
mkdir empty && printf 'int main(void){return 0;}\n' > empty/main.c
docker run --rm -v "$PWD/empty:/app" ghcr.io/cdxgen/cdxgen:13.9.0 --format cyclonedx,spdx -o /app/bom.json /app
echo "exit=$?"; ls empty/    # exit=1, no bom.json and no bom.spdx.json
```

With `--format cyclonedx` only, the run succeeds.

**Context**

Found while comparing SBOM generators against a verified ground truth.
