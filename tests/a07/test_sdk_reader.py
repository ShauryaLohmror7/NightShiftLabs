"""Exercise SDK 0.23 parsing and encoding with synthetic connector metadata and an offline transport."""

from unittest.mock import AsyncMock, MagicMock

from unitelabs.sdk import Client

from shared.steps import reader


def element(identifier, label, data_type):
    return {"identifier": identifier, "displayName": label, "dataType": data_type}


async def test_sdk_encodes_all_reader_inputs_and_decodes_structured_96_well_reply(bench):
    integer = {"name": "Integer"}
    string = {"name": "String"}
    wells_schema = {"name": "List", "dataType": string}
    result_schema = {
        "name": "Structure",
        "elements": [
            element("Wavelength", "Wavelength", integer),
            element("Bandwidth", "Bandwidth", integer),
            element("WellIds", "Well IDs", wells_schema),
            element("Absorbances", "Absorbances", {"name": "List", "dataType": {"name": "Real"}}),
        ],
    }
    control = {
        "id": "local-read",
        "name": "Read Absorbance",
        "type": "CONTROL",
        "parameters": {
            "elements": [
                element("Wavelength", "Wavelength", integer),
                element("ReferenceWavelength", "Reference Wavelength", integer),
                element("Bandwidth", "Bandwidth", integer),
                element("Flashes", "Flashes", integer),
                element("SettleTime", "Settle Time", integer),
                element("PlateLayout", "Plate Layout", string),
                element("Wells", "Wells", wells_schema),
            ]
        },
        "responses": {"elements": [element("Result", "Result", result_schema)]},
    }
    bench.client.get = AsyncMock(
        return_value={
            "id": bench.id(reader),
            "name": bench.name(reader),
            "modules": [{"name": "Measurement Controller", "actions": [control]}],
        }
    )

    # The actual get_service builds the modules, action, SDK types and parser. Only HTTP and SSE are fixtures.
    async def get_service(service_id):
        return await Client.get_service(bench.client, service_id)

    bench.client.get_service.side_effect = get_service
    wells = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)]
    readings = {well: index / 1000 for index, well in enumerate(reversed(wells))}
    subscription = MagicMock()
    subscription.__aiter__.return_value = [
        (
            "response",
            {
                "Result": {
                    "WellIds": [{"value": well} for well in readings],
                    "Absorbances": [{"value": od} for od in readings.values()],
                    "Wavelength": {"value": 492},
                    "Bandwidth": {"value": 10},
                }
            },
        )
    ]
    bench.client.create_subscription = AsyncMock(return_value=subscription)
    assert await reader.read_absorbance.fn(bench.name(reader), wells) == readings
    bench.client.create_subscription.assert_awaited_once_with(
        action_id="local-read",
        parameters={
            "Wavelength": {"value": 492},
            "ReferenceWavelength": {"value": 0},
            "Bandwidth": {"value": 10},
            "Flashes": {"value": 10},
            "SettleTime": {"value": 0},
            "PlateLayout": {"value": "96"},
            "Wells": [{"value": well} for well in wells],
        },
    )
    subscription.__aexit__.assert_awaited_once()
