"""Unit tests for deterministic clinical calculators and expanded pharmacological DDI engine."""

from __future__ import annotations

from medai.p07_medicine.clinical_calculators import (
    calc_anion_gap,
    calc_bmi_and_bsa,
    calc_cha2ds2_vasc,
    calc_cockcroft_gault_crcl,
    calc_corrected_calcium,
    calc_curb65,
    calc_eag_from_hba1c,
    calc_egfr_ckd_epi_2021,
    calc_has_bled,
    calc_map,
)
from medai.p07_medicine.interactions import ActiveMedicationEntry, check_reviewed_interactions
from medai.p07_medicine.resolver import VersionedProductCatalog


def test_all_ten_deterministic_clinical_calculators() -> None:
    # 1. CKD-EPI 2021 eGFR (54yo male, Cr 1.3 mg/dL -> ~64 mL/min/1.73m2, G2)
    egfr = calc_egfr_ckd_epi_2021(serum_creatinine_mg_dl=1.3, age_years=54, sex="male")
    assert egfr.value is not None and 60.0 <= egfr.value <= 70.0
    assert egfr.category and "G2" in egfr.category
    assert egfr.missing_inputs == []

    # Missing inputs cleanly reported without guessing
    egfr_miss = calc_egfr_ckd_epi_2021(serum_creatinine_mg_dl=None, age_years=54, sex=None)
    assert egfr_miss.value is None
    assert "serum_creatinine_mg_dl" in egfr_miss.missing_inputs
    assert "biological_sex" in egfr_miss.missing_inputs

    # 2. Cockcroft-Gault CrCl
    crcl = calc_cockcroft_gault_crcl(serum_creatinine_mg_dl=1.2, age_years=65, weight_kg=70, sex="female")
    assert crcl.value is not None and 45.0 <= crcl.value <= 55.0

    # 3 & 4. BMI (WHO Asia-Pacific) & Mosteller BSA
    bmi, bsa = calc_bmi_and_bsa(weight_kg=78, height_cm=172)
    assert bmi.value == 26.4
    assert bmi.category and "Obese Class I" in bmi.category
    assert bsa.value is not None and 1.85 <= bsa.value <= 2.0

    # 5. ADAG HbA1c -> eAG
    eag = calc_eag_from_hba1c(hba1c_pct=7.8)
    assert eag.value == 177.2
    assert eag.unit == "mg/dL"

    # 6. MAP
    m = calc_map(systolic_mmhg=150, diastolic_mmhg=90)
    assert m.value == 110.0

    # 7. Anion Gap (albumin-corrected)
    ag = calc_anion_gap(sodium_meq_l=140, chloride_meq_l=102, bicarbonate_meq_l=20, albumin_g_dl=2.8)
    assert ag.value == 21.0
    assert ag.category and "high-anion-gap" in ag.category.lower()

    # 8. Corrected Calcium
    ca = calc_corrected_calcium(total_calcium_mg_dl=8.0, albumin_g_dl=2.5)
    assert ca.value == 9.2

    # 9. CHA2DS2-VASc & HAS-BLED & CURB-65
    chads = calc_cha2ds2_vasc(age_years=76, sex="female", hypertension=True, diabetes=True)
    assert chads.value == 5.0
    hasbled = calc_has_bled(uncontrolled_hypertension=True, abnormal_renal_function=True, age_years=72)
    assert hasbled.value == 3.0
    assert hasbled.category and "High" in hasbled.category
    curb = calc_curb65(confusion=True, bun_mg_dl=24, respiratory_rate=32, systolic_mmhg=85, age_years=70)
    assert curb.value == 5.0
    assert curb.category and "High" in curb.category


def test_expanded_ddi_matrix_catches_critical_clinical_combinations() -> None:
    cat = VersionedProductCatalog()

    # 1. Triple Whammy AKI: Enalapril + Furosemide + Ibuprofen
    triple = check_reviewed_interactions(
        cat,
        [
            ActiveMedicationEntry(statement_id="m1", brand_or_name="Envas 5", ingredient_inns=["Enalapril"]),
            ActiveMedicationEntry(statement_id="m2", brand_or_name="Lasix 40", ingredient_inns=["Furosemide"]),
            ActiveMedicationEntry(statement_id="m3", brand_or_name="Brufen 400", ingredient_inns=["Ibuprofen"]),
        ],
    )
    assert any("Triple Whammy AKI" in f.summary for f in triple)

    # 2. Contraindicated Nitrate + PDE5 inhibitor
    nitrate_pde5 = check_reviewed_interactions(
        cat,
        [
            ActiveMedicationEntry(statement_id="m1", brand_or_name="Sorbitrate", ingredient_inns=["Isosorbide Dinitrate"]),
            ActiveMedicationEntry(statement_id="m2", brand_or_name="Viagra 50", ingredient_inns=["Sildenafil"]),
        ],
    )
    assert any("Contraindicated: Nitrate + PDE5" in f.summary for f in nitrate_pde5)

    # 3. Clopidogrel + Omeprazole CYP2C19 inhibition
    clop_ppi = check_reviewed_interactions(
        cat,
        [
            ActiveMedicationEntry(statement_id="m1", brand_or_name="Clopilet 75", ingredient_inns=["Clopidogrel"]),
            ActiveMedicationEntry(statement_id="m2", brand_or_name="Omez 20", ingredient_inns=["Omeprazole"]),
        ],
    )
    assert any("CYP2C19" in f.summary for f in clop_ppi)

    # 4. Dual QT prolongation + Serotonin syndrome + Levothyroxine chelation
    combo = check_reviewed_interactions(
        cat,
        [
            ActiveMedicationEntry(statement_id="m1", brand_or_name="Cordarone", ingredient_inns=["Amiodarone"]),
            ActiveMedicationEntry(statement_id="m2", brand_or_name="Azithral 500", ingredient_inns=["Azithromycin"]),
            ActiveMedicationEntry(statement_id="m3", brand_or_name="Nexito 10", ingredient_inns=["Escitalopram"]),
            ActiveMedicationEntry(statement_id="m4", brand_or_name="Ultracet", ingredient_inns=["Tramadol"]),
            ActiveMedicationEntry(statement_id="m5", brand_or_name="Thyronorm 50", ingredient_inns=["Levothyroxine"]),
            ActiveMedicationEntry(statement_id="m6", brand_or_name="Shelcal 500", ingredient_inns=["Calcium Carbonate"]),
        ],
    )
    summaries = " ".join(f.summary for f in combo)
    assert "Torsades de Pointes" in summaries
    assert "serotonin syndrome" in summaries.lower()
    assert "chelation" in summaries.lower()
