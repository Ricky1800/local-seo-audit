"""LocalBusiness structured data (JSON-LD): the machine-readable NAP."""

from __future__ import annotations

import json
import re
from typing import Any

from local_seo_audit.checks.base import AuditContext, Check
from local_seo_audit.models import CheckResult, Severity, Status
from local_seo_audit.utils import normalize_phone

#: Common schema.org LocalBusiness subtypes, in addition to any type whose name
#: contains "Business" (which covers most of the rest, e.g. HomeAndConstructionBusiness).
KNOWN_LOCAL_BUSINESS_TYPES = {
    "LocalBusiness",
    "Restaurant",
    "FastFoodRestaurant",
    "CafeOrCoffeeShop",
    "IceCreamShop",
    "BarOrPub",
    "Bakery",
    "Brewery",
    "Winery",
    "Store",
    "BikeStore",
    "BookStore",
    "ClothingStore",
    "ConvenienceStore",
    "DepartmentStore",
    "ElectronicsStore",
    "FurnitureStore",
    "GardenStore",
    "GroceryStore",
    "HardwareStore",
    "HomeGoodsStore",
    "JewelryStore",
    "LiquorStore",
    "PawnShop",
    "PetStore",
    "ShoeStore",
    "SportingGoodsStore",
    "ToyStore",
    "WholesaleStore",
    "ProfessionalService",
    "FinancialService",
    "BankOrCreditUnion",
    "Plumber",
    "Electrician",
    "HVACBusiness",
    "Locksmith",
    "MovingCompany",
    "RoofingContractor",
    "GeneralContractor",
    "HousePainter",
    "Dentist",
    "DentalClinic",
    "MedicalClinic",
    "Physician",
    "Optician",
    "Pharmacy",
    "LegalService",
    "Attorney",
    "Notary",
    "AutoRepair",
    "AutoDealer",
    "AutoBodyShop",
    "AutoWash",
    "GasStation",
    "TireShop",
    "BeautySalon",
    "HairSalon",
    "BarberShop",
    "DaySpa",
    "NailSalon",
    "TattooParlor",
    "Florist",
    "ChildCare",
    "VeterinaryCare",
    "AnimalShelter",
    "RealEstateAgent",
    "RealEstateAgency",
    "InsuranceAgency",
    "EmploymentAgency",
    "TravelAgency",
    "AccountingService",
    "DryCleaningOrLaundry",
    "GymOrHealthClub",
    "Hotel",
    "Motel",
    "BedAndBreakfast",
    "Hostel",
    "Campground",
    "Resort",
    "SelfStorage",
    "LandscapingBusiness",
    "RecyclingCenter",
    "Library",
    "PostOffice",
}

#: Property keys that commonly wrap nested Organization / LocalBusiness / Offer
#: nodes in WordPress SEO plugins (Yoast, RankMath, AIOSEO, Schema Pro).
NESTED_NODE_KEYS: tuple[str, ...] = (
    "subOrganization",
    "department",
    "makesOffer",
    "offeredBy",
    "seller",
    "provider",
    "publisher",
    "mainEntity",
    "about",
    "itemOffered",
    "location",
    "branchOf",
    "parentOrganization",
)

#: Fields on a LocalBusiness node that may point to another node via ``{"@id": ...}``.
RESOLVABLE_FIELDS: tuple[str, ...] = (
    "address",
    "geo",
    "openingHoursSpecification",
)

REQUIRED_FIELDS = ("name", "address", "telephone", "openingHours", "geo")

_SCHEMA_PREFIX_RE = re.compile(r"^(?:https?://schema\.org/|schema:)", re.IGNORECASE)


def _normalize_schema_type(raw: str) -> str:
    return _SCHEMA_PREFIX_RE.sub("", raw.strip())


def _is_local_business_type(type_value: Any) -> bool:
    candidates = type_value if isinstance(type_value, list) else [type_value]
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        normalized = _normalize_schema_type(candidate)
        if normalized in KNOWN_LOCAL_BUSINESS_TYPES or "Business" in normalized:
            return True
    return False


def _is_id_ref(value: Any) -> bool:
    """Return True for a bare ``{"@id": "..."}`` cross-reference stub."""
    return (
        isinstance(value, dict)
        and set(value.keys()) == {"@id"}
        and isinstance(value["@id"], str)
        and bool(value["@id"].strip())
    )


def _flatten_nodes(data: Any) -> list[dict[str, Any]]:
    """Pull out JSON-LD nodes, following ``@graph``, top-level lists, and nested properties."""
    nodes: list[dict[str, Any]] = []
    if isinstance(data, list):
        for item in data:
            nodes.extend(_flatten_nodes(item))
    elif isinstance(data, dict):
        has_graph = "@graph" in data and isinstance(data["@graph"], list)
        if not has_graph or "@type" in data:
            nodes.append(data)
        if has_graph:
            nodes.extend(_flatten_nodes(data["@graph"]))
        for key in NESTED_NODE_KEYS:
            nested = data.get(key)
            if isinstance(nested, (dict, list)):
                nodes.extend(_flatten_nodes(nested))
    return nodes


def _merge_types(existing: Any, incoming: Any) -> Any:
    if existing is None:
        return incoming
    if incoming is None:
        return existing
    existing_list = existing if isinstance(existing, list) else [existing]
    incoming_list = incoming if isinstance(incoming, list) else [incoming]
    merged: list[Any] = []
    for item in [*existing_list, *incoming_list]:
        if item not in merged:
            merged.append(item)
    return merged[0] if len(merged) == 1 else merged


def _merge_nodes_by_id(
    nodes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Merge nodes sharing an ``@id`` across blocks and return ``(merged_nodes, by_id)``."""
    merged_nodes: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}

    for node in nodes:
        if _is_id_ref(node):
            continue
        raw_id = node.get("@id")
        node_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None
        if node_id is None:
            merged_nodes.append(dict(node))
            continue

        existing = by_id.get(node_id)
        if existing is None:
            copied = dict(node)
            by_id[node_id] = copied
            merged_nodes.append(copied)
            continue

        for key, value in node.items():
            if key == "@type":
                existing["@type"] = _merge_types(existing.get("@type"), value)
            elif (
                key not in existing
                or existing[key] in (None, "", [])
                or (_is_id_ref(existing[key]) and not _is_id_ref(value))
            ):
                existing[key] = value

    return merged_nodes, by_id


def _resolve_value(
    value: Any,
    by_id: dict[str, dict[str, Any]],
    seen_ids: frozenset[str] = frozenset(),
) -> Any:
    if isinstance(value, list):
        return [_resolve_value(item, by_id, seen_ids) for item in value]
    if _is_id_ref(value):
        ref_id = value["@id"].strip()
        if ref_id in by_id and ref_id not in seen_ids:
            target = by_id[ref_id]
            return _resolve_value(dict(target), by_id, seen_ids | {ref_id})
    return value


def _resolve_business_node(
    node: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    resolved = dict(node)
    raw_id = node.get("@id")
    initial_seen = (
        frozenset({raw_id.strip()}) if isinstance(raw_id, str) and raw_id.strip() else frozenset()
    )
    for field in RESOLVABLE_FIELDS:
        if field in resolved:
            resolved[field] = _resolve_value(resolved[field], by_id, initial_seen)
    return resolved


def _address_to_text(address: Any) -> str:
    if isinstance(address, str):
        return address
    if isinstance(address, list):
        for item in address:
            text = _address_to_text(item)
            if text:
                return text
        return ""
    if isinstance(address, dict):
        parts = [
            address.get("streetAddress"),
            address.get("addressLocality"),
            address.get("addressRegion"),
            address.get("postalCode"),
        ]
        return ", ".join(str(p) for p in parts if p)
    return ""


def _has_geo(node: dict[str, Any]) -> bool:
    geo = node.get("geo")
    candidates = geo if isinstance(geo, list) else [geo]
    for item in candidates:
        if (
            isinstance(item, dict)
            and item.get("latitude") not in (None, "")
            and item.get("longitude") not in (None, "")
        ):
            return True
    return False


def _has_opening_hours(node: dict[str, Any]) -> bool:
    if node.get("openingHours"):
        return True
    spec = node.get("openingHoursSpecification")
    if not spec:
        return False
    items = spec if isinstance(spec, list) else [spec]
    for item in items:
        if isinstance(item, str) and item.strip():
            return True
        if isinstance(item, dict) and not _is_id_ref(item):
            meaningful_keys = {k for k in item if k not in ("@id", "@type", "@context")}
            if meaningful_keys:
                return True
    return False


def _present_fields(node: dict[str, Any]) -> dict[str, bool]:
    return {
        "name": bool(node.get("name")),
        "address": bool(_address_to_text(node.get("address"))),
        "telephone": bool(node.get("telephone")),
        "openingHours": _has_opening_hours(node),
        "geo": _has_geo(node),
    }


def _normalize_for_match(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


class JsonLdLocalBusinessCheck(Check):
    id = "json_ld_local_business"
    title = "LocalBusiness structured data (JSON-LD)"
    weight = 12
    severity = Severity.HIGH

    def run(self, ctx: AuditContext) -> CheckResult:
        if not ctx.primary.ok:
            return self.skip("Skipped: homepage could not be fetched.")

        fix = (
            'Add a <script type="application/ld+json"> block describing the business as a '
            'LocalBusiness (or a specific subtype like "Plumber"), including name, address, '
            "telephone, openingHours, and geo coordinates. This is what lets Google show rich "
            "results (star ratings, hours, map pin) directly in search."
        )

        scripts = ctx.soup.find_all("script", attrs={"type": "application/ld+json"})
        if not scripts:
            return self.make(Status.FAIL, "No JSON-LD structured data found on the page.", fix)

        parse_errors = 0
        raw_nodes: list[dict[str, Any]] = []
        for script in scripts:
            raw = script.string or script.get_text()
            if not raw or not raw.strip():
                continue
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parse_errors += 1
                continue
            raw_nodes.extend(_flatten_nodes(parsed))

        candidate_nodes, by_id = _merge_nodes_by_id(raw_nodes)
        business_nodes = [
            _resolve_business_node(n, by_id)
            for n in candidate_nodes
            if _is_local_business_type(n.get("@type"))
        ]

        if not business_nodes:
            if parse_errors and not candidate_nodes:
                return self.make(
                    Status.FAIL,
                    f"Found {len(scripts)} JSON-LD block(s) but none were valid JSON.",
                    fix,
                )
            return self.make(
                Status.FAIL,
                f"Found {len(candidate_nodes)} JSON-LD node(s), but none declare a LocalBusiness "
                "(or subtype) @type.",
                fix,
            )

        node = max(business_nodes, key=lambda n: sum(_present_fields(n).values()))
        present = _present_fields(node)
        missing = [f for f in REQUIRED_FIELDS if not present[f]]

        nap_notes: list[str] = []
        nap_mismatch = False
        biz = ctx.business
        if biz.name and node.get("name"):
            match = _normalize_for_match(str(biz.name)) in _normalize_for_match(str(node["name"]))
            nap_notes.append("name matches" if match else "name does NOT match the provided NAP")
            nap_mismatch = nap_mismatch or not match
        if biz.phone and node.get("telephone"):
            match = normalize_phone(str(node["telephone"])) == normalize_phone(biz.phone)
            nap_notes.append("phone matches" if match else "phone does NOT match the provided NAP")
            nap_mismatch = nap_mismatch or not match
        if biz.address:
            addr_text = _address_to_text(node.get("address"))
            if addr_text:
                normalized_addr = _normalize_for_match(addr_text)
                normalized_given = _normalize_for_match(biz.address)
                match = normalized_given in normalized_addr or normalized_addr in normalized_given
                nap_notes.append("address matches" if match else "address does NOT match")
                nap_mismatch = nap_mismatch or not match

        type_value = node.get("@type")
        evidence_parts = [f"Found LocalBusiness JSON-LD (@type: {type_value})."]
        if missing:
            evidence_parts.append(f"Missing fields: {', '.join(missing)}.")
        else:
            evidence_parts.append("All of name/address/telephone/openingHours/geo are present.")
        if nap_notes:
            evidence_parts.append("NAP comparison: " + "; ".join(nap_notes) + ".")

        if not missing and not nap_mismatch:
            status = Status.PASS
        elif len(missing) >= 4:
            status = Status.FAIL
        else:
            status = Status.WARN

        return self.make(status, " ".join(evidence_parts), fix)
