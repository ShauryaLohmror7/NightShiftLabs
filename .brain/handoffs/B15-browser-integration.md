# Browser integration review

The production browser gate passed all three scenarios against the disposable carrier mock. The two smoke cases also exercise draft restoration and source-labelled replay. Commands run from the project root:

```sh
scripts/nightshift-delivery.sh build
scripts/nightshift-delivery.sh mock
```

The QA frontend listens on 3215 and its disposable backend on 8215, independently of the continuous inspection services. The browser test exposed Next compression buffering the event stream. The explicit events handler now precedes general API rewrites and returns a no-transform cache policy. The lifecycle test observes the first sequenced event and resumes for the next event via a real Chromium EventSource. This run used local mock data.

The operator keyboard check also passed against the active development frontend on 3100 using the B11 branch. It covers keyboard-only answers, hold, return focus and local submission.
