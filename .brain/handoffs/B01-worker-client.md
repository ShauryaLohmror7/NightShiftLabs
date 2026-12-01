# B-side dispatch

Use web/src/client/api.ts and its exported api object for all browser calls. Import WireModels or individual document types from contracts.generated.ts. Use api.fixture("WorkflowPlan") for an explicitly labelled fixture view. Preserve errors and provenance. The v1 paths and envelopes are frozen in .brain/CONTRACTS.md. A01 confirmed .brain/TASKS.md paths. B02 should include foundation.fixture_router() in the main FastAPI application.

Use /studio?experiment=<id>, /plan?experiment=<id>, /chaos?experiment=<id>, /schedule?experiment=<id>, /operator?run=<id>, /reports?run=<id>, /lab?run=<id>. Carry plan version in the version query parameter where needed. Keep static pages buildable (wrap useSearchParams in Suspense or accept route searchParams on the server). Report backend-only dependencies as unavailable; keep fixtures explicitly identified. B03 sends standard SSE data frames and accepts Last-Event-ID. B05 also owns TypeScript, lint and style tool configuration and landing components adjacent to page.tsx. B15 may provide web/playwright.config.ts and the delivery script.

B02/B03/B04 agree synchronous local persistence and event access through documented public facades. Add a worker-specific handoff with callable names when ready. Each worker reviews the relevant canonical fixtures and writes tests within its own paths. No device calls from B worktrees.
