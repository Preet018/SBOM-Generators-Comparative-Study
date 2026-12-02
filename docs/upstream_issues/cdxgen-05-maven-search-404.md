**Repository:** cdxgen/cdxgen

**Title:** Throttled Maven Central search (HTTP 404 with `Retry-After`) silently degrades JAR identification

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`, `lib/ecosystems/ecosystems.js` line 3959); observed with 13.2.0

**What happens**

For JARs without Maven metadata, cdxgen looks up the SHA-1 on `central.sonatype.com/solrsearch`. When Central
throttles a client on this endpoint, it answered with **HTTP 404 and a `Retry-After` header** (for example
`Retry-After: 2684`), not with 429. cdxgen treats every error whose message contains "404" as "not found"
(`if (err?.message && !err.message.includes("404"))`), so it neither warns nor opens the host circuit. It falls back
to manifest heuristics for the rest of the run and exits 0.

Effect on 9 paired runs of the same Java targets (online vs. throttled): recall of the Java components fell from
0.976 to 0.918 and precision from 0.990 to 0.932, with identical exit codes and no warning in any of the logs.

**Expected**

A 404 that carries `Retry-After` is handled like a 429: warn, open the circuit, and ideally record in the SBOM that
hash lookups were skipped, so users can tell a degraded SBOM from a complete one.

**Reproduce**

Hard to reproduce on demand, since it depends on Central's throttling state. While a client was throttled:

```sh
curl -sI "https://central.sonatype.com/solrsearch/select?q=1:%22<sha1>%22&rows=20&wt=json"
# HTTP/2 404 ... retry-after: 2684
```

Then `cdxgen -t docker <java-image>.tar` reports the affected JARs with manifest-derived (often wrong) groups, and
none with `"technique": "hash-comparison"`.

**Context**

Found while comparing SBOM generators against a verified ground truth of container images. Related: #4460 (429 rate
limiting on repo1/repo.maven.apache.org).
