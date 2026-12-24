# Changelog

All notable changes to this repository are documented here. The format follows Keep a Changelog, and versions follow Semantic Versioning.

## [Unreleased]

## [0.3.1] - 2026-12-25

### Fixed

- One thread that cannot be read no longer drops the new-comment events of all those after it. The service opens the page again and repeats the read; if it fails again, only the newest comment of that thread is reported.
- When a reply left and the journal could not be written after that (a full disk), the command ends with exit code 4 (`SUBMISSION_UNCERTAIN`). Before, it was 3, which means that nothing was sent.

### Changed

- The shared core is inbox-automation 0.3.4.

## [0.3.0] - 2026-12-24

### Added

- `youtube-automation`: read the comments under your own videos and reply to them,
  from the command line or through a local HTTP service with new-comment events.
  A comment with its replies is one conversation. Every reply is public.
- Document the successful saved-session refresh and public Key West Short,
  including an independent cookie-free playback check.

### Changed

- The submodules are fetched over HTTPS, so the package installs without a GitHub key.

## [0.2.1] - 2026-10-08

### Fixed

- Pin publisher 0.2.1: expired Google sessions are detected from authenticated
  Studio UI, and Firefox session refresh preserves the channel binding and
  publication journal with cookie rollback on failed verification.

## [0.2.0] - 2026-10-07

### Changed

- Pin `youtube-automation-prepare` 0.2.0 with scoped Firefox login transfer into Camoufox, exact channel and Public preflight, saved-video verification, and a durable request journal preventing repeat uploads after uncertain results.

### Added

- Record the verified Caribbean Awesome channel ID and the no-upload preflight for its first public Short.

## [0.1.0] - 2026-10-06

### Added

- Group YouTube metadata preparation and publishing as pinned Git submodules.
