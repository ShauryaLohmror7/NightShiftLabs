from decimal import Decimal
from typing import Annotated

from prefect.input import RunInput
from pydantic import Field, StringConstraints
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import get_logger, phase


class Weighing(RunInput):
    sample_plate_g: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
    counterweight_g: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class FirstWeighing(Weighing):
    barcode: Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


@phase(name="02: Weigh sample and counterweight")
async def phase_balance(shaker: str) -> tuple[str, list[dict[str, float]], bool]:
    prompt = (
        f"Remove the sample plate from the released clamp on {shaker}. Scan its barcode, weigh it and the "
        "counterweight separately, and enter both masses in grams. Keep both plates at the balance."
    )
    first = await ask_operator(prompt, FirstWeighing, description=prompt)
    answer = first
    weighings = []
    for attempt in range(1, 4):
        if attempt > 1:
            prompt = (
                f"Weighing {attempt} of 3 for {first.barcode}. Adjust the water in the counterweight, "
                "weigh both plates again, and enter both new masses in grams."
            )
            answer = await ask_operator(prompt, Weighing, description=prompt)
        weighings.append({"sample_plate_g": answer.sample_plate_g, "counterweight_g": answer.counterweight_g})
        difference = abs(Decimal(str(answer.sample_plate_g)) - Decimal(str(answer.counterweight_g)))
        if difference <= 2:
            return first.barcode, weighings, True
        get_logger().warning("Weighing %d differs by %s g, above the 2 g limit.", attempt, difference)
    get_logger().warning("Stopped after three out-of-balance weighings. Both plates remain with the operator.")
    return first.barcode, weighings, False
