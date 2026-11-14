# Security audit disposition

[Setup](setup.md) · [Usage](usage.md)

Recorded on 2026-11-14 against **1.124.3**; archive follow-up completed at **1.124.6**. This closes documentation batch 6 of
the six-finding report against 1.121.4. It records the scoped follow-up, not a new
whole-project audit or a claim that the application has no vulnerabilities.

| Finding | Disposition |
| --- | --- |
| SEC-01 — paired-device administration | Retained by the user's choice. Pair only trusted users/devices: they can change settings, credentials and API connections, manage workspaces, and export/restore full backups. Network setup, pairing management, certificate controls and the native folder dialog remain local-only. |
| SEC-02 — ZIP expansion beyond declared sizes | Fixed in **1.123.2**. Actual plain/ZipCrypto/AES decompression is bounded and checked for size/completion; repeated names count towards the aggregate budget. Only STORED/DEFLATED entries are accepted. Archive uploads and member payloads were moved to disk staging in **1.124.4**; the completed **1.124.6** implementation is recorded below. |
| SEC-03 — host folder enumeration | Retained by the user's choice. Paired devices browse readable, non-hidden host directories, including external disks and other Windows drives; there is no home/download/workspace root restriction. |
| SEC-04 — plaintext LAN connection | Fixed in **1.124.1** with separate direct HTTPS, verified CA setup, secure pairing cookies and loopback-only local HTTP. See the [implementation and verification record](setup.md#other-devices-on-your-network). Target-device checks remain below. |
| SEC-05 — Windows secret-file permissions | Fixed for new writes/restores in **1.123.4** and existing installations at explicit web/MCP startup in **1.123.5**. Protected DACLs allow the running user, SYSTEM and built-in Administrators. See [exact coverage and limits](setup.md#local-files-and-encryption). |
| SEC-06 — custom API destinations | Save-time guard in **1.123.3**, runtime enforcement in **1.124.3**. All DNS answers are checked and connections use the checked addresses without resolving again; redirects are checked, cross-origin credential/header/body redirects and HTTPS downgrades are refused, and system/environment proxies are bypassed. Restored, manually edited and environment-selected provider destinations receive the same runtime checks. See [the exact blocked-address classes and rules](setup.md#advanced-options). |

## Archive resource bounds

The SEC-02 archive-memory follow-up is complete in **1.124.6**. The earlier
1.124.4 size restrictions were removed in 1.124.5; the final implementation does not
replace memory handling with archive, catalog, directory or entry-count cutoffs.
The old runtime 4 GiB unpacked-data cutoff is removed too, resolving the workspace
export/import size mismatch. Generated outputs are copied and compared unchanged.

Both HTTP routes acquire the same nonblocking operation gate before reading an
upload. The gate covers direct restore/import calls, extraction, validation,
application, activation and temporary-file cleanup. Concurrent HTTP requests receive
409 before their bodies are read. Cleanup finishes before the response is sent, so
a following request can start immediately. Reload-triggered remix warm-ups coalesce
into one worker and one latest-state rerun rather than overlapping catalog/corpus work.

Uploads and plain/ZipCrypto/AES members stream through private files. ZIP directory
entries are parsed individually into an indexed temporary SQLite database, retaining
standard-library local-header, overlap, decryption and CRC checks; ZIP64 offsets and
prepended data remain supported. AES authentication, completion and actual member-size
checks finish before destination writes. Duplicate names are still fully validated.
Each member's actual output is checked against its declared length without limiting
the aggregate size of legitimate archives. Bad CRCs, authentication or incomplete
streams abort extraction. Temporary disk exhaustion follows the same failure path.

Workspace catalog/history validation and all three import modes process records
incrementally. Equality/ID/history/output-path indexes, merge records, destination
plans and rollback journals use disk storage with a fixed SQLite page cache.
Rejection merge semantics, IDs, unknown prompt metadata, history relinking and
workspace settings are preserved. Encrypted catalogs stream in the existing Fernet
format; authentication is verified before decryption exposes plaintext. Full restore
retains private secret staging and transactional activation/rollback, including TLS.

Archive working memory is I/O buffers plus the current JSON/history record and
ordinary active-workspace state, not the aggregate archive or catalog payload.
The existing application's active history indexes and remix corpus still consume
memory; this is not a claim of a fixed host-wide memory budget. Temporary disk space
holds the upload, extracted files, indexes, merge stages and rollback copies. Export
creation itself keeps its existing implementation and is outside this import/restore
memory change. No billable calls or real prompt text are used for verification.

Regression checks cover chunk boundaries, malformed JSON, plain/ZipCrypto/AES data,
existing-format Fernet interoperability and authentication failures, bounded directory
and catalog allocations, encrypted new/replace/update imports, ZIP64 offsets beyond
4 GiB using a virtual-offset fixture, concurrency admission, cleanup, history and rollback.
The large encrypted-catalog import check uses a generated catalog above 16 MiB and
asserts under 12 MiB of traced Python allocations for each mode. The ZIP directory
check uses over 8 MiB of metadata and asserts under 3 MiB of traced Python allocations.
SQLite's bounded native page cache is separate from those Python measurements.
The 172 focused Python regression cases pass across the relevant runs, including
live TLS activation/rollback and encrypted updates; the Chromium workspace-import
check passes. Checks used an isolated source copy and the neutral Test catalog.
Verification used isolated copies and neutral catalogs.

## Chosen trust boundaries

Full administrative access and host-folder browsing for paired devices are intentional.
They do not isolate the host from a deliberately malicious paired administrator.
Custom endpoints receive their supplied credentials and request data; ordinary
loopback/private services remain allowed. An allowed intermediary can deliberately
forward traffic elsewhere. The outbound checks do not provide complete SSRF isolation.

Windows secret ACLs restrict other ordinary users, not administrators or processes
running as the same user. They cover the secret directory and its immediate regular
files, including staging/rollback leftovers; startup does not recurse into subdirectories
or migrate POSIX permissions. Links/reparse points and inaccessible objects stop
startup. Portable encryption retains local key files rather than binding them to a
Windows account or machine. Full backups include credentials, decryption keys and
the TLS signing identity; the existing optional password protects the backup with
WinZip AES-256. Workspace exports omit these secrets. See [backup handling](usage.md#backup-and-restore).

## Outstanding target-device verification

- Import the fingerprint-verified CA on actual Windows, macOS, Linux, iOS and Android
  clients; verify Firefox manually. Synthetic TLS and Chromium checks do not establish
  real client trust-store behavior.
- Verify native Windows and WSL NAT/mirrored elevation, HTTPS reachability, changed
  addresses/ports and ownership-preserving cleanup. Review unowned legacy portproxy
  entries manually; automated tests used mocks and did not change the host firewall.
- Verify Windows 8.1 secret-file ACL behavior on the target PC. Native Windows Python
  3.10 checks passed; foreign-owner/inaccessible and reparse startup cases used
  synthetic fixtures/mocks.

These are verification gaps, not observed failures. The [HTTPS completion record](setup.md#other-devices-on-your-network)
gives the transport checks and their limits. Batch 6 changed documentation only;
its review checked the named implementation flows and relative Markdown links,
without rerunning Python/browser suites or initiating paid generations.
