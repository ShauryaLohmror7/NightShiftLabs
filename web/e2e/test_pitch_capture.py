"""Public presentation projection of a sparse controller timeline."""

from .pitch_capture import render


def test_sparse_projection_removes_barcode_even_from_a_reviewed_prompt():
    capture = {
        "platform_run_id": "format-test", "level": 1, "status": "stopped",
        "verification": "unverified", "events": [], "timeline": [
            {"sequence": 4, "kind": "operator_barcode", "observed_at": "2026-12-01T10:00:00Z",
             "barcode": "sample-marker"},
            {"sequence": 6, "kind": "operator_answer_accepted", "observed_at": "2026-12-01T10:00:40Z",
             "answers": {"sample_barcode": "answer-barcode"}},
            {"sequence": 7, "kind": "operator_prompt_logged", "observed_at": "2026-12-01T10:01:00Z",
             "prompt": "Unload sample-marker and answer-barcode <safely>."},
        ],
    }
    page = render(capture)
    assert "sample-marker" not in page and "answer-barcode" not in page
    assert "Unload [sample] and [sample] &lt;safely&gt;." in page
    assert "<td>4</td>" in page and "<td>7</td>" in page and "<td>5</td>" not in page
    assert "unverified" in page and "Reader check" not in page
