import json

import cves

def test_contains_phrase_ignores_case():
    # Watchlist matching should work even when product names use different casing.
    assert cves.contains_phrase("Acme:Router", "router")

def test_contains_phrase_requires_a_word_boundary():
    # A short watchlist term must not match as a substring of a different product.
    assert not cves.contains_phrase("Acme:RouterX", "router")

def test_failed_test():
    assert False == True

def test_extract_affected_products_includes_vendor_product_and_module():
    # Product data and vulnerable CPE entries are combined; non-vulnerable CPEs are ignored.
    cve = {
        "affected": [
            {
                "affectedData": [
                    {
                        "vendor": " Acme ",
                        "product": " Router ",
                        "modules": ["Web UI"],
                    }
                ]
            }
        ],
        "configurations": [
            {
                "nodes": [
                    {
                        "cpeMatch": [
                            {
                                "vulnerable": True,
                                "criteria": "cpe:2.3:a:Example:Gateway:*:*:*:*:*:*:*:*",
                            },
                            {
                                "vulnerable": False,
                                "criteria": "cpe:2.3:a:Example:Operating_System:*:*:*:*:*:*:*:*",
                            },
                        ]
                    }
                ]
            }
        ],
    }

    assert cves.extract_affected_products(cve) == [
        "acme:router",
        "acme:router:web ui",
        "example:gateway",
    ]


def test_find_matching_categories_returns_category_for_affected_product():
    # A matching affected product should attach its watchlist category label.
    cve = {"affected_products": ["acme:router", "example:unrelated"]}
    watchlist = {
        "categories": {
            "network": {"label": "Network", "terms": ["router", "firewall"]},
            "endpoint": {"label": "Endpoint", "terms": ["workstation"]},
        }
    }

    assert cves.find_matching_categories(cve, watchlist) == ["Network"]


def test_find_matching_categories_ignores_unmatched_products():
    # Products unrelated to every watchlist term should not produce a category.
    cve = {"affected_products": ["acme:printer"]}
    watchlist = {
        "categories": {
            "network": {"label": "Network", "terms": ["router", "firewall"]}
        }
    }

    assert cves.find_matching_categories(cve, watchlist) == []


def test_select_relevant_cves_filters_sorts_and_applies_limit(tmp_path, monkeypatch):
    # Selection keeps matching products, ranks them by score, and returns only the top N.
    watchlist_file = tmp_path / "watchlist.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "categories": {
                    "network": {"label": "Network", "terms": ["router"]}
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cves, "WATCHLIST_FILE", watchlist_file)
    candidates = [
        {"id": "CVE-LOW", "score": 4.0, "affected_products": ["acme:router"]},
        {"id": "CVE-UNMATCHED", "score": 10.0, "affected_products": ["acme:printer"]},
        {"id": "CVE-HIGH", "score": 9.0, "affected_products": ["example:router"]},
        {"id": "CVE-MIDDLE", "score": 7.0, "affected_products": ["vendor:router"]},
    ]

    selected = cves.select_relevant_cves(candidates, limit=2)

    assert [item["id"] for item in selected] == ["CVE-HIGH", "CVE-MIDDLE"]
    assert selected[0]["matched_categories"] == ["Network"]


def test_get_latest_cves_skips_rejected_and_unscored_items(monkeypatch):
    # The NVD response is faked so filtering and score ordering need no network access.
    payload = {
        "vulnerabilities": [
            {
                "cve": {
                    "id": "CVE-REJECTED",
                    "vulnStatus": "Rejected",
                    "metrics": {
                        "cvssMetricV31": [
                            {"cvssData": {"baseSeverity": "CRITICAL", "baseScore": 9.8}}
                        ]
                    },
                }
            },
            {
                "cve": {
                    "id": "CVE-UNSCORED",
                    "metrics": {
                        "cvssMetricV31": [
                            {"cvssData": {"baseSeverity": "LOW"}}
                        ]
                    },
                }
            },
            {
                "cve": {
                    "id": "CVE-LOW",
                    "descriptions": [{"lang": "en", "value": "Lower score"}],
                    "published": "2026-01-02T00:00:00.000Z",
                    "metrics": {
                        "cvssMetricV31": [
                            {"cvssData": {"baseSeverity": "MEDIUM", "baseScore": 5.0}}
                        ]
                    },
                }
            },
            {
                "cve": {
                    "id": "CVE-HIGH",
                    "descriptions": [{"lang": "en", "value": "Higher score"}],
                    "published": "2026-01-03T00:00:00.000Z",
                    "metrics": {
                        "cvssMetricV31": [
                            {"cvssData": {"baseSeverity": "HIGH", "baseScore": 8.0}}
                        ]
                    },
                }
            },
        ]
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(cves, "urlopen", lambda _url, timeout: FakeResponse())

    results = cves.get_latest_cves()

    assert [item["id"] for item in results] == ["CVE-HIGH", "CVE-LOW"]
    assert [item["score"] for item in results] == [8.0, 5.0]


def test_get_latest_cves_prefers_cvss_v40_and_english_description(monkeypatch):
    # When multiple CVSS versions exist, v4.0 is preferred and English text is selected.
    payload = {
        "vulnerabilities": [
            {
                "cve": {
                    "id": "CVE-MULTI-METRIC",
                    "descriptions": [
                        {"lang": "sv", "value": "Svensk beskrivning"},
                        {"lang": "en", "value": "English description"},
                    ],
                    "published": "2026-01-04T00:00:00.000Z",
                    "metrics": {
                        "cvssMetricV31": [
                            {"cvssData": {"baseSeverity": "HIGH", "baseScore": 8.0}}
                        ],
                        "cvssMetricV40": [
                            {"cvssData": {"baseSeverity": "CRITICAL", "baseScore": 9.1}}
                        ],
                    },
                }
            }
        ]
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(cves, "urlopen", lambda _url, timeout: FakeResponse())

    results = cves.get_latest_cves()

    assert results[0]["score"] == 9.1
    assert results[0]["severity"] == "CRITICAL"
    assert results[0]["description"] == "English description"
