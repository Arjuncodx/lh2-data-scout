import pytest

from app.quotes import find_quote, unquoted_amounts

PAGE = (
    "Our archive. We hold 1,200 hours of “clinical” audio –  recorded\nsince 2009.\n"
    "We may not sell customer data to third parties. Users keep their rights."
)


def test_curly_quotes_dashes_spaces_and_letter_size_do_not_matter():
    found = find_quote('we hold 1,200 hours of "clinical" audio - recorded since 2009', PAGE, True)
    assert found == "We hold 1,200 hours of “clinical” audio –  recorded\nsince 2009"


@pytest.mark.parametrize(
    "quote",
    [
        "We hold 9,200 hours of clinical audio recorded since 2009",
        "We hold 1,200 hours of clinical audio recorded since 2019",
        "We may sell customer data to third parties",
        "We hold the largest private archive of legal contracts in Europe",
        "customer data",
        "",
    ],
    ids=["number", "year", "lost not", "made up", "too short", "empty"],
)
@pytest.mark.parametrize("exact_only", [True, False])
def test_a_wrong_quote_is_refused(quote, exact_only):
    assert find_quote(quote, PAGE, exact_only) is None


def test_a_near_match_counts_only_where_a_word_cannot_reverse_the_meaning():
    quote = 'We hold 1,200 hours of "clinical" audios - recorded since 2009'
    assert find_quote(quote, PAGE, exact_only=False).startswith("We hold 1,200 hours")
    assert find_quote(quote, PAGE, exact_only=True) is None


def test_two_places_joined_together_are_refused():
    assert find_quote("Our archive. Users keep their rights.", PAGE, exact_only=False) is None


def test_special_pdf_letters_and_invisible_hyphens_do_not_matter():
    page = "All de-\u00adidentiﬁed data is conﬁdential and stays with the customer."
    assert find_quote("de-identified data is confidential and stays", page, True)


def test_the_saved_quote_is_really_on_the_page():
    page = "İstanbul office. " + PAGE
    assert find_quote("users keep their rights", page, True) in page


def test_a_quote_without_its_brackets_gets_the_full_sentence_of_the_page():
    page = (
        "The customer owns all customer data (including files, messages and images), and we may "
        "use it only to provide the service to the customer."
    )
    short = "The customer owns all customer data, and we may use it only to provide the service"
    short = short.replace("data,", "data")
    assert find_quote(short, page, exact_only=True) == page[: page.index(" to the customer.")]


def test_a_left_out_not_is_never_repaired():
    page = "We may license the customer data to our partners, but not to anyone who trains models."
    short = "We may license the customer data to anyone who trains models."
    assert find_quote(short, page, exact_only=True) is None


@pytest.mark.parametrize(
    ("sentence", "quote", "missing"),
    [
        ("Over 1.4 billion documents", "contains 1,400 million documents", []),
        ("About 8.6 million records", "8,613,402 de-identified records", []),
        ("It has 2B exercises and 500+ million users", "two billion exercises, 500M users", []),
        ("It holds 3 billion records", "3 million records", ["3 billion"]),
        ("40% of 9,000 clinics", "in 9,000 clinics", ["40"]),
        ("A 450,000-person firm, 10–20 million rows", "450,000 people and 10-20 million", []),
        ("A 450,000-person firm", "no number here", ["450,000"]),
        ("COVID-19 scans", "no number here", []),
        ("$1.3bn, 100k+ users and FY2025", "1.3 billion and 100,000", []),
        ("Its 10-K of 2025 names two contracts and 24/7 support", "no number here", []),
    ],
)
def test_amounts_in_our_sentences_must_be_in_a_quote(sentence, quote, missing):
    assert unquoted_amounts([sentence], [quote]) == missing
