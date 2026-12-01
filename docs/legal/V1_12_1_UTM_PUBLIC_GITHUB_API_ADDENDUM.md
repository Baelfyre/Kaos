# v1.12.1 UTM public GitHub API: data-handling addendum

**Scope:** Optional, locally invoked Unified Testing Mechanism (UTM) public-CI verification. This source-backed addendum supplements the existing v1.12.0 plugin privacy disclosure and does not describe independent AI-host practices.

- **Default:** No automatic GitHub verification. The user must explicitly run `scripts/utm_enhancement.py` with `--verify-ci`.
- **Recipient:** Public GitHub REST API at `api.github.com` for the `Baelfyre/Kaos` repository.
- **Data requested:** Public workflow-run and job statuses for the candidate commit SHA and branch. Requests contain the public repository URL, `head_sha` query parameter, and selected run IDs. GitHub ordinarily also receives technical request metadata such as source IP address and user-agent.
- **Credentials:** This code uses unauthenticated GET requests. It does not retrieve, require, or transmit a GitHub personal access token or plugin-stored account credentials. Independently configured network proxies and hosts are outside this code's verified scope.
- **Local records:** Optional UTM reports include repository, branch, commit SHA, base SHA, modified-file names, local Python and platform versions, selected test stages, check names, statuses, timestamps, elapsed time, exit codes, and hashed evidence markers. The recorded command argument arrays can include the local Python executable's absolute path, which may reveal a local username or directory name. Optional CI verification adds public GitHub run/job identities and statuses. Imported observation records may retain bounded non-sensitive platform labels and hashed command identifiers. Reports use a user-selected local output path; this option has no implemented report upload to a Kaos-operated service. Subprocess stdout and stderr are discarded before capture. Review and minimize local reports before sharing them.
- **Retention:** Kaos does not control GitHub network-log retention and makes no guarantee to delete GitHub logs. Local reports are managed by the user and their host filesystem.
- **Security boundary:** Public CI evidence remains advisory and cannot grant merge, publication, credentials, model, or Scribe-execution authority. Imported observations are provisional, bounded, and free-text metadata is withheld.

This addendum records observed optional source behavior, not a claim that all external host installations process data identically.
