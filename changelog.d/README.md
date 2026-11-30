# Changelog fragments

Each unit writes one file `changelog.d/<UNIT>.md` (for example `U07.md`) in Keep-a-Changelog style
(AS-27). Never edit `CHANGELOG.md` directly: the release unit compiles it from these fragments.

```markdown
## U07 Requisitions
### Added
- Raise, approve and reject requisitions with a self-approval guard.
### Changed
- ...
### Fixed
- ...
```

Use plain English, one line per user-visible change; omit empty sections.
