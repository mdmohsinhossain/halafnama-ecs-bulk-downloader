# Changelog

## 0.2.0 (2026-12-02)

- Use the current public ECS API for downloads and index generation.
- Use the same destination paths in previews and downloads. Previews leave the
  output directory untouched.
- Preserve complete files during retries and serialize writes to the manifest.
- Check the PDF signature before saving. Record the destination before starting
  a transfer so an interrupted run can resume at the same path.
- Include district-only documents alongside constituency results.
- Add offline regression tests and document setup and usage.
- Run those tests on Ubuntu and Windows with GitHub Actions.

## 0.1.0 (2026-01-28)

- Add the downloader, the election ID index, and a checksum manifest for resuming
  downloads.
