from types import SimpleNamespace

import pytest

from aira.turns import DIGIT_DELAY, NORMAL_DELAY, TurnPolicy, endpoint_delay


@pytest.mark.parametrize(
    "text",
    [
        "PIN code hai",
        "double zero",
        "PIN एक एक ट्रिपल",
        "one one triple zero",
        "पिन कोड एक",
        "110",
        "१२ ३",
        "one two three",
        "पिन कोड ४००",
        "ek do teen",
        "pin code zero",
    ],
)
def test_wait_inside_number(text):
    assert endpoint_delay(text) == DIGIT_DELAY


@pytest.mark.parametrize(
    "text",
    [
        "",
        "CBC",
        "cancel kar do",
        "pin code 110 001",
        "PIN double ek triple zero 1",
        "डबल एक ट्रिपल शून्य एक",
        "१२३४५६",
        "one two three four five six",
        "नौ बजे",
        "HbA1c",
    ],
)
def test_no_extra_delay(text):
    assert endpoint_delay(text) == NORMAL_DELAY


def test_pause_experiment():
    # Replay the same labelled gaps for both policies. Last two are held out.
    cases = [
        ("pin code 110", 0.85, False),
        ("one two", 0.7, False),
        ("पिन कोड", 0.95, False),
        ("PIN 5", 0.8, False),
        ("CBC", 0.7, True),
        ("हाँ जी", 0.6, True),
        ("pin code 110001", 0.7, True),
        ("कर दो", 0.8, True),
        ("पिन ४००", 1.1, False),
        ("thyroid profile", 0.9, True),
    ]
    for group in (cases[:8], cases[8:]):

        def errors(policy, group=group):
            return sum((gap >= policy(text)) != end for text, gap, end in group)

        assert errors(endpoint_delay) == 0
        assert errors(lambda _: NORMAL_DELAY) > 0


def test_segmented_pin_resets_after_commit():
    updates = []
    session = SimpleNamespace(
        on=lambda *args: None,
        update_options=lambda endpointing_opts: updates.append(
            endpointing_opts["min_delay"]
        ),
    )
    policy = TurnPolicy(session)
    policy.final("pin 110")
    policy.final("00")
    policy.final("1")
    assert updates == [DIGIT_DELAY, NORMAL_DELAY]
    policy.final("pin 4")
    policy.committed(SimpleNamespace(item=SimpleNamespace(type="message", role="user")))
    assert policy.pending == "" and updates[-1] == NORMAL_DELAY


@pytest.mark.parametrize("text", ["haan ji!", "हाँ जी", "Haan", "जी", "okay", "yes"])
def test_ack_depends_on_when_speech_started(text):
    session = SimpleNamespace(on=lambda *a: None, agent_state="speaking")
    policy = TurnPolicy(session)
    onset = SimpleNamespace(new_state="speaking")
    policy.speech_started(onset)
    session.agent_state = "listening"
    assert not policy.accept(text, final=True)
    assert policy.pending == ""
    policy.speech_started(onset)
    assert policy.accept(text, final=True)


@pytest.mark.parametrize(
    "text", ["Ruko", "हाँ जी, रुको!", "nahi", "stop", "change to CBC"]
)
def test_corrections_are_not_backchannels(text):
    policy = TurnPolicy(SimpleNamespace(on=lambda *a: None, agent_state="speaking"))
    policy.speech_started(SimpleNamespace(new_state="speaking"))
    assert policy.accept(text, final=True)


@pytest.mark.parametrize(
    "text", ["[noise]", "(breathing)", "...", "", "[background noise]"]
)
def test_no_model_turn_for_non_speech(text):
    policy = TurnPolicy(SimpleNamespace(on=lambda *a: None))
    assert not policy.accept(text, final=True)


@pytest.mark.parametrize("prefix", ["मुझे सीबीसी का", "mujhe ECG ka", "मम्मी के"])
def test_allow_a_pause_before_the_rest_of_the_request(prefix):
    assert endpoint_delay(prefix) > NORMAL_DELAY
    assert endpoint_delay(prefix + " test करवाना है") == NORMAL_DELAY
