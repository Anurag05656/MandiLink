"""Phase 8: language, about page, metadata and accessible fragments."""

from __future__ import annotations

import gettext
import re

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils import translation

from apps.accounts.models import Language, Profile, Role
from apps.accounts.services import create_account
from apps.insights.templatetags.insight_tags import day_range, inr
from apps.prices.models import Commodity


@pytest.mark.django_db
def test_about_page_explains_the_project_without_invented_numbers(client):
    response = client.get(reverse("core:about"))
    assert response.status_code == 200
    html = response.content.decode()
    for heading in (
        "The problem",
        "What is price discovery?",
        "What is market linkage?",
        "How MandiLink helps",
        "Where the data comes from",
        "How to read a price",
        "Limitations",
    ):
        assert heading in html
    assert "Agmarknet" in html
    assert "not financial advice" in html


@pytest.mark.django_db
def test_sitemap_and_robots_expose_public_pages_only(client):
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert sitemap["Content-Type"].startswith("application/xml")
    body = sitemap.content.decode()
    assert "/about/" in body
    assert "/prices/" in body
    assert "/accounts/" not in body

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    text = robots.content.decode()
    assert "Disallow: /accounts/" in text
    assert "Sitemap: " in text


@pytest.mark.django_db
def test_base_layout_has_metadata_favicon_and_live_fragment(client):
    html = client.get("/").content.decode()
    assert '<meta name="description"' in html
    assert '<meta property="og:title"' in html
    assert '<meta property="og:description"' in html
    assert 'rel="icon"' in html
    assert '<meta name="description" content="Real Agmarknet mandi prices' in html


def test_inr_uses_indian_digit_grouping_for_lakh_amounts():
    assert inr("125000") == "₹1,25,000.00"
    assert inr(1250000) == "₹12,50,000.00"
    assert inr("2500") == "₹2,500.00"
    assert inr("2500.5") == "₹2,500.50"
    assert inr(None) == "—"
    assert inr("not-a-number") == "—"


def test_chart_range_labels_are_translated():
    with translation.override("en"):
        assert [day_range(n) for n in (7, 30, 90)] == ["7D", "30D", "90D"]
    with translation.override("hi"):
        assert [day_range(n) for n in (7, 30, 90)] == ["7 दिन", "30 दिन", "90 दिन"]
    with translation.override("pa"):
        assert [day_range(n) for n in (7, 30, 90)] == ["7 ਦਿਨ", "30 ਦਿਨ", "90 ਦਿਨ"]


def test_compiled_hindi_and_punjabi_catalogs_cover_the_same_messages():
    catalogs: dict[str, set[str]] = {}
    for code in ("hi", "pa"):
        path = settings.BASE_DIR / "locale" / code / "LC_MESSAGES" / "django.mo"
        with path.open("rb") as handle:
            catalogs[code] = set(gettext.GNUTranslations(handle)._catalog)
    assert catalogs["hi"] == catalogs["pa"]


@pytest.mark.django_db
def test_hindi_pages_translate_navigation_labels_forms_and_empty_states(client):
    Commodity.objects.create(name="Onion")
    client.post(reverse("set_language"), {"language": "hi", "next": "/"})
    expected = {
        "/": ["मुख्य नेविगेशन", "सामग्री पर जाएँ", "दाम खोजें"],
        "/prices/?search=zzzznotfound": [
            "राज्य",
            "ज़िला",
            "वस्तु",
            "कोई मेल खाते दाम नहीं",
        ],
        "/prices/onion/": [
            "7 दिन",
            "30 दिन",
            "90 दिन",
            "कीमत इतिहास डाउनलोड करें (CSV)",
        ],
        "/compare/": [
            "मंडियों की तुलना के लिए फसल चुनें",
            "परिवहन दर (₹/क्विंटल/किमी)",
            "जैसे 2",
        ],
        "/about/": ["समस्या", "सीमाएँ"],
        "/offline/": ["ऑफ़लाइन", "आप ऑफ़लाइन हैं", "दाम खोजक खोलें"],
        "/accounts/login/": ["ईमेल पता", "पासवर्ड"],
    }
    for path, needles in expected.items():
        html = client.get(path).content.decode()
        assert 'lang="hi"' in html, path
        for needle in needles:
            assert needle in html, (path, needle)


@pytest.mark.django_db
def test_punjabi_pages_translate_navigation_labels_forms_and_empty_states(client):
    Commodity.objects.create(name="Onion")
    response = client.post(reverse("set_language"), {"language": "pa", "next": "/"})
    assert response.status_code == 302

    expected = {
        "/": ["ਮੁੱਖ ਨੈਵੀਗੇਸ਼ਨ", "ਸਮੱਗਰੀ 'ਤੇ ਜਾਓ", "ਕੀਮਤਾਂ", "ਪੰਜਾਬੀ"],
        "/prices/?search=zzzznotfound": [
            "ਰਾਜ",
            "ਜ਼ਿਲ੍ਹਾ",
            "ਵਸਤੂ",
            "ਕੋਈ ਮੇਲ ਖਾਂਦੀ ਕੀਮਤ ਨਹੀਂ",
        ],
        "/prices/onion/": [
            "7 ਦਿਨ",
            "30 ਦਿਨ",
            "90 ਦਿਨ",
            "ਕੀਮਤ ਇਤਿਹਾਸ ਡਾਊਨਲੋਡ ਕਰੋ (CSV)",
        ],
        "/compare/": [
            "ਮੰਡੀਆਂ ਦੀ ਤੁਲਨਾ ਲਈ ਫਸਲ ਚੁਣੋ",
            "ਢੋਆ-ਢੁਆਈ ਦਰ (₹/ਕੁਇੰਟਲ/ਕਿ.ਮੀ.)",
            "ਜਿਵੇਂ 2",
        ],
        "/about/": ["ਸਮੱਸਿਆ", "ਸੀਮਾਵਾਂ"],
        "/offline/": ["ਔਫਲਾਈਨ", "ਤੁਸੀਂ ਔਫਲਾਈਨ ਹੋ", "ਕੀਮਤ ਖੋਜਕਰਤਾ ਖੋਲ੍ਹੋ"],
        "/accounts/login/": ["ਈਮੇਲ ਪਤਾ", "ਪਾਸਵਰਡ"],
    }
    for path, needles in expected.items():
        html = client.get(path).content.decode()
        assert 'lang="pa"' in html, path
        assert 'value="pa"' in html, path
        for needle in needles:
            assert needle in html, (path, needle)


@pytest.mark.django_db
def test_results_empty_states_use_second_level_headings(client):
    compare_html = client.get("/compare/").content.decode()
    assert re.search(
        r"<h2[^>]*>\s*Choose a crop to compare mandis\s*</h2>", compare_html
    )
    market_html = client.get("/market/?search=zzzznotfound").content.decode()
    assert re.search(
        r"<h2[^>]*>\s*No listings match these filters\s*</h2>", market_html
    )


@pytest.mark.django_db
def test_public_page_metadata_is_unique(client):
    paths = ["/", "/prices/", "/compare/", "/market/", "/about/", "/accounts/login/"]
    titles = []
    descriptions = []
    for path in paths:
        html = client.get(path).content.decode()
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        description = re.search(
            r'<meta name="description" content="(.*?)">', html, re.S
        )
        assert title and description, path
        titles.append(title.group(1).strip())
        descriptions.append(description.group(1).strip())
    assert len(set(titles)) == len(paths)
    assert len(set(descriptions)) == len(paths)


@pytest.mark.django_db
def test_language_switch_persists_to_profile(client):
    user, _profile = create_account(
        role=Role.FARMER,
        name="Hindi Farmer",
        email="hindi@example.com",
        phone="9876543210",
        password="MandiLink!2026#Safe",
        state="Keralam",
        district="Ernakulam",
    )
    client.force_login(user)

    response = client.post(
        reverse("set_language"),
        {"language": "hi", "next": "/"},
    )

    assert response.status_code == 302
    user.profile.refresh_from_db()
    assert user.profile.language == Language.HINDI
    assert client.cookies["django_language"].value == "hi"


@pytest.mark.django_db
def test_saved_language_is_restored_after_login():
    user, _profile = create_account(
        role=Role.FARMER,
        name="Hindi Farmer",
        email="saved@example.com",
        phone="9876543211",
        password="MandiLink!2026#Safe",
        state="Keralam",
        district="Ernakulam",
    )
    Profile.objects.filter(user=user).update(language=Language.HINDI)

    client = Client()
    client.force_login(user)
    try:
        html = client.get("/about/").content.decode()
        assert 'lang="hi"' in html
        assert "समस्या" in html
    finally:
        translation.deactivate_all()


@pytest.mark.django_db
def test_language_switch_persists_punjabi_to_profile(client):
    user, _profile = create_account(
        role=Role.FARMER,
        name="Punjabi Farmer",
        email="punjabi@example.com",
        phone="9876543212",
        password="MandiLink!2026#Safe",
        state="Punjab",
        district="Ludhiana",
        village="Khanna",
    )
    client.force_login(user)

    response = client.post(reverse("set_language"), {"language": "pa", "next": "/"})

    assert response.status_code == 302
    user.profile.refresh_from_db()
    assert user.profile.language == Language.PUNJABI
    assert client.cookies["django_language"].value == "pa"


@pytest.mark.django_db
def test_saved_punjabi_is_restored_after_login():
    user, _profile = create_account(
        role=Role.FARMER,
        name="Punjabi Farmer",
        email="saved-punjabi@example.com",
        phone="9876543213",
        password="MandiLink!2026#Safe",
        state="Punjab",
        district="Ludhiana",
        village="Khanna",
        language=Language.PUNJABI,
    )

    client = Client()
    client.force_login(user)
    try:
        html = client.get("/about/").content.decode()
        assert 'lang="pa"' in html
        assert "ਸਮੱਸਿਆ" in html
    finally:
        translation.deactivate_all()


@pytest.mark.django_db
def test_explorer_results_region_is_announced(client):
    html = client.get("/prices/").content.decode()
    assert 'id="results"' in html
    assert 'aria-live="polite"' in html
