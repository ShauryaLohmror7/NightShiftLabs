import json
from typing import Literal

from prefect.input import RunInput
from shared.library.science import PlateMap, standard_curve_result
from shared.library.science.curve import _read_difference
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import get_logger, phase


class ReadSelection(RunInput):
    read: Literal["A", "B"]


PLATE_MAP = PlateMap.from_columns(
    blanks=[f"{row}1" for row in "ABCDEFGH"],
    standard_rows="AB",
    standards_by_column={col: 10 * (col - 1) for col in range(2, 10)},
    sample_rows="CDEFGH",
    sample_column_pairs=[(col, col + 1) for col in range(2, 11, 2)],
    sample_ids=[f"S{i:02}" for i in range(1, 31)],
)


@phase(name="05: Select read and quantify samples")
async def phase_analyze(barcode: str, reads: dict) -> dict:
    # Use the same exact comparison as the reducer; float conversion can round a difference down to 5%.
    difference = _read_difference(reads["A"], reads["B"], PLATE_MAP)
    choice = None
    get_logger().info("CURVE_AGREEMENT " + json.dumps({
        "plate": barcode, "read_difference_pct": None if difference is None else float(difference),
    }, allow_nan=False))
    if difference is not None and difference > 5:
        prompt = (
            f"Plate {barcode}: the mean relative difference on the 16 standard wells exceeds 5% "
            f"(approximately {float(difference):.8g}%). Select read A or B to use for quantification."
        )
        answer = await ask_operator(prompt, ReadSelection, description=prompt)
        choice = answer.read
        get_logger().info("OPERATOR_READ_CHOICE " + json.dumps({"plate": barcode, "read": choice}))
    return standard_curve_result(
        barcode, reads["A"], reads["B"], PLATE_MAP, protocol="L3",
        agreement_limit_pct=5, cv_limit_pct=20, read_choice=choice,
    )
