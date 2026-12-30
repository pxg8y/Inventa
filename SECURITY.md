# Security Policy

## Security Architecture

Because Inventa fetches remote datasheet URLs, parses untrusted PDF documents, and serves both REST and MCP Streamable HTTP endpoints, the following defenses are built in by default:

- **SSRF Guard (`inventa.fetcher`)**: Blocks non-HTTP(S) schemes, loopback, link-local (including cloud metadata IPs such as `169.254.169.254`), RFC1918 private networks, and private IPv6 ranges unless `INVENTA_ALLOW_PRIVATE_URLS=true` is explicitly enabled.
- **Content Verification**: Verifies `%PDF-` magic headers to reject HTML login/error/CAPTCHA pages disguised as PDFs and enforces `INVENTA_MAX_PDF_MB` size limits.
- **Storage Safety (`inventa.storage`)**: Stores blobs by SHA-256 hash inside a dedicated CAS root, prevents path traversal, and validates bundle archive members against ZIP-slip on import.
- **Optional Endpoint Authentication**: Setting `INVENTA_API_TOKEN` enforces constant-time Bearer / `X-Inventa-Token` authentication across `/api/v1/*` and `/mcp` (leaving only `/` UI shell and `/api/v1/health` public).
- **Hardened Container**: The provided `Dockerfile` and `docker-compose.yml` run as a non-root user (`uid=1000`) with `read_only: true`, `cap_drop: [ALL]`, and `no-new-privileges:true`.

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report vulnerabilities privately via GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) on the repository, including:

- Affected version / commit hash
- Steps to reproduce or a minimal proof of concept
- Impact assessment (e.g., SSRF bypass, path traversal, XSS, auth bypass)

We aim to acknowledge reports promptly and coordinate a fix before public disclosure.
