**Repository:** anchore/grype

**Title:** Use Trivy's `aquasecurity:trivy:SrcName` properties as the source package when scanning Trivy SBOMs

**Version:** Grype 0.122.1

**Type:** feature request

**What happens**

Distribution advisories are keyed by source package (`glibc`, `shadow`), while SBOMs list binary packages (`libc6`,
`passwd`). Grype takes the source package from the purl qualifier `upstream`, which Syft writes. Trivy records the
same link in CycloneDX properties instead (`aquasecurity:trivy:SrcName`, `SrcVersion`, `SrcRelease`), and its purls
have no `upstream` qualifier. Grype ignores these properties, so it misses most operating-system vulnerabilities in
SBOMs produced by Trivy. Across 34 images, Grype found 43.1% of the CVEs from Trivy's SBOMs that it finds from a
complete SBOM in Syft's format; on Debian, all lost findings were on packages whose source name differs from the
binary name.

**Proposal**

When a deb/rpm/apk component has no `upstream` qualifier, read the source package from
`aquasecurity:trivy:SrcName` (and `SrcVersion`/`SrcRelease`) if present.

**Reproduce**

```sh
trivy image debian:12 --format cyclonedx --output trivy.cdx.json
grype sbom:trivy.cdx.json -o json | jq '.matches | length'
grype debian:12 -o json | jq '.matches | length'      # many more
```

**Context**

Found while comparing SBOM generators and their effect on vulnerability scanners.
