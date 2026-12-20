import pytest

from brain.numbers import format_indian, parse_amount, parse_spoken_digits, spell_out, to_ascii_digits


@pytest.mark.parametrize(
    "text, expected",
    [
        # digits
        ("45000", 45000),
        ("45,000", 45000),
        ("1,25,000", 125000),
        ("₹45,000", 45000),
        ("Rs. 12500", 12500),
        ("45000 rupees", 45000),
        ("45k", 45000),
        # lakh / crore
        ("1.5 lakh", 150000),
        ("2 lakh", 200000),
        ("2 lakh 50 thousand", 250000),
        ("1 crore", 10000000),
        ("lakh", 100000),
        # Hindi fractions
        ("dedh lakh", 150000),
        ("dhai lakh", 250000),
        ("sava lakh", 125000),
        ("sade teen lakh", 350000),
        ("paune do lakh", 175000),
        ("dedh sau", 150),
        ("dhai hazaar", 2500),
        # Hindi words
        ("pachaas hazaar", 50000),
        ("ek lakh bees hazaar", 120000),
        ("do sau pachaas", 250),
        ("paanch hazaar", 5000),
        ("pachchees hazaar", 25000),
        ("saath hazaar", 60000),
        # English words
        ("forty five thousand", 45000),
        ("one lakh fifty thousand", 150000),
        ("two thousand five hundred", 2500),
        ("one hundred and fifty thousand", 150000),
        ("seventy five thousand rupees", 75000),
        # mixed
        ("twelve thousand paanch sau", 12500),
        ("do lakh twenty thousand", 220000),
        ("ek lakh fifty thousand", 150000),
        # Devanagari
        ("डेढ़ लाख", 150000),
        ("पचास हजार", 50000),
        ("एक लाख बीस हजार", 120000),
        ("२५०००", 25000),
        # Tamil
        ("ஒன்றரை லட்சம்", 150000),
        ("2 லட்சம்", 200000),
        ("௪௫௦௦௦", 45000),
        # in a sentence
        ("mera bill dedh lakh ka tha", 150000),
        ("the bill was 45000 rupees", 45000),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "hello there", "I don't remember", "bill"])
def test_parse_amount_none(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1 0 0 2 3 4 5 6", "10023456"),
        ("10023456", "10023456"),
        ("one zero zero two three four five six", "10023456"),
        ("ek shunya shunya do teen char paanch chhe", "10023456"),
        ("double zero two", "002"),
        ("triple five", "555"),
        ("१००२३४५६", "10023456"),
        ("H P 1 0 0 2 3 4 5 6", "10023456"),
        ("HP-10023456", "10023456"),
        ("hello", ""),
    ],
)
def test_parse_spoken_digits(text, expected):
    assert parse_spoken_digits(text) == expected


def test_to_ascii_digits():
    assert to_ascii_digits("१२३ ௪௫ 6") == "123 45 6"


@pytest.mark.parametrize(
    "amount, text",
    [(0, "0"), (999, "999"), (1000, "1,000"), (45000, "45,000"), (150000, "1,50,000"), (10000000, "1,00,00,000")],
)
def test_format_indian(amount, text):
    assert format_indian(amount) == text


def test_spell_out():
    assert spell_out("HP-10023456") == "H P 1 0 0 2 3 4 5 6"
    assert spell_out("CLM-2026-5123") == "C L M 2 0 2 6 5 1 2 3"
