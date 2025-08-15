"""P07-05 to P07-09: Multi-Signal Brand->Generic Resolver, Formulation Parser & Immutable Versioning."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from medai.p07_medicine.indian_catalog_seed import build_expanded_indian_catalog
from medai.u1_data.golden_dataset import build_product_catalog_seed
from medai.u1_data.medication_events import (
    ActiveIngredientSpec,
    ProductFormulation,
    ProductProvenance,
    QuantityMeasure,
)


class VersionedProductRecord(BaseModel):
    """Immutable snapshot of a product formulation tied to a specific label revision & version."""

    catalog_id: str
    version: int = Field(ge=1)
    barcode_gtin: str | None = None
    formulation: ProductFormulation
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProductLookupQuery(BaseModel):
    raw_name: str
    barcode_gtin: str | None = None
    manufacturer: str | None = None
    strength_text: str | None = None
    dosage_form: str | None = None
    country: str = "IN"


class ResolutionResult(BaseModel):
    status: Literal["resolved", "ambiguous", "unresolved"]
    matched_record: VersionedProductRecord | None = None
    candidates: list[VersionedProductRecord] = Field(default_factory=list)
    match_method: str | None = None
    requires_human_review: bool = False
    reason: str = ""


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def parse_concentration_and_pack(
    composition_text: str,
    pack_text: str | None = None,
) -> tuple[list[tuple[str, float, str, float, str]], QuantityMeasure | None]:
    """Parse active ingredient concentrations separately from bottle/strip pack volume.

    Example:
        composition_text="Dextromethorphan 10 mg/5 mL + Chlorpheniramine 2 mg/5 mL"
        pack_text="100 mL bottle"
    Returns:
        ingredients: [("Dextromethorphan", 10.0, "mg", 5.0, "mL"), ...]
        pack_size: QuantityMeasure(value=100.0, unit="mL")
    """
    ingredients: list[tuple[str, float, str, float, str]] = []
    # Match patterns like "Enalapril 5 mg" or "Dextromethorphan 10 mg/5 mL"
    pattern = re.compile(
        r"([A-Za-z][A-Za-z\s\-]{2,40}?)\s+(\d+(?:\.\d+)?)\s*(mg|mcg|g|IU|mL)(?:\s*/\s*(\d+(?:\.\d+)?)\s*(mL|tablet|capsule|puff))?",
        re.IGNORECASE,
    )
    for m in pattern.finditer(composition_text):
        inn = m.group(1).strip(" +-,")
        num_val = float(m.group(2))
        num_unit = m.group(3)
        den_val = float(m.group(4)) if m.group(4) else 1.0
        den_unit = m.group(5) or "tablet"
        ingredients.append((inn, num_val, num_unit, den_val, den_unit))

    pack_size: QuantityMeasure | None = None
    if pack_text:
        pm = re.search(r"(\d+(?:\.\d+)?)\s*(mL|L|tablet|tablets|tab|capsule|capsules|cap|sachet)", pack_text, re.IGNORECASE)
        if pm:
            unit_raw = pm.group(2).lower()
            unit_map = {"tab": "tablet", "tablets": "tablet", "cap": "capsule", "capsules": "capsule", "ml": "mL", "l": "L"}
            pack_size = QuantityMeasure(value=float(pm.group(1)), unit=unit_map.get(unit_raw, unit_raw))
    return ingredients, pack_size


class VersionedProductCatalog:
    """In-memory / Postgres-mappable versioned medicine catalogue supporting Indian brands & FDCs."""

    def __init__(self) -> None:
        self._versions: dict[str, list[VersionedProductRecord]] = {}
        self._gtin_index: dict[str, tuple[str, int]] = {}
        self._seed_default_indian_catalog()

    def _seed_default_indian_catalog(self) -> None:
        now = datetime(2026, 3, 5, tzinfo=timezone.utc)
        gtin_map = {
            "CAT-IN-EXAMPLE-SYRUP": "8901234567890",
            "CAT-IN-ENVAS-5": "8901111000005",
            "CAT-IN-DOLO-650": "8901111000650",
        }
        for form in build_product_catalog_seed():
            self.add_product_version(form, barcode_gtin=gtin_map.get(form.catalog_id))

        # Add Indian brand equivalents and sibling strength variants (critical for P07 exit check!)
        extra_products = [
            # Equivalent brand to Envas 5 -> both resolve to Enalapril 5 mg (RxCUI 3827, ATC C09AA02)
            ProductFormulation(
                catalog_id="CAT-IN-ENAM-5",
                brand_name="Enam 5",
                manufacturer="Dr. Reddy's Laboratories",
                dosage_form="tablet",
                route="oral",
                release_mechanism="immediate",
                pack_size=QuantityMeasure(value=15, unit="tablet"),
                active_ingredients=[
                    ActiveIngredientSpec(
                        inn="Enalapril",
                        rxcui="3827",
                        atc_code="C09AA02",
                        numerator=QuantityMeasure(value=5, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="tablet"),
                    )
                ],
                excipients=["lactose", "starch"],
                provenance=ProductProvenance(
                    source_name="CDSCO / RxNorm Seed",
                    source_url="https://rxnav.nlm.nih.gov/REST/rxcui/3827/properties.json",
                    label_revision="2025-11",
                    retrieved_at=now,
                ),
            ),
            # Sibling strength variant for Envas (10 mg vs 5 mg)
            ProductFormulation(
                catalog_id="CAT-IN-ENVAS-10",
                brand_name="Envas 10",
                manufacturer="Cadila Pharmaceuticals",
                dosage_form="tablet",
                route="oral",
                release_mechanism="immediate",
                pack_size=QuantityMeasure(value=15, unit="tablet"),
                active_ingredients=[
                    ActiveIngredientSpec(
                        inn="Enalapril",
                        rxcui="3827",
                        atc_code="C09AA02",
                        numerator=QuantityMeasure(value=10, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="tablet"),
                    )
                ],
                provenance=ProductProvenance(
                    source_name="CDSCO / RxNorm Seed",
                    label_revision="2025-10",
                    retrieved_at=now,
                ),
            ),
            # Sibling strength variant for Glycomet-GP (GP 2 vs GP 1 -> triggers ambiguity on bare "Glycomet-GP")
            ProductFormulation(
                catalog_id="CAT-IN-GLYCOMET-GP2",
                brand_name="Glycomet-GP 2",
                manufacturer="USV Pvt Ltd",
                dosage_form="tablet",
                route="oral",
                release_mechanism="sustained_release",
                pack_size=QuantityMeasure(value=15, unit="tablet"),
                active_ingredients=[
                    ActiveIngredientSpec(
                        inn="Glimepiride",
                        rxcui="25789",
                        atc_code="A10BB12",
                        numerator=QuantityMeasure(value=2, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="tablet"),
                    ),
                    ActiveIngredientSpec(
                        inn="Metformin",
                        rxcui="6809",
                        atc_code="A10BA02",
                        numerator=QuantityMeasure(value=500, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="tablet"),
                    ),
                ],
                provenance=ProductProvenance(
                    source_name="CDSCO / RxNorm Seed",
                    label_revision="2025-09",
                    retrieved_at=now,
                ),
            ),
            # Equivalent brand to Dolo-650 -> Calpol 650 (both Paracetamol 650 mg, RxCUI 161)
            ProductFormulation(
                catalog_id="CAT-IN-CALPOL-650",
                brand_name="Calpol 650",
                manufacturer="GlaxoSmithKline India",
                dosage_form="tablet",
                route="oral",
                release_mechanism="immediate",
                pack_size=QuantityMeasure(value=15, unit="tablet"),
                active_ingredients=[
                    ActiveIngredientSpec(
                        inn="Paracetamol",
                        rxcui="161",
                        atc_code="N02BE01",
                        numerator=QuantityMeasure(value=650, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="tablet"),
                    )
                ],
                provenance=ProductProvenance(
                    source_name="CDSCO / RxNorm Seed",
                    label_revision="2025-08",
                    retrieved_at=now,
                ),
            ),
            # Pan-D (Pantoprazole 40mg + Domperidone 30mg SR)
            ProductFormulation(
                catalog_id="CAT-IN-PAN-D",
                brand_name="Pan-D",
                manufacturer="Alkem Laboratories",
                dosage_form="capsule",
                route="oral",
                release_mechanism="sustained_release",
                pack_size=QuantityMeasure(value=15, unit="capsule"),
                active_ingredients=[
                    ActiveIngredientSpec(
                        inn="Pantoprazole",
                        rxcui="40790",
                        atc_code="A02BC02",
                        numerator=QuantityMeasure(value=40, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="capsule"),
                    ),
                    ActiveIngredientSpec(
                        inn="Domperidone",
                        rxcui="3626",
                        atc_code="A03FA03",
                        numerator=QuantityMeasure(value=30, unit="mg"),
                        denominator=QuantityMeasure(value=1, unit="capsule"),
                    ),
                ],
                provenance=ProductProvenance(
                    source_name="CDSCO / RxNorm Seed",
                    label_revision="2025-07",
                    retrieved_at=now,
                ),
            ),
        ]
        for prod in extra_products:
            self.add_product_version(prod)
        for prod in build_expanded_indian_catalog():
            self.add_product_version(prod)
        from medai.p07_medicine.national_catalog import load_national_catalog_into

        load_national_catalog_into(self)

    def add_product_version(
        self,
        formulation: ProductFormulation,
        barcode_gtin: str | None = None,
    ) -> VersionedProductRecord:
        """Append a new immutable version without mutating any historical formulation version."""
        history = self._versions.setdefault(formulation.catalog_id, [])
        next_ver = len(history) + 1
        rec = VersionedProductRecord(
            catalog_id=formulation.catalog_id,
            version=next_ver,
            barcode_gtin=barcode_gtin,
            formulation=formulation,
        )
        history.append(rec)
        if barcode_gtin:
            self._gtin_index[barcode_gtin.strip()] = (formulation.catalog_id, next_ver)
        return rec

    def get_version(self, catalog_id: str, version: int | None = None) -> VersionedProductRecord | None:
        history = self._versions.get(catalog_id)
        if not history:
            return None
        if version is None:
            return history[-1]
        for rec in history:
            if rec.version == version:
                return rec
        return None

    def latest_records(self, country: str = "IN") -> list[VersionedProductRecord]:
        return [
            hist[-1]
            for hist in self._versions.values()
            if hist and hist[-1].formulation.country.upper() == country.upper()
        ]

    def resolve(self, query: ProductLookupQuery) -> ResolutionResult:
        """Resolve a barcode, brand, strength, manufacturer & form with strict ambiguity protection."""
        # 1. Barcode GTIN exact match
        if query.barcode_gtin and query.barcode_gtin.strip() in self._gtin_index:
            cid, ver = self._gtin_index[query.barcode_gtin.strip()]
            rec = self.get_version(cid, ver)
            if rec:
                return ResolutionResult(
                    status="resolved",
                    matched_record=rec,
                    candidates=[rec],
                    match_method="barcode_gtin",
                    requires_human_review=False,
                    reason="Exact GTIN barcode match",
                )

        q_norm = _norm(query.raw_name)
        q_clean = re.sub(r"\b(tab|tablet|tablets|cap|capsule|syrup|strip|bottle)\b", "", q_norm).strip()
        q_with_strength = _norm(f"{q_clean} {query.strength_text or ''}")
        records = self.latest_records(country=query.country)

        # 2. Exact normalized brand match (including strength if supplied)
        exact = [
            r
            for r in records
            if _norm(r.formulation.brand_name) in {q_norm, q_clean, q_with_strength}
        ]
        if len(exact) == 1:
            return ResolutionResult(
                status="resolved",
                matched_record=exact[0],
                candidates=exact,
                match_method="exact_brand",
                requires_human_review=False,
                reason="Exact normalized brand match",
            )

        # 3. Prefix / variant family match (e.g., "Glycomet-GP" matching GP 1 and GP 2 -> AMBIGUOUS!)
        family_matches = [
            r
            for r in records
            if q_clean and (
                _norm(r.formulation.brand_name).startswith(q_clean + " ")
                or q_clean == _norm(r.formulation.brand_name)
            )
        ]
        if query.manufacturer:
            mfr_filtered = [
                r
                for r in family_matches
                if r.formulation.manufacturer and _norm(query.manufacturer) in _norm(r.formulation.manufacturer)
            ]
            if mfr_filtered:
                family_matches = mfr_filtered
        if query.dosage_form:
            form_filtered = [
                r
                for r in family_matches
                if _norm(query.dosage_form) in _norm(r.formulation.dosage_form)
            ]
            if form_filtered:
                family_matches = form_filtered

        if len(family_matches) == 1:
            return ResolutionResult(
                status="resolved",
                matched_record=family_matches[0],
                candidates=family_matches,
                match_method="brand_family_unique",
                requires_human_review=False,
                reason="Unique variant match within market",
            )
        if len(family_matches) > 1:
            return ResolutionResult(
                status="ambiguous",
                matched_record=None,
                candidates=family_matches,
                match_method="brand_family_collision",
                requires_human_review=True,
                reason=(
                    f"Multiple variants match '{query.raw_name}': "
                    + ", ".join(r.formulation.brand_name for r in family_matches)
                    + ". Request pack label photo or explicit strength confirmation."
                ),
            )

        # 4. Generic INN match or high-similarity fuzzy brand match
        scored: list[tuple[float, VersionedProductRecord]] = []
        for r in records:
            brand_sim = SequenceMatcher(None, q_clean, _norm(r.formulation.brand_name)).ratio()
            inn_hit = any(_norm(ing.inn) == q_clean for ing in r.formulation.active_ingredients)
            score = 0.90 if inn_hit else brand_sim
            if score >= 0.78:
                scored.append((score, r))

        scored.sort(key=lambda x: x[0], reverse=True)
        if len(scored) == 1 and scored[0][0] >= 0.86:
            return ResolutionResult(
                status="resolved",
                matched_record=scored[0][1],
                candidates=[scored[0][1]],
                match_method="fuzzy_brand",
                requires_human_review=False,
                reason=f"High-confidence fuzzy match ({scored[0][0]:.2f})",
            )
        if scored:
            top_cands = [r for _, r in scored[:4]]
            return ResolutionResult(
                status="ambiguous",
                matched_record=None,
                candidates=top_cands,
                match_method="fuzzy_or_generic_multiple",
                requires_human_review=True,
                reason="Multiple candidate formulations matched; human confirmation required.",
            )

        return ResolutionResult(
            status="unresolved",
            matched_record=None,
            candidates=[],
            match_method=None,
            requires_human_review=True,
            reason=f"No catalog entry matched '{query.raw_name}' in market {query.country}.",
        )
