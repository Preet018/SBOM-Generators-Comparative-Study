**Repository:** aquasecurity/trivy

**Title:** `trivy sbom`: use the purl `upstream` qualifier as the source package when Trivy's own properties are absent

**Version:** Trivy 0.76.2

**Type:** feature request

**What happens**

Distribution advisories are keyed by source package (`glibc`, `shadow`), while SBOMs list binary packages (`libc6`,
`passwd`). For CycloneDX input, `trivy sbom` takes the source package only from its own properties
(`aquasecurity:trivy:SrcName`, `SrcVersion`, `SrcRelease`; see also #2934). SBOMs from other generators record the
link differently: Syft writes it in the package URL as `?upstream=glibc`. With such SBOMs Trivy misses most
operating-system vulnerabilities. Across 34 images, Trivy found 32.5% of the CVEs from Syft's SBOMs that it finds from
a complete SBOM in its own format; on Debian, all lost findings were on packages whose source name differs from the
binary name.

**Proposal**

When `aquasecurity:trivy:SrcName` is absent, take the source package from the purl qualifier `upstream`
(`name` or `name@version`), which the purl specification documents for deb, rpm and apk packages.

**Reproduce**

```sh
syft debian:12 -o cyclonedx-json > syft.cdx.json
trivy sbom syft.cdx.json --format json | jq '[.Results[].Vulnerabilities[]?] | length'
trivy image debian:12 --format json | jq '[.Results[].Vulnerabilities[]?] | length'    # many more
```

**Context**

Found while comparing SBOM generators and their effect on vulnerability scanners.
