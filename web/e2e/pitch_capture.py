"""Render one published A15/B14 capture as a standalone, offline pitch asset."""

import argparse
import json
from html import escape
from pathlib import Path

from nightshift.platform.levels import ROOT, RUN_ID, load_capture


def pre(value):
    return "<pre>" + escape(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)) + "</pre>"


def render(capture):
    rows = []
    timeline = capture["timeline"] or capture["events"]
    barcodes = {r["barcode"] for r in timeline if isinstance(r.get("barcode"), str) and r["barcode"]}
    for row in timeline:
        answers = row.get("answers")
        if isinstance(answers, dict):
            barcodes.update(value for field, value in answers.items()
                            if "barcode" in field.lower() and isinstance(value, str) and value)
    for record in timeline:
        kind = record["kind"]
        observed = record.get("observed_at") or record["timestamp"]
        # The controller projection already went through B14's public evidence reader.
        # Free-form event payloads, operator answers and sample identifiers stay out of the pitch.
        detail = {k: record[k] for k in ("receipt", "status", "prompt", "logged_at", "wavelength_nm", "readings",
                                          "WellIds", "Absorbances") if record.get(k) is not None}
        if isinstance(detail.get("prompt"), str):
            for barcode in sorted(barcodes, key=len, reverse=True):
                detail["prompt"] = detail["prompt"].replace(barcode, "[sample]")
        rows.append(f"<tr><td>{record['sequence']}</td><td>{escape(observed)}</td><td>{escape(kind)}</td>"
                    f"<td>{pre(detail) if detail else ''}</td></tr>")
    check = capture.get("wash_check")
    comparison = ""
    if check:
        agreement = "matches" if check["matches"] else "differs from"
        outcome = "passed" if check["assay_passed"] else "failed"
        comparison = (f"<h2>Reader check</h2><p>The recorded result {agreement} the calculation from the captured "
                      f"barcode and reader logs. The wash check {outcome}. {check['above_limit']} of {check['wells']} "
                      f"wells exceeded {check['limit_od']} OD. Mean OD was {check['mean_od']}.</p>"
                      f"<p>Reader sequence {check['reader_sequence']} · Result sequence {check['result_sequence']}</p>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Level {capture['level']} platform recording</title>
<style>body{{font:18px/1.5 system-ui;color:#102e30;max-width:76rem;margin:4vw}}h1,h2{{line-height:1.15}}
td,th{{text-align:left;padding:.45rem;vertical-align:top;border-bottom:1px solid #bbb}}table{{border-collapse:collapse}}
pre{{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:.83em}}summary{{cursor:pointer}}</style>
<h1>Level {capture['level']} · Platform simulation recording</h1>
<p>Platform run <code>{escape(capture['platform_run_id'])}</code></p>
<p>Execution <strong>{escape(capture['status'])}</strong> · Capture verification <strong>{escape(capture['verification'])}</strong></p>
{comparison}<h2>Observed timeline</h2><table><thead><tr><th>Sequence</th><th>Recorded at</th><th>Event</th>
<th>Public details</th></tr></thead><tbody>{''.join(rows)}</tbody></table></html>\n"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", type=int)
    parser.add_argument("platform_run_id")
    parser.add_argument("output", type=Path, help="new .html file")
    args = parser.parse_args()
    if not RUN_ID.fullmatch(args.platform_run_id) or args.level < 1:
        parser.error("Choose a published platform run ID and level.")
    source = ROOT / "evidence" / "platform" / f"level-{args.level}" / f"{args.platform_run_id}.json"
    try:
        page = render(load_capture(source, args.level))
        with args.output.open("x", encoding="utf-8") as out:
            out.write(page)
    except (OSError, KeyError, TypeError, ValueError):
        parser.exit(1, "Could not read the verified capture or write a new offline page.\n")
    print("Created the offline platform recording.")


if __name__ == "__main__":
    main()
