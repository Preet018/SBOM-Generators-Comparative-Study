**Repository:** cdxgen/cdxgen

**Title:** RPM entries from SBOMs embedded in wheels become OS packages of a Debian image

**Version:** cdxgen 13.9.0 (`ghcr.io/cdxgen/cdxgen:13.9.0`); also 13.2.0

**What happens**

manylinux wheels repaired with auditwheel embed an SBOM (`*.dist-info/sboms/auditwheel.cdx.json`) that lists the
system libraries grafted into the wheel, with purls of the build platform, for example
`pkg:rpm/almalinux/libgomp@8.5.0-28.el8_1`. When cdxgen reads these embedded SBOMs in a container image, the RPM
entries are added to the image SBOM next to its Debian packages, so one `python:3.11-slim` image appears to contain
both deb and rpm OS packages. Consumers that check OS consistency fail on this: `trivy sbom` aborts with
"multiple types of OS packages in SBOM are not supported" (see aquasecurity/trivy#11572) and reports no
vulnerabilities at all.

**Expected**

Components from an embedded auditwheel SBOM are attached to the wheel that vendors them (for example as nested
components or with a property naming the wheel), not added as OS packages of the image.

**Reproduce**

```dockerfile
FROM python:3.11-slim
RUN pip install --no-cache-dir scikit-learn==1.9.1    # its wheel carries an auditwheel SBOM
```

```sh
docker build -t wheel-probe . && docker save -o probe.tar wheel-probe
cdxgen -t docker probe.tar -o bom.json
jq -r '.components[].purl' bom.json | grep -E '^pkg:(rpm|deb)/' | cut -d/ -f1-2 | sort | uniq -c
```

**Context**

Found while comparing SBOM generators against a verified ground truth of container images.
