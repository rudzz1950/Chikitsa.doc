"""Expanded Indian Medicine Product Catalog Seed (45+ Indian Brands, FDCs, Jan Aushadhi & High-Risk Drugs).

Separates active ingredient concentrations (numerator/denominator) from pack/bottle volume and
preserves WHO ATC drug classes, RxCUI identifiers, release mechanisms, and source provenance.
"""

from __future__ import annotations

from datetime import datetime, timezone

from medai.u1_data.medication_events import (
    ActiveIngredientSpec,
    ProductFormulation,
    ProductProvenance,
    QuantityMeasure,
)

_SEED_TIME = datetime(2026, 3, 5, 0, 0, tzinfo=timezone.utc)


def _ing(
    inn: str,
    rxcui: str,
    atc: str,
    val: float,
    unit: str = "mg",
    den_val: float = 1.0,
    den_unit: str = "tablet",
) -> ActiveIngredientSpec:
    return ActiveIngredientSpec(
        inn=inn,
        rxcui=rxcui,
        atc_code=atc,
        numerator=QuantityMeasure(value=val, unit=unit),
        denominator=QuantityMeasure(value=den_val, unit=den_unit),
    )


def _prod(
    cid: str,
    brand: str,
    mfr: str,
    form: str,
    ings: list[ActiveIngredientSpec],
    *,
    pack_val: float = 15,
    pack_unit: str = "tablet",
    route: str = "oral",
    release: str = "immediate",
    source: str = "CDSCO / NLEM / Jan Aushadhi Curated Formulary",
    excipients: list[str] | None = None,
) -> ProductFormulation:
    return ProductFormulation(
        catalog_id=cid,
        country="IN",
        brand_name=brand,
        manufacturer=mfr,
        dosage_form=form,
        route=route,
        release_mechanism=release,
        pack_size=QuantityMeasure(value=pack_val, unit=pack_unit),
        active_ingredients=ings,
        excipients=excipients or [],
        provenance=ProductProvenance(
            source_name=source,
            source_url=f"https://rxnav.nlm.nih.gov/REST/rxcui/{ings[0].rxcui}/properties.json",
            label_revision="2026-01",
            retrieved_at=_SEED_TIME,
        ),
    )


def build_expanded_indian_catalog() -> list[ProductFormulation]:
    """Return 40+ realistic Indian brands, FDCs, Jan Aushadhi generics, inhalers, syrups & high-risk meds."""
    return [
        # --- Antihypertensives & Cardiovascular ---
        _prod("CAT-IN-TELMA-40", "Telma 40", "Glenmark Pharmaceuticals", "tablet", [_ing("Telmisartan", "73494", "C09CA07", 40)]),
        _prod(
            "CAT-IN-TELMA-AM", "Telma-AM", "Glenmark Pharmaceuticals", "tablet",
            [_ing("Telmisartan", "73494", "C09CA07", 40), _ing("Amlodipine", "17767", "C08CA01", 5)],
        ),
        _prod(
            "CAT-IN-TELMA-H", "Telma-H", "Glenmark Pharmaceuticals", "tablet",
            [_ing("Telmisartan", "73494", "C09CA07", 40), _ing("Hydrochlorothiazide", "5487", "C03AA03", 12.5)],
        ),
        _prod("CAT-IN-AMLONG-5", "Amlong 5", "Micro Labs Ltd", "tablet", [_ing("Amlodipine", "17767", "C08CA01", 5)]),
        _prod("CAT-IN-STAMLO-5", "Stamlo 5", "Dr. Reddy's Laboratories", "tablet", [_ing("Amlodipine", "17767", "C08CA01", 5)]),
        _prod("CAT-IN-METXL-25", "Met XL 25", "Ajanta Pharma", "tablet", [_ing("Metoprolol Succinate", "6918", "C07AB02", 25)], release="extended_release"),
        _prod("CAT-IN-METXL-50", "Met XL 50", "Ajanta Pharma", "tablet", [_ing("Metoprolol Succinate", "6918", "C07AB02", 50)], release="extended_release"),
        _prod("CAT-IN-ATORVA-10", "Atorva 10", "Zydus Healthcare", "tablet", [_ing("Atorvastatin", "83367", "C10AA05", 10)]),
        _prod("CAT-IN-ATORVA-20", "Atorva 20", "Zydus Healthcare", "tablet", [_ing("Atorvastatin", "83367", "C10AA05", 20)]),
        _prod("CAT-IN-ECOSPRIN-75", "Ecosprin 75", "USV Pvt Ltd", "tablet", [_ing("Aspirin", "1191", "B01AC06", 75)], pack_val=14, release="enteric_coated"),
        _prod(
            "CAT-IN-ECOSPRIN-AV75", "Ecosprin AV 75", "USV Pvt Ltd", "capsule",
            [_ing("Aspirin", "1191", "B01AC06", 75, den_unit="capsule"), _ing("Atorvastatin", "83367", "C10AA05", 10, den_unit="capsule")],
            pack_unit="capsule",
        ),
        _prod("CAT-IN-CLOPILET-75", "Clopilet 75", "Sun Pharma", "tablet", [_ing("Clopidogrel", "32968", "B01AC04", 75)]),
        _prod("CAT-IN-WARF-5", "Warf 5", "Cipla Ltd", "tablet", [_ing("Warfarin", "11289", "B01AA03", 5)], pack_val=30),
        _prod("CAT-IN-ELIQUIS-5", "Eliquis 5", "Pfizer India", "tablet", [_ing("Apixaban", "1364430", "B01AF02", 5)], pack_val=20),

        # --- Antidiabetics ---
        _prod("CAT-IN-GLYCOMET-500SR", "Glycomet 500 SR", "USV Pvt Ltd", "tablet", [_ing("Metformin", "6809", "A10BA02", 500)], pack_val=20, release="sustained_release"),
        _prod("CAT-IN-AMARYL-1", "Amaryl 1", "Sanofi India", "tablet", [_ing("Glimepiride", "25789", "A10BB12", 1)], pack_val=30),
        _prod("CAT-IN-AMARYL-2", "Amaryl 2", "Sanofi India", "tablet", [_ing("Glimepiride", "25789", "A10BB12", 2)], pack_val=30),
        _prod(
            "CAT-IN-JANUMET-50-500", "Janumet 50/500", "MSD India", "tablet",
            [_ing("Sitagliptin", "593411", "A10BH01", 50), _ing("Metformin", "6809", "A10BA02", 500)],
        ),
        _prod("CAT-IN-FORXIGA-10", "Forxiga 10", "AstraZeneca India", "tablet", [_ing("Dapagliflozin", "1488564", "A10BK01", 10)], pack_val=14),
        _prod(
            "CAT-IN-LANTUS-100", "Lantus SoloStar", "Sanofi India", "injection_pen",
            [_ing("Insulin Glargine", "274783", "A10AE04", 100, "IU", 1.0, "mL")],
            pack_val=3, pack_unit="mL", route="subcutaneous",
        ),

        # --- Analgesics, Antipyretics & NSAIDs ---
        _prod("CAT-IN-CROCIN-500", "Crocin Advance 500", "Haleon India", "tablet", [_ing("Paracetamol", "161", "N02BE01", 500)], pack_val=20),
        _prod("CAT-IN-JANAUSHADHI-PCM500", "Jan Aushadhi Paracetamol 500", "PMBJP Jan Aushadhi", "tablet", [_ing("Paracetamol", "161", "N02BE01", 500)], pack_val=10, source="PMBJP Jan Aushadhi Kendra"),
        _prod(
            "CAT-IN-ZERODOL-P", "Zerodol-P", "Ipca Laboratories", "tablet",
            [_ing("Aceclofenac", "140587", "M01AB16", 100), _ing("Paracetamol", "161", "N02BE01", 325)],
            pack_val=10,
        ),
        _prod(
            "CAT-IN-ZERODOL-SP", "Zerodol-SP", "Ipca Laboratories", "tablet",
            [
                _ing("Aceclofenac", "140587", "M01AB16", 100),
                _ing("Paracetamol", "161", "N02BE01", 325),
                _ing("Serratiopeptidase", "9664", "M09AB", 15),
            ],
            pack_val=10,
        ),
        _prod("CAT-IN-VOVERAN-SR100", "Voveran SR 100", "Novartis India", "tablet", [_ing("Diclofenac", "3355", "M01AB05", 100)], pack_val=15, release="sustained_release"),
        _prod("CAT-IN-BRUFEN-400", "Brufen 400", "Abbott India", "tablet", [_ing("Ibuprofen", "5640", "M01AE01", 400)]),

        # --- GI / Acid Reflux ---
        _prod("CAT-IN-PAN-40", "Pan 40", "Alkem Laboratories", "tablet", [_ing("Pantoprazole", "40790", "A02BC02", 40)], release="enteric_coated"),
        _prod("CAT-IN-OMEZ-20", "Omez 20", "Dr. Reddy's Laboratories", "capsule", [_ing("Omeprazole", "7646", "A02BC01", 20, den_unit="capsule")], pack_val=20, pack_unit="capsule"),
        _prod(
            "CAT-IN-OMEZ-D", "Omez-D", "Dr. Reddy's Laboratories", "capsule",
            [_ing("Omeprazole", "7646", "A02BC01", 20, den_unit="capsule"), _ing("Domperidone", "3626", "A03FA03", 10, den_unit="capsule")],
            pack_val=20, pack_unit="capsule",
        ),

        # --- Respiratory, Allergy & Steroids ---
        _prod(
            "CAT-IN-ASTHALIN-INH", "Asthalin Inhaler", "Cipla Ltd", "inhaler",
            [_ing("Salbutamol", "435", "R03AC02", 100, "mcg", 1.0, "puff")],
            pack_val=200, pack_unit="puff", route="inhalation",
        ),
        _prod(
            "CAT-IN-FORACORT-200", "Foracort 200 Inhaler", "Cipla Ltd", "inhaler",
            [_ing("Formoterol", "25255", "R03AK07", 6, "mcg", 1.0, "puff"), _ing("Budesonide", "19831", "R03AK07", 200, "mcg", 1.0, "puff")],
            pack_val=120, pack_unit="puff", route="inhalation",
        ),
        _prod(
            "CAT-IN-MONTAIR-LC", "Montair-LC", "Cipla Ltd", "tablet",
            [_ing("Montelukast", "88249", "R03DC03", 10), _ing("Levocetirizine", "352372", "R06AE09", 5)],
        ),
        _prod("CAT-IN-CETZINE-10", "Cetzine 10", "Dr. Reddy's Laboratories", "tablet", [_ing("Cetirizine", "20610", "R06AE07", 10)]),
        _prod("CAT-IN-ALLEGRA-120", "Allegra 120", "Sanofi India", "tablet", [_ing("Fexofenadine", "87636", "R06AX26", 120)], pack_val=10),
        _prod("CAT-IN-WYSOLONE-10", "Wysolone 10", "Pfizer India", "tablet", [_ing("Prednisolone", "8638", "H02AB06", 10)]),

        # --- Antibiotics (Penicillin Allergy & Stewardship) ---
        _prod(
            "CAT-IN-AUGMENTIN-625", "Augmentin 625 Duo", "GlaxoSmithKline India", "tablet",
            [_ing("Amoxicillin", "723", "J01CR02", 500), _ing("Clavulanic Acid", "48203", "J01CR02", 125)],
            pack_val=10,
        ),
        _prod("CAT-IN-MOX-500", "Mox 500", "Sun Pharma", "capsule", [_ing("Amoxicillin", "723", "J01CA04", 500, den_unit="capsule")], pack_val=15, pack_unit="capsule"),
        _prod("CAT-IN-AZITHRAL-500", "Azithral 500", "Alembic Pharma", "tablet", [_ing("Azithromycin", "18631", "J01FA10", 500)], pack_val=5),
        _prod("CAT-IN-TAXIMO-200", "Taxim-O 200", "Alkem Laboratories", "tablet", [_ing("Cefixime", "25033", "J01DD08", 200)], pack_val=10),
        _prod("CAT-IN-CIPLOX-500", "Ciplox 500", "Cipla Ltd", "tablet", [_ing("Ciprofloxacin", "2551", "J01MA02", 500)], pack_val=10),

        # --- Thyroid ---
        _prod("CAT-IN-THYRONORM-50", "Thyronorm 50", "Abbott India", "tablet", [_ing("Levothyroxine", "10582", "H03AA01", 50, "mcg")], pack_val=120),
        _prod("CAT-IN-ELTROXIN-50", "Eltroxin 50", "GlaxoSmithKline India", "tablet", [_ing("Levothyroxine", "10582", "H03AA01", 50, "mcg")], pack_val=120),
    ]
