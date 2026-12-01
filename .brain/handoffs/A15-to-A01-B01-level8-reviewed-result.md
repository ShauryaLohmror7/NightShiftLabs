# Publishing the unseen workflow's RESULT

A01 can publish a running or terminal `w09-unseen` job with the usual offline exporter. Before a review is available, B01 gets the authenticated run identity, assignment, known device history, RESULT log receipt and observed workflow state. The public result and original line are null. The file stays at `evidence/platform/level-8/<platform-run-id>.json`.

**Timed agent.** After the 15:15 release, read the organizer's request and declare the publishable output in a local JSON schema file. Use an object with explicit `properties` at each object level. Mark the request's mandatory fields in `required`. Each field needs a JSON type. Arrays need `items`. A field may allow null by listing its type and `"null"`. Strings can use a reviewed `enum` or `format: "date-time"`. Objects are closed. Choose string fields only for values intended for publication. Review names, nesting and types against the request independently of any emitted values.

**Bind the review.** Set `capture` to this job's published capture, `reviewed_schema` to the reviewed schema file and `spec` to a separate local JSON path outside the public evidence tree. Copy scope from the authenticated capture. This command assembles the version-1 envelope.

```sh
jq --slurpfile shape "$reviewed_schema" \
  '{schema_version, workflow_slug, experiment_id, plan_version, controller_run_id, platform_run_id, team_name, device_set} + {schema: $shape[0]}' \
  "$capture" > "$spec"
```

**Publish.** Use the same local job ID and DB as the initial export. Omit `--follow` for one terminal snapshot.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller.export "$local_run_id" \
  --db "$database" --level8-output-spec "$spec" --follow
```

The first reviewed publication pins the canonical spec digest in `level8_output_spec_sha256`. Reconnect with the same spec. A metadata-only receipt can acquire reviewed fields at its existing event ID and sequence. B01 should reload the file to see that enrichment if it already consumed the cursor. Unknown, mistyped or sensitive fields are withheld independently. An array with a withheld element is omitted to preserve its indexing. The exact original line is published only on a complete, sanitized, type-sensitive match, including required fields and unique keys. Workflow completion leaves the scientific verdict unverified until separately supported by an independent report.
