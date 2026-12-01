# B05 dependency approval

B05 owns the web runtime and lockfile. Use Next App Router, React, TypeScript, local font assets, Motion, Three/R3F/Drei, React Flow, one chart library, and Playwright with compatible versions in a single npm lockfile. The B01 browser wire decoder also needs ajv v8 and ajv-formats. Bind dev and start to loopback. Keep the existing web/next.config.mjs same-origin API rewrite. Set TypeScript to allow TS extension imports in noEmit tests, ES2022 or newer and DOM libs.

Provide scripts for lint, typecheck, production build, and the Node client tests. Preinstall once in the B05 worktree. Record the install, Node requirement and build command. Other workers can use npm ci from this lock when needed. The starter home/plate diagram and CSS are yours to refine; preserve the working studio link. The B01 fixture inspector is /demo, served through the local API at 127.0.0.1:8100. B15 owns browser E2E cases.
