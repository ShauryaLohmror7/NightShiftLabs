from nightshift.intake import extract_spec


def test_common_protocol_units_keep_the_source_text():
    spec = extract_spec("custom", "screen across 0 to 100g/L over 72 hours. return growth rates.")
    values = [(r.source.quote, r.quantity.value, r.quantity.unit) for r in spec.requirements if r.quantity]
    assert values == [("0 to 100g/L", 0.0, "ng/mL"), ("100g/L", 100_000_000.0, "ng/mL"),
                      ("72 hours", 4320.0, "min")]
    assert not any("unsupported quantity" in issue for issue in spec.ambiguities)
    assert any("actions and measurements" in issue for issue in spec.ambiguities)
