import asyncio

import pytest
from livekit.agents import llm

from aira.lab_voice import read_intent


@pytest.mark.parametrize(
    "arguments,expected",
    [
        ('{"intent":"book"}', "book"),
        ('{"intent":"confirm"}', "clarify"),
        ('{"intent":"cancel","confirmed":true}', "clarify"),
        ("not JSON", "clarify"),
    ],
)
def test_model_can_only_classify(arguments, expected):
    async def stream():
        yield llm.ChatChunk(
            id="fiction",
            delta=llm.ChoiceDelta(role="assistant", content="Booking successful"),
        )
        yield llm.ChatChunk(
            id="tool",
            delta=llm.ChoiceDelta(
                role="assistant",
                tool_calls=[
                    llm.FunctionToolCall(
                        name="route_request", arguments=arguments, call_id="test"
                    )
                ],
            ),
        )

    assert asyncio.run(read_intent(stream())) == expected
