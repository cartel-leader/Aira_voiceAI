from datetime import date

import pytest

from aira.details import (
    Clarify,
    Draft,
    appointment_day,
    appointment_hour,
    catalog_answer,
    demo_pin,
    digit_groups,
    normalize,
)

TODAY = date(2030, 1, 31)


@pytest.mark.parametrize(
    "pin",
    [
        "110 001",
        "one one triple zero 1",
        "one one double zero zero one",
        "double ek triple shunya 1",
        "double 1 triple 0 ek",
        "डबल एक ट्रिपल ज़ीरो एक",
        "डबल १ ट्रिपल ० १",
        "one one zero zero zero one",
        "११०००१",
        "एक एक शून्य शून्य शून्य एक",
        "ek ek zero zero zero ek",
    ],
)
def test_postal_digits(pin):
    assert demo_pin(f"Mera demo PIN code hai {pin}. PIN repeat karo.") == "110001"
    assert Draft().revise(pin, TODAY).pin == "110001"


def test_no_general_secret_echo():
    assert demo_pin("my bank pin is 1234") is None
    assert demo_pin("OTP demo PIN 123456") is None
    assert demo_pin("demo PIN 110001 110002") is None


def test_mixed_language_correction():
    draft = Draft().revise(
        "कल सुबह ८ बजे मेरा सीबीसी और मम्मी का thyroid profile घर पे करवाना है", TODAY
    )
    assert draft.tests == {"self": ("CBC",), "mother": ("Thyroid",)}
    assert draft.hour == 8 and draft.day == date(2030, 2, 1)
    assert draft.missing() == "six-digit postal PIN"
    draft = draft.revise("110 001", TODAY)
    updated = draft.revise("रुको मम्मी का thyroid नहीं HbA1c. और 9 बजे कर दो", TODAY)
    assert updated.tests == {"self": ("CBC",), "mother": ("HbA1c",)}
    assert updated.pin == "110001" and updated.hour == 9
    assert updated.missing() is None
    with pytest.raises(Clarify):
        updated.revise("add thyroid", TODAY)


def test_replacement_keeps_other_tests_and_independent_state():
    draft = Draft().revise("CBC for mother and HbA1c for mother", TODAY)
    assert draft.revise("mummy ka CBC nahi thyroid", TODAY).tests == {
        "mother": ("HbA1c", "Thyroid")
    }
    assert not Draft().tests


@pytest.mark.parametrize(
    "phrase", ["8 बजे", "at eight", "subah aath baje", "आठ बजे", "08:00", "8am"]
)
def test_time(phrase):
    assert appointment_hour(phrase) == 8


@pytest.mark.parametrize(
    "phrase",
    [
        "tomorrow or today",
        "8 baje ya 9 baje",
        "8:30",
        "9 PM",
        "PIN 123",
        "blood test",
        "sugar test",
        "31/02/2030",
        "monday",
        "sister CBC",
        "book my CBC and MRI",
        "99 baje",
    ],
)
def test_do_not_guess(phrase):
    with pytest.raises(Clarify):
        Draft().revise(phrase, TODAY)


def test_catalog_and_dates():
    assert appointment_day("day after tomorrow", TODAY) == date(2030, 2, 2)
    assert Draft().revise("01/02/2030 at nine", TODAY).day == date(2030, 2, 1)
    assert "350 rupees" in catalog_answer(normalize("CBC price?"))
    assert "blood sample" in catalog_answer("CBC")
    assert "6 hours" in catalog_answer("CBC turnaround")
    assert "the order" in catalog_answer("thyroid preparation")
    assert "rupees" not in catalog_answer("MRI price")
    assert "rupees" not in catalog_answer("CBC and LFT price")


def test_replace_solo_test_but_clarify_multiple():
    draft = Draft().revise("my CBC and mummy thyroid", TODAY)
    assert draft.revise("replace mother test with HbA1c", TODAY).tests == {
        "self": ("CBC",),
        "mother": ("HbA1c",),
    }
    draft = draft.revise("mother CBC", TODAY)
    with pytest.raises(Clarify):
        draft.revise("replace mother test with HbA1c", TODAY)


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("double zero", "00"),
        ("Double five", "55"),
        ("TRIPLE nine", "999"),
        ("डबल शून्य", "00"),
        ("triple do", "222"),
        ("डबल ० triple paanch", "00555"),
    ],
)
def test_repeated_digit_groups(phrase, expected):
    assert digit_groups(normalize(phrase)) == [expected]


@pytest.mark.parametrize(
    "phrase",
    [
        "double",
        "triple 12",
        "double double ek triple zero one",
        "one one triple zero",
        "double one triple zero one two",
    ],
)
def test_do_not_guess_repeated_pin(phrase):
    assert demo_pin("demo PIN " + phrase) is None
    with pytest.raises(Clarify):
        Draft().revise("PIN " + phrase, TODAY)


def test_repeated_pin_with_time():
    draft = Draft().revise("PIN double ek triple zero 1 9 baje", TODAY)
    assert draft.pin == "110001" and draft.hour == 9
    assert demo_pin("bank demo PIN double one triple zero one") is None
