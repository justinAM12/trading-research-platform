# Privacy and security

This repository is a read-only synthetic demonstration. Do not add real broker exports, journal spreadsheets, account numbers, API keys, financial records, screenshots of open positions or order identifiers.

- Raw account files and private journal exports belong in the separate private working project, not here.
- `.gitignore` is a secondary safeguard and **does not prevent committing files if force-added**. Inspect the final Git staging area before any public push.
- To verify the packaged demonstration, inspect `demo_data/data/processed/synthetic_manifest.json` and rerun the deterministic generator.
- Do not deploy the private application's update/upload UI to a shared public instance without authentication, per-user isolation, access controls, audit trails and retention policy.
- No API keys or brokerage credentials are required for this demo.
