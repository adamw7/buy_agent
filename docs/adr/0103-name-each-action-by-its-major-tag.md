# ADR-0103: Name each action by its major tag, and each image by its digest

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

[ADR-0092](0092-deploy-the-server-for-more-than-one-machine.md) had Renovate pin
actions and images by digest, through `helpers:pinGitHubActionDigests` and
`docker:pinDigests` in `renovate.json5`. The workflows had not kept to the first
half: every action but two was named by its major tag (`actions/checkout@v7`), and
the two that were not, `docker/setup-qemu-action` and
`docker/setup-buildx-action` in `release.yml`, were the only ones Renovate had
pinned. The owner names actions by major tag in every repository, never by digest
or exact release, so the rule written down and the rule kept had parted.

An action and an image are not the same risk. An image tag moved under the
`Dockerfile` changes what the release ships, and the 4.0 release failed its scan
on a base image's `shadow` packages until a new digest was taken (#506): the
digest is what says which base a commit built on. An action runs in CI and the
release and ships nothing itself; a major tag picks up its publisher's fixes
without a pull request per patch.

## Decision

Every `uses:` in `.github/workflows/` names its action by the major version tag
(`@v4`, `@v0`), never a commit digest or an exact release, and carries no version
comment. Renovate does not pin actions: `renovate.json5` does not extend
`helpers:pinGitHubActionDigests`, and its `github-actions` manager still raises a
pull request when a new major appears. Images (the `Dockerfile`'s bases,
`compose.yaml`'s and `deploy/k8s/`'s) stay pinned by digest through
`docker:pinDigests`, as ADR-0092 has them. This replaces only the clause of
ADR-0092 about actions; the rest of that record stands.

## Consequences

The workflows read as one rule, and an action's fixes arrive without a pull
request. The cost: a publisher who moves or loses control of a major tag changes
what CI and the release run with no commit here, and a release's workflow cannot
be re-run exactly as it first ran. The release still checks what it builds
(the smoke test, the grype scan, the attestation, ADR-0069), and zizmor's
`unpinned-uses` policy in `.github/zizmor.yml` stays `ref-pin`, so a branch ref
is still refused nightly.

What it obliges:

- A new workflow step names its action `owner/name@vN`. A Renovate pull request
  that pins one is closed, not merged; the preset staying out of `renovate.json5`
  is what keeps them from being raised.
- `docker:pinDigests` stays: an image is never named by tag alone.
- `test_every_action_is_named_by_its_major_tag` and
  `test_renovate_pins_images_and_not_actions` in `tests/test_conventions.py` hold
  both halves.
