**Repository:** cdxgen/cdxgen

**Title:** Libraries shaded into an uber-JAR are not reported (only the JAR's own `pom.properties` is used)

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

`maven-shade-plugin` keeps the `META-INF/maven/<group>/<artifact>/pom.properties` of every library it bundles. For a
standalone uber-JAR, cdxgen reports only the JAR itself and none of the bundled libraries. In 13.2.0 the cause was
visible in `getPomPropertiesFromMavenDir`, which read only `pomPropertiesFiles[0]`; that code was rewritten by
13.9.0, but the result is unchanged. Syft 1.57.2 and Trivy 0.76.2 report every embedded `pom.properties`.

**Expected**

One component per embedded `pom.properties` (here `gson` 2.8.9 and `commons-lang3` 3.12.0), possibly marked as
bundled or shaded.

**Reproduce**

`pom.xml` with `gson:2.8.9` and `commons-lang3:3.12.0` as dependencies and `maven-shade-plugin` 3.6.0 (commons-lang3
relocated to `org.example.shaded.lang3`, gson not relocated); `mvn package`, then:

```sh
mkdir scan && cp target/shaded-demo-1.0.0.jar scan/
unzip -l scan/shaded-demo-1.0.0.jar | grep pom.properties      # three pom.properties
cdxgen scan -o bom.json && jq -r '.components[].purl' bom.json  # only the uber-JAR
```

The same happens inside a container image (`cdxgen -t docker`) with the JAR copied to `/opt/lib/`.

**Context**

Found while comparing SBOM generators against a verified ground truth of container images. Related: #2311 (shaded
namespace detection).
