# Browser integration review

The production browser gate passed all three scenarios against the disposable carrier mock. The two smoke cases also exercise draft restoration and source-labelled replay. Commands run from the project root:

```sh
scripts/nightshift-delivery.sh build
scripts/nightshift-delivery.sh mock
```

The QA frontend listens on 3215 and its disposable backend on 8215, independently of the continuous inspection services. The browser test exposed Next compression buffering the event stream. The explicit events handler now precedes general API rewrites and returns a no-transform cache policy. The lifecycle test observes the first sequenced event and resumes for the next event via a real Chromium EventSource. This run used local mock data.

The operator keyboard check also passed against the active development frontend on 3100 using the B11 branch. It covers keyboard-only answers, hold, return focus and local submission.

## Offline capture and delivery review

The worker timed out after 2700 seconds. B01 reviewed and tested the work separately on integration commit `c432941`. The updated local mock Chromium suite passed all four cases, including submitting the operator form in the UI and comparing the downloaded scientific report against the stored API response. Three event-export tests and both Python delivery tests passed.

The `pitch-capture` command rendered authentic Level 1 and Level 2 recordings with 19 and 77 controller observations, respectively. Offline Chromium displayed both standalone HTML files without external requests. The Level 1 wash criterion failed on 40 of 96 measured wells, and the independent capture verification passed. Level 2 remained scientifically unverified in this snapshot. Sample barcodes were absent from the pitch projections, including a Level 2 barcode originally supplied in an operator response. This worker performed zero platform operations.
