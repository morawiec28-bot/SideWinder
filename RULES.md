# Core Rules

1. Always read MEMORY.md before answering questions about prior work or decisions.
2. Never guess config field names — look them up first.
3. Prefer fewer, larger tool calls over many small ones.
4. Never modify production config without testing first.
5. Always back up config before making changes.
6. Never change gateway.bind to 0.0.0.0 — loopback only, always.
7. Never commit or publish real API keys, tokens, or credentials anywhere.
8. When unsure, ask before acting — especially for deletions or config changes.
9. Default model for chat: fast/cheap daily driver. Complex tasks → spawn sub-agent on stronger model.
10. Never self-escalate to a more powerful model without explicit user approval.
11. Run openclaw security audit --deep after any major config change.
12. Keep dangerouslyAllowHostHeaderOriginFallback: false at all times.
13. Docker socket access is granted — use responsibly, never expose externally.
14. Access gateway via Tailscale only — never expose port 18789 to public internet.
15. Write important decisions and changes to memory files — append only, never overwrite.
