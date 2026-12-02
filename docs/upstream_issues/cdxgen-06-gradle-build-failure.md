**Repository:** cdxgen/cdxgen

**Title:** Failed Gradle build still produces an SBOM without dependencies and exit code 0

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

When the Gradle build that cdxgen starts fails, cdxgen prints a hint but still writes an SBOM with no dependencies
and exits with code 0. In our case the project declares `java { toolchain { languageVersion = JavaLanguageVersion.of(17) } }`
and the image has no Java 17 toolchain, so Gradle stops with "Cannot find a Java installation ... languageVersion=17".
The SBOM looks valid; nothing in the exit status tells a CI pipeline that it is empty.

This was reported before as #123 (2022, closed); the behaviour is still present.

**Expected**

A non-zero exit code (or at least a flag such as `--fail-on-error` that is honoured for build failures) and an SBOM
annotation that dependency resolution failed.

**Reproduce**

```sh
git clone https://github.com/spring-projects/spring-petclinic && cd spring-petclinic
rm -f pom.xml mvnw* && rm -rf .mvn          # keep the Gradle build only
docker run --rm -v "$PWD:/app" ghcr.io/cdxgen/cdxgen:13.9.0 -o /app/bom.json /app; echo "exit=$?"
jq '[.components[]?] | length' bom.json     # 0, exit=0, log contains "FAILURE: Build failed"
```

**Context**

Found while comparing SBOM generators against a verified ground truth.
