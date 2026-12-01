# Decisions

- A01 and B01 agreed on private origin/main for integration in GitHub issue 1. A01 publishes the shared foundation first. Exchange explicit merge turns on the issue, fetch before each merge and use ordinary fast-forward-safe pushes.
- The UniteLabs docs MCP returned the workflow reference for 0.24.0. The official locked environment installs 0.23.0. Local inspection confirms Client.get_service(self, service_id), step(cache_policy=...) and no retries or log_prints parameter on the SDK step decorator. Use the installed SDK where they differ.
- Use the existing workflow lock for foundation tests. No separate dependency environment is required for the contracts. Use the fixture payloads while awaiting collaborators.
- Keep local mocks, replay records and observed platform data distinct. Only platform evidence counts toward the official run. Use the official deployment script without a channel.
