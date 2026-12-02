# Upstream reports

Reports of the tool behaviours found in this study, drafted for the maintainers of each tool, reviewed by the
authors and filed on 2 Dec 2026 from the account Preet018. Trivy accepts reports from non-maintainers only as
GitHub Discussions (bugs and ideas categories), so reports 10 and 11 are discussions; the hard-link behaviour (10)
and the missing `upstream` support (11) were re-checked on Trivy 0.77.0 before filing. Behaviours were confirmed on the
versions used in the study and, for cdxgen, re-checked on 13.9.0 (`results/tables/rootcause_recheck.csv`).

| # | Tool | Report | Type | Status |
|---|---|---|---|---|
| 1 | cdxgen | [Hard-linked `package.json` in image layers is not read](cdxgen-01-hardlinked-package-json.md) | bug | filed 2 Dec 2026: [cdxgen#4934](https://github.com/cdxgen/cdxgen/issues/4934) |
| 2 | cdxgen | [Packages in pnpm's `node_modules/.pnpm` are not found in container images](cdxgen-02-pnpm-virtual-store.md) | bug | filed 2 Dec 2026: [cdxgen#4935](https://github.com/cdxgen/cdxgen/issues/4935) |
| 3 | cdxgen | [Libraries shaded into an uber-JAR are not reported](cdxgen-03-shaded-jar.md) | bug | filed 2 Dec 2026: [cdxgen#4936](https://github.com/cdxgen/cdxgen/issues/4936) |
| 4 | cdxgen | [Python packages outside `site-packages` are not found in images](cdxgen-04-python-outside-site-packages.md) | bug | filed 2 Dec 2026: [cdxgen#4937](https://github.com/cdxgen/cdxgen/issues/4937) |
| 5 | cdxgen | [Maven Central search throttling answered with HTTP 404 is silent](cdxgen-05-maven-search-404.md) | bug | filed 2 Dec 2026: [cdxgen#4938](https://github.com/cdxgen/cdxgen/issues/4938) |
| 6 | cdxgen | [Failed Gradle build gives an empty SBOM and exit code 0](cdxgen-06-gradle-build-failure.md) | bug | filed 2 Dec 2026: [cdxgen#4939](https://github.com/cdxgen/cdxgen/issues/4939) |
| 7 | cdxgen | [`--format cyclonedx,spdx` on a project without components writes nothing and exits 1](cdxgen-07-spdx-empty-project.md) | bug | filed 2 Dec 2026: [cdxgen#4940](https://github.com/cdxgen/cdxgen/issues/4940) |
| 8 | cdxgen | [SPDX 3 output never sets `software_primaryPurpose`](cdxgen-08-spdx3-primary-purpose.md) | bug | filed 2 Dec 2026: [cdxgen#4941](https://github.com/cdxgen/cdxgen/issues/4941) |
| 9 | cdxgen | [RPM entries from wheel-embedded SBOMs appear as OS packages of a Debian image](cdxgen-09-wheel-rpm-entries.md) | bug | filed 2 Dec 2026: [cdxgen#4942](https://github.com/cdxgen/cdxgen/issues/4942) |
| 10 | Trivy | [npm packages whose `package.json` is a hard link in an image layer are not detected](trivy-01-hardlinked-package-json.md) | bug | filed 2 Dec 2026: [trivy discussion #11827](https://github.com/aquasecurity/trivy/discussions/11827) |
| 11 | Trivy | [`trivy sbom` does not use the purl `upstream` qualifier for the source package](trivy-02-upstream-qualifier.md) | feature request | filed 2 Dec 2026: [trivy discussion #11828](https://github.com/aquasecurity/trivy/discussions/11828) |
| 12 | Grype | [Source package not taken from Trivy's `aquasecurity:trivy:SrcName` properties](grype-01-trivy-srcname.md) | feature request | filed 2 Dec 2026: [grype#3978](https://github.com/anchore/grype/issues/3978) |

Already reported by others (cited, not filed again):

| Tool | Issue | Relation to our finding |
|---|---|---|
| Syft | anchore/syft#5593 (open) | Maven coordinates guessed for JARs without `pom.properties` |
| Trivy | aquasecurity/trivy#11572 (open), fix in #11576 | `trivy sbom` aborts when an SBOM holds more than one OS package type (deb and rpm) |
| Trivy | aquasecurity/trivy#2634 (merged 2022) | the change that skips hard links when reading image layers (cause of report 10) |
| Trivy | aquasecurity/trivy#2934 (closed) | `trivy sbom` depends on its own source-package fields |
| cdxgen | cdxgen/cdxgen#4460 (closed) | Maven Central rate limiting with HTTP 429 (report 5 concerns the 404 answer) |
| cdxgen | cdxgen/cdxgen#123 (closed 2022) | no error when the Gradle build fails (report 6 shows it still happens) |
