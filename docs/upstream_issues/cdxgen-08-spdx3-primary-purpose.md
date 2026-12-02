**Repository:** cdxgen/cdxgen

**Title:** SPDX 3 output never sets `software_primaryPurpose`, so component types from CycloneDX are lost

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

In the SPDX 3.0.1 JSON-LD written with `--format cyclonedx,spdx`, no `software_Package` carries
`software_primaryPurpose` (0 of 623 packages for a Python service image with 13.9.0; 0 of 459 with 13.2.0). The
CycloneDX `type` of each component (library, application, cryptographic-asset, ...) is therefore not carried over,
and entries that are not software packages (for example CycloneDX `cryptographic-asset` components) become ordinary
packages in SPDX. As a result, the SPDX and CycloneDX outputs of the same run contain different package sets for
about half of our targets.

**Expected**

`software_primaryPurpose` mapped from the CycloneDX component type (library → `library`, application →
`application`, ...), and non-package components either mapped to a fitting element type or omitted.

**Reproduce**

```sh
cdxgen -t docker python-service.tar --format cyclonedx,spdx -o bom.json
jq '[."@graph"[] | select(.type=="software_Package")] | length' bom.spdx.json
jq '[."@graph"[] | select(.type=="software_Package" and has("software_primaryPurpose"))] | length' bom.spdx.json   # 0
```

**Context**

Found while comparing SBOM generators against a verified ground truth.
