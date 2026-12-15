from __future__ import annotations

from local_seo_audit.business import Business
from local_seo_audit.checks.json_ld import (
    JsonLdLocalBusinessCheck,
    _flatten_nodes,
    _is_local_business_type,
)
from local_seo_audit.models import Status
from tests.conftest import MakeCtx, MakeFetchResult, load_fixture

FULL_LOCAL_BUSINESS = """
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Plumber",
  "name": "Joe's Plumbing",
  "telephone": "+1-609-555-0100",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "123 Main St",
    "addressLocality": "Princeton",
    "addressRegion": "NJ",
    "postalCode": "08540"
  },
  "openingHours": "Mo-Su 00:00-23:59",
  "geo": {"@type": "GeoCoordinates", "latitude": 40.34, "longitude": -74.65}
}
</script>
"""


def test_pass_full_matching_nap(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(
        FULL_LOCAL_BUSINESS,
        business=Business(
            name="Joe's Plumbing", phone="609-555-0100", address="123 Main St, Princeton"
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS


def test_fail_no_json_ld_at_all(make_ctx: MakeCtx) -> None:
    ctx = make_ctx("<html></html>")
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.FAIL


def test_fail_invalid_json(make_ctx: MakeCtx) -> None:
    ctx = make_ctx('<script type="application/ld+json">{not valid json</script>')
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.FAIL


def test_fail_wrong_type(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    {"@context": "https://schema.org", "@type": "Person", "name": "Someone"}
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.FAIL


def test_warn_missing_some_fields(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    {"@context": "https://schema.org", "@type": "Dentist", "name": "Bright Smile",
     "telephone": "609-555-0199"}
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.WARN
    assert "address" in result.evidence


def test_fail_missing_most_fields(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    {"@type": "LocalBusiness", "name": "Bright Smile"}
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.FAIL


def test_warn_nap_mismatch(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(FULL_LOCAL_BUSINESS, business=Business(phone="609-555-9999"))
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.WARN
    assert "does NOT match" in result.evidence


def test_supports_at_graph(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    {"@context": "https://schema.org", "@graph": [
      {"@type": "WebSite", "name": "irrelevant"},
      {"@type": "LocalBusiness", "name": "Joe's Plumbing", "telephone": "609-555-0100",
       "address": "123 Main St, Princeton, NJ", "openingHours": "Mo-Su 00:00-23:59",
       "geo": {"latitude": 1, "longitude": 2}}
    ]}
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS


def test_supports_top_level_array(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    [{"@type": "LocalBusiness", "name": "Joe's Plumbing", "telephone": "609-555-0100",
      "address": "123 Main St", "openingHours": "Mo-Su 00:00-23:59",
      "geo": {"latitude": 1, "longitude": 2}}]
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS


def test_skip_when_unreachable(make_ctx: MakeCtx, make_fetch_result: MakeFetchResult) -> None:
    ctx = make_ctx("", primary=make_fetch_result("https://example.com/", "", status_code=500))
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.SKIP


def test_supports_organization_sub_organization(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "org_suborganization.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Bright Smile Princeton",
            phone="609-555-0120",
            address="45 Nassau St, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "DentalClinic" in result.evidence


def test_supports_organization_department(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "org_department.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Mercer Auto Service Center",
            phone="609-555-0140",
            address="200 Route 1, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "AutoRepair" in result.evidence


def test_supports_makes_offer_nested_business(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "org_makes_offer.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Princeton Heating & Plumbing",
            phone="609-555-0160",
            address="88 Witherspoon St, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "Plumber" in result.evidence


def test_supports_yoast_cross_block_id_references(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "yoast_cross_block_id_refs.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Spark Electric NJ",
            phone="609-555-0180",
            address="300 Mercer St, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "Electrician" in result.evidence


def test_merges_split_blocks_sharing_at_id(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "split_id_merge.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Classic Cuts Barber",
            phone="609-555-0190",
            address="14 Palmer Sq, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "BarberShop" in result.evidence


def test_supports_schema_uri_prefixed_types(make_ctx: MakeCtx) -> None:
    html = load_fixture("json_ld", "schema_uri_type_and_subtype.html")
    ctx = make_ctx(
        html,
        business=Business(
            name="Princeton Family Clinic",
            phone="609-555-0177",
            address="500 Bunn Dr, Princeton",
        ),
    )
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS
    assert "MedicalClinic" in result.evidence


def test_prefers_richest_local_business_over_stub(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    [
      {"@type": "LocalBusiness", "name": "Stub Only"},
      {
        "@type": "Plumber",
        "name": "Joe's Plumbing",
        "telephone": "+1-609-555-0100",
        "address": "123 Main St, Princeton, NJ",
        "openingHours": "Mo-Su 00:00-23:59",
        "geo": {"latitude": 40.34, "longitude": -74.65}
      }
    ]
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.PASS


def test_unresolved_id_refs_do_not_count_as_present(make_ctx: MakeCtx) -> None:
    html = """
    <script type="application/ld+json">
    {
      "@type": "LocalBusiness",
      "name": "Ghost Plumbing",
      "telephone": "+1-609-555-0100",
      "address": {"@id": "https://example.com/#missing-address"},
      "geo": {"@id": "https://example.com/#missing-geo"},
      "openingHoursSpecification": [{"@id": "https://example.com/#missing-hours"}]
    }
    </script>
    """
    ctx = make_ctx(html)
    result = JsonLdLocalBusinessCheck().run(ctx)
    assert result.status is Status.WARN
    assert "address" in result.evidence
    assert "geo" in result.evidence
    assert "openingHours" in result.evidence


def test_is_local_business_type_normalizes_uri_and_prefixes() -> None:
    assert _is_local_business_type("https://schema.org/LocalBusiness")
    assert _is_local_business_type("http://schema.org/DentalClinic")
    assert _is_local_business_type("schema:BarberShop")
    assert _is_local_business_type(["Organization", "https://schema.org/MedicalClinic"])
    assert not _is_local_business_type("https://schema.org/Organization")
    assert not _is_local_business_type(123)


def test_flatten_nodes_extracts_nested_properties() -> None:
    data = {
        "@type": "Organization",
        "subOrganization": {"@type": "Dentist", "name": "Sub"},
        "department": [{"@type": "AutoRepair", "name": "Dept"}],
        "makesOffer": {
            "@type": "Offer",
            "offeredBy": {"@type": "Plumber", "name": "OfferBiz"},
        },
    }
    types = [n.get("@type") for n in _flatten_nodes(data)]
    assert "Organization" in types
    assert "Dentist" in types
    assert "AutoRepair" in types
    assert "Plumber" in types
