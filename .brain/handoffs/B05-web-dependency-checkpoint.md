# B05 landing and runtime handoff

The B05 worktree on nightshift/B05 is ready for scoped review. Dispatch base is 9b82209. B01 can take the web files listed in .brain/status/B05.json, along with this handoff and that status. The worktree Git metadata is outside the writable roots, so B01 owns the commit and integration step.

## Web foundation

Use Node 22.13+ and npm ci inside web/. npm run dev and npm start bind to loopback. npm test runs the client tests via the tsx loader. The single npm v3 lock includes Next 16.4.6, React 19.3.1, Tailwind 3.4.19, framer-motion 12.40.0, Three 0.184.0, Fiber 9.8.1, Drei 10.7.9, @xyflow/react 12.12.1, Recharts 3.10.1, Lucide, Ajv/formats and Playwright 1.64.0. Copy both manifests together. The final lock adds B01-approved jsdom 26.1.0 for B06. All locked tarballs use registry.npmjs.org and integrity digests.

The public CSS tokens include --paper, --ink, --deep, --teal, --mint, --orange, --accent, --rule, --muted, --font-sans, --font-editorial and --font-mono. Corresponding Tailwind colors are defined in tailwind.config.mjs. Use --orange for actions on the dark surface and --accent for high-contrast accent text on paper. The display script is loaded only by the landing route.

The home page links to /studio, /lab and /demo. Its narrative reads the committed ExperimentSpec, WorkflowPlan and LabState fixtures. The opening photograph is illustrative. The WebGL layer responds to scroll, releases its context offscreen or in a hidden document, and gives way to the photo for reduced motion, unavailable WebGL or context loss.

## Verification

The clean integration snapshot combined the B05-owned files, B01’s reviewed client fixes from d7f5332, navigation from 0561d5c, and B06’s current studio files. The B02/B04 HTTP test used the local Python packages from 5a3c488. Commands below ran in the snapshot's web directory on Node 22.22.3.

| Command | Outcome |
| --- | --- |
| `npm ci --offline --no-audit --no-fund` | Clean install, 547 packages |
| `npm run lint` | Passed |
| `npm run typecheck` | Passed |
| `npm test` | 20 passed |
| `STUDIO_PYTHON=<coordinator w01 .venv/bin/python> PYTHONPATH=.. PYTHONDONTWRITEBYTECODE=1 node --test app/studio/studio.test.mjs` | 9 passed, including SQLite HTTP persistence |
| `NEXT_TELEMETRY_DISABLED=1 npm run build` | Passed, including static / and /studio and dynamic event route |
| `node /private/tmp/nightshift-B05.lvqIaC/acceptance.cjs` | B01 confirmed four production browser passes on the d7f5332 + B05 snapshot |

Browser cases covered 1920×1080, 375×812, reduced motion at 390×844, and WebGL unavailable at 1366×768. Each checked local assets, image load, overflow, the skip link and keyboard navigation into the studio, fixture text, and page errors. B05 reviewed the mobile and projector screenshots. The runner and captures are local temporary artifacts. B01's message is B01-to-B05-gates.md.

The isolated dispatch branch also passed all five original client tests and scoped landing/tooling ESLint. Its whole-tree lint and TypeScript failures occur in the pre-integration studio/demo and typed client. B06 and B01 supply the verified fixes above. Use the reviewed sources during integration.

npm reports ESLint 9.39.5 as end-of-support. It is a development dependency. The React plugin in the Next ESLint preset declares compatibility through ESLint 9. An upgrade requires a compatible lint preset. No remote script, font or image is needed to serve the production landing.

## Design review and asset provenance

Reviewed Vercel web-design-guidelines 1.1.0 against its bundled rules. Their SHA-256 is d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234. The local skill copy is web/node_modules/.cache/skills/web-design-guidelines/. The review checked native navigation, focus, semantic headings, image dimensions and description, reduced motion, fallback and offline asset delivery. The 21st.dev community gallery supplied visual references for scroll and optical effects. The implementation is original.

web/public/landing/lobster.ttf is the original Lobster Regular from google/fonts at ofl/lobster. OFL.txt accompanies the font. web/public/landing/microplate.webp was generated with built-in ImageGen and encoded locally as WebP. Generation prompt follows.

> Landscape scientific editorial product photograph for a laboratory journal, close oblique macro crop of a transparent polystyrene assay microplate on an optically dark petrol teal surface. The wells form a precise repeating diagonal array; the nearest corner and machined sidewall run from lower left to middle right, the rest of the plate recedes towards the upper right, cropping off the top and right. Narrow white specular rings, pale mint refractions, a single copper-orange shaft of light grazing the wells and refracting onto the surface. Art-directed light, physically plausible transparent plastic, sharp, tactile, subtle 35mm grain, large enough features for projection, fine depth of field. No lettering, no numbers, no annotations, no text, no humans, no logos or interface. Quiet laboratory instrument catalog, restrained saturated teal, warm whites. Frame as an autonomous editorial figure, not a website screenshot.
