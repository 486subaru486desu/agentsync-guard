# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.2.x` | Yes |
| `0.1.x` | Security fixes only (upgrade recommended) |

## Reporting a Vulnerability

If you discover a security vulnerability in `agentsync-guard` — for example, a secret-redaction leak, path traversal bypass, or unsafe hook behavior — please **do not** open a public issue with sensitive details.

Instead, report it privately via GitHub Security Advisories:
https://github.com/486subaru486desu/agentsync-guard/security/advisories/new

Please include:
- A minimal reproduction (using synthetic/placeholder values only — never real secrets).
- Your OS, Python version, and `agentsync-guard --version`.
- The expected vs. actual behavior.
