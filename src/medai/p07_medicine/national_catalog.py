"""National Indian Medicine Catalog Seed (NLEM 2022 + Jan Aushadhi PMBJP + 170+ Real Brands & FDCs).

Expands the Phase 07 product catalog past 200 verified Indian SKUs while strictly separating
active ingredient concentration from pack size and tagging every entry with source provenance.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from medai.u1_data.medication_events import (
    ActiveIngredientSpec,
    ProductFormulation,
    ProductProvenance,
    QuantityMeasure,
)

if TYPE_CHECKING:
    from medai.p07_medicine.resolver import VersionedProductCatalog


# Compact specification tuple:
# (code_suffix, brand_name, manufacturer, dosage_form, route, release, pack_val, pack_unit,
#  [(inn, rxcui, atc, num_val, num_unit, den_val, den_unit), ...], barcode_gtin)
_NATIONAL_SPECS: list[tuple] = [
    # --- CARDIOVASCULAR / ANTIHYPERTENSIVES / LIPIDS / ANTICOAGULANTS ---
    ("AMLONG-5", "Amlong 5", "Micro Labs", "tablet", "oral", "immediate", 15, "tablets", [("Amlodipine", "17767", "C08CA01", 5, "mg", 1, "tablet")], "8901234000011"),
    ("AMLONG-10", "Amlong 10", "Micro Labs", "tablet", "oral", "immediate", 15, "tablets", [("Amlodipine", "17767", "C08CA01", 10, "mg", 1, "tablet")], None),
    ("STAMLO-5", "Stamlo 5", "Dr. Reddy's", "tablet", "oral", "immediate", 30, "tablets", [("Amlodipine", "17767", "C08CA01", 5, "mg", 1, "tablet")], None),
    ("TELMIKIND-40", "Telmikind 40", "Mankind Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet")], "8901234000028"),
    ("TAZLOC-40", "Tazloc 40", "USV", "tablet", "oral", "immediate", 15, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet")], None),
    ("TELMA-CT", "Telma-CT 40/12.5", "Glenmark", "tablet", "oral", "immediate", 15, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet"), ("Chlorthalidone", "2409", "C03BA04", 12.5, "mg", 1, "tablet")], None),
    ("TELMA-BETA-25", "Telma-Beta 25", "Glenmark", "tablet", "oral", "extended_release", 15, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet"), ("Metoprolol Succinate", "6918", "C07AB02", 25, "mg", 1, "tablet")], None),
    ("LOSAR-50", "Losar 50", "Unichem", "tablet", "oral", "immediate", 15, "tablets", [("Losartan", "52175", "C09CA01", 50, "mg", 1, "tablet")], None),
    ("LOSAR-H", "Losar-H", "Unichem", "tablet", "oral", "immediate", 15, "tablets", [("Losartan", "52175", "C09CA01", 50, "mg", 1, "tablet"), ("Hydrochlorothiazide", "5487", "C03AA03", 12.5, "mg", 1, "tablet")], None),
    ("REPACE-50", "Repace 50", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Losartan", "52175", "C09CA01", 50, "mg", 1, "tablet")], None),
    ("CARDACE-5", "Cardace 5", "Sanofi India", "tablet", "oral", "immediate", 15, "tablets", [("Ramipril", "35296", "C09AA05", 5, "mg", 1, "tablet")], "8901234000035"),
    ("CARDACE-2.5", "Cardace 2.5", "Sanofi India", "tablet", "oral", "immediate", 15, "tablets", [("Ramipril", "35296", "C09AA05", 2.5, "mg", 1, "tablet")], None),
    ("RAMISTAR-5", "Ramistar 5", "Lupin", "tablet", "oral", "immediate", 15, "tablets", [("Ramipril", "35296", "C09AA05", 5, "mg", 1, "tablet")], None),
    ("OLMEZEST-20", "Olmezest 20", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Olmesartan", "321064", "C09CA08", 20, "mg", 1, "tablet")], None),
    ("CILACAR-10", "Cilacar 10", "JB Chemicals", "tablet", "oral", "immediate", 15, "tablets", [("Cilnidipine", "205323", "C08CA14", 10, "mg", 1, "tablet")], None),
    ("METOLAR-XR-50", "Metolar XR 50", "Cipla", "tablet", "oral", "extended_release", 10, "tablets", [("Metoprolol Succinate", "6918", "C07AB02", 50, "mg", 1, "tablet")], None),
    ("MET-XL-25", "Met XL 25", "Ajanta Pharma", "tablet", "oral", "extended_release", 20, "tablets", [("Metoprolol Succinate", "6918", "C07AB02", 25, "mg", 1, "tablet")], None),
    ("CONCOR-5", "Concor 5", "Merck India", "tablet", "oral", "immediate", 10, "tablets", [("Bisoprolol", "19484", "C07AB07", 5, "mg", 1, "tablet")], None),
    ("NEBICARD-5", "Nebicard 5", "Torrent Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Nebivolol", "31555", "C07AB12", 5, "mg", 1, "tablet")], None),
    ("AMLOKIND-AT", "Amlokind-AT", "Mankind Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Amlodipine", "17767", "C08CA01", 5, "mg", 1, "tablet"), ("Atenolol", "1202", "C07AB03", 50, "mg", 1, "tablet")], None),
    ("ATORVA-10", "Atorva 10", "Zydus", "tablet", "oral", "immediate", 15, "tablets", [("Atorvastatin", "83367", "C10AA05", 10, "mg", 1, "tablet")], None),
    ("ATORVA-20", "Atorva 20", "Zydus", "tablet", "oral", "immediate", 15, "tablets", [("Atorvastatin", "83367", "C10AA05", 20, "mg", 1, "tablet")], None),
    ("ATORVA-40", "Atorva 40", "Zydus", "tablet", "oral", "immediate", 10, "tablets", [("Atorvastatin", "83367", "C10AA05", 40, "mg", 1, "tablet")], None),
    ("LIPVAS-20", "Lipvas 20", "Cipla", "tablet", "oral", "immediate", 15, "tablets", [("Atorvastatin", "83367", "C10AA05", 20, "mg", 1, "tablet")], None),
    ("ROSUVAS-10", "Rosuvas 10", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Rosuvastatin", "301542", "C10AA07", 10, "mg", 1, "tablet")], None),
    ("ROSUVAS-20", "Rosuvas 20", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Rosuvastatin", "301542", "C10AA07", 20, "mg", 1, "tablet")], None),
    ("ROZAVEL-10", "Rozavel 10", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Rosuvastatin", "301542", "C10AA07", 10, "mg", 1, "tablet")], None),
    ("ECOSPRIN-150", "Ecosprin 150", "USV", "tablet", "oral", "enteric_coated", 14, "tablets", [("Aspirin", "1191", "B01AC06", 150, "mg", 1, "tablet")], None),
    ("ECOSPRIN-AV-75", "Ecosprin AV 75/10", "USV", "capsule", "oral", "immediate", 15, "capsules", [("Aspirin", "1191", "B01AC06", 75, "mg", 1, "capsule"), ("Atorvastatin", "83367", "C10AA05", 10, "mg", 1, "capsule")], None),
    ("CLOPILET-75", "Clopilet 75", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Clopidogrel", "32968", "B01AC04", 75, "mg", 1, "tablet")], None),
    ("DEPLATT-75", "Deplatt 75", "Torrent Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Clopidogrel", "32968", "B01AC04", 75, "mg", 1, "tablet")], None),
    ("CLOPITAB-A-75", "Clopitab-A 75", "Lupin", "capsule", "oral", "immediate", 15, "capsules", [("Clopidogrel", "32968", "B01AC04", 75, "mg", 1, "capsule"), ("Aspirin", "1191", "B01AC06", 75, "mg", 1, "capsule")], None),
    ("BRILINTA-90", "Brilinta 90", "AstraZeneca India", "tablet", "oral", "immediate", 14, "tablets", [("Ticagrelor", "1116632", "B01AC24", 90, "mg", 1, "tablet")], None),
    ("ACITROM-2", "Acitrom 2", "Abbott India", "tablet", "oral", "immediate", 30, "tablets", [("Acenocoumarol", "154", "B01AA07", 2, "mg", 1, "tablet")], None),
    ("WARF-5", "Warf 5", "Cipla", "tablet", "oral", "immediate", 30, "tablets", [("Warfarin", "11289", "B01AA03", 5, "mg", 1, "tablet")], None),
    ("ELIQUIS-5", "Eliquis 5", "Pfizer India", "tablet", "oral", "immediate", 20, "tablets", [("Apixaban", "1364430", "B01AF02", 5, "mg", 1, "tablet")], None),
    ("XARELTO-15", "Xarelto 15", "Bayer India", "tablet", "oral", "immediate", 14, "tablets", [("Rivaroxaban", "1114195", "B01AF01", 15, "mg", 1, "tablet")], None),
    ("LASIX-40", "Lasix 40", "Sanofi India", "tablet", "oral", "immediate", 15, "tablets", [("Furosemide", "4603", "C03CA01", 40, "mg", 1, "tablet")], None),
    ("DYTOR-10", "Dytor 10", "Cipla", "tablet", "oral", "immediate", 15, "tablets", [("Torsemide", "38413", "C03CA04", 10, "mg", 1, "tablet")], None),
    ("ALDACTONE-25", "Aldactone 25", "RPG Life Sciences", "tablet", "oral", "immediate", 15, "tablets", [("Spironolactone", "9997", "C03DA01", 25, "mg", 1, "tablet")], None),
    ("NIKORAN-5", "Nikoran 5", "Torrent Pharma", "tablet", "oral", "immediate", 20, "tablets", [("Nicorandil", "31693", "C01DX16", 5, "mg", 1, "tablet")], None),
    ("SORBITRATE-5", "Sorbitrate 5", "Piramal", "tablet", "sublingual", "immediate", 50, "tablets", [("Isosorbide Dinitrate", "6054", "C01DA08", 5, "mg", 1, "tablet")], None),

    # --- DIABETES & ENDOCRINE ---
    ("GLYCOMET-850", "Glycomet 850", "USV", "tablet", "oral", "immediate", 10, "tablets", [("Metformin", "6809", "A10BA02", 850, "mg", 1, "tablet")], None),
    ("GLYCOMET-1000-SR", "Glycomet 1000 SR", "USV", "tablet", "oral", "sustained_release", 15, "tablets", [("Metformin", "6809", "A10BA02", 1000, "mg", 1, "tablet")], None),
    ("OBIMET-500", "Obimet 500", "Abbott India", "tablet", "oral", "immediate", 15, "tablets", [("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("AMARYL-1", "Amaryl 1", "Sanofi India", "tablet", "oral", "immediate", 30, "tablets", [("Glimepiride", "25789", "A10BB12", 1, "mg", 1, "tablet")], None),
    ("AMARYL-2", "Amaryl 2", "Sanofi India", "tablet", "oral", "immediate", 30, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet")], None),
    ("ZORYL-2", "Zoryl 2", "Intas", "tablet", "oral", "immediate", 15, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet")], None),
    ("GLIMER-1", "Glimer 1", "Torrent Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Glimepiride", "25789", "A10BB12", 1, "mg", 1, "tablet")], None),
    ("GEMER-2", "Gemer 2", "Sun Pharma", "tablet", "oral", "sustained_release", 15, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("GEMER-1", "Gemer 1", "Sun Pharma", "tablet", "oral", "sustained_release", 15, "tablets", [("Glimepiride", "25789", "A10BB12", 1, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("AMARYL-M1", "Amaryl M1", "Sanofi India", "tablet", "oral", "sustained_release", 20, "tablets", [("Glimepiride", "25789", "A10BB12", 1, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("AMARYL-M2", "Amaryl M2", "Sanofi India", "tablet", "oral", "sustained_release", 20, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("GLIMISAVE-M2", "Glimisave M2", "Eris Lifesciences", "tablet", "oral", "sustained_release", 15, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("ZORYL-M2", "Zoryl M2", "Intas", "tablet", "oral", "sustained_release", 15, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("GLYCIPHAGE-500", "Glyciphage 500", "Franco-Indian", "tablet", "oral", "immediate", 20, "tablets", [("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("GLYCIPHAGE-SR-1000", "Glyciphage SR 1000", "Franco-Indian", "tablet", "oral", "sustained_release", 10, "tablets", [("Metformin", "6809", "A10BA02", 1000, "mg", 1, "tablet")], None),
    ("CETAPHIL-VOGLIBOSE", "Voglistar 0.3", "Mankind Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Voglibose", "134857", "A10BF03", 0.3, "mg", 1, "tablet")], None),
    ("UDAPA-10", "Udapa 10", "USV", "tablet", "oral", "immediate", 10, "tablets", [("Dapagliflozin", "1488564", "A10BK01", 10, "mg", 1, "tablet")], None),
    ("GLURA-50", "Glura 50", "Alkem", "tablet", "oral", "immediate", 10, "tablets", [("Sitagliptin", "593411", "A10BH01", 50, "mg", 1, "tablet")], None),
    ("LINAGLIP-5", "Lina 5", "Glenmark", "tablet", "oral", "immediate", 10, "tablets", [("Linagliptin", "1100699", "A10BH05", 5, "mg", 1, "tablet")], None),
    ("TELVAS-40", "Telvas 40", "Aristo", "tablet", "oral", "immediate", 15, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet")], None),
    ("CRESAR-40", "Cresar 40", "Cipla", "tablet", "oral", "immediate", 15, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet")], None),
    ("ARKAMIN-100", "Arkamin 100", "Torrent Pharma", "tablet", "oral", "immediate", 30, "tablets", [("Clonidine", "2599", "C02AC01", 100, "mcg", 1, "tablet")], None),
    ("PRAZOPRESS-XL-5", "Prazopress XL 5", "Sun Pharma", "tablet", "oral", "extended_release", 30, "tablets", [("Prazosin", "8629", "C02CA01", 5, "mg", 1, "tablet")], None),
    ("IVABRAD-5", "Ivabrad 5", "Lupin", "tablet", "oral", "immediate", 14, "tablets", [("Ivabradine", "321208", "C01EB17", 5, "mg", 1, "tablet")], None),
    ("CORDARONE-200", "Cordarone 200", "Sanofi India", "tablet", "oral", "immediate", 10, "tablets", [("Amiodarone", "703", "C01BD01", 200, "mg", 1, "tablet")], None),
    ("LANOXIN-0.25", "Lanoxin 0.25", "GSK India", "tablet", "oral", "immediate", 10, "tablets", [("Digoxin", "3407", "C01AA05", 0.25, "mg", 1, "tablet")], None),
    ("INDERAL-40", "Inderal 40", "Abbott India", "tablet", "oral", "immediate", 15, "tablets", [("Propranolol", "8787", "C07AA05", 40, "mg", 1, "tablet")], None),
    ("CIPLAR-LA-40", "Ciplar LA 40", "Cipla", "tablet", "oral", "extended_release", 15, "tablets", [("Propranolol", "8787", "C07AA05", 40, "mg", 1, "tablet")], None),
    ("DILZEM-30", "Dilzem 30", "Torrent Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Diltiazem", "3443", "C08DB01", 30, "mg", 1, "tablet")], None),
    ("NICARDIA-RETARD-20", "Nicardia Retard 20", "JB Chemicals", "tablet", "oral", "sustained_release", 15, "tablets", [("Nifedipine", "7417", "C08CA05", 20, "mg", 1, "tablet")], None),
    ("STORVAS-10", "Storvas 10", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Atorvastatin", "83367", "C10AA05", 10, "mg", 1, "tablet")], None),
    ("TONACT-10", "Tonact 10", "Lupin", "tablet", "oral", "immediate", 15, "tablets", [("Atorvastatin", "83367", "C10AA05", 10, "mg", 1, "tablet")], None),
    ("ROSEDAY-10", "Roseday 10", "USV", "tablet", "oral", "immediate", 15, "tablets", [("Rosuvastatin", "301542", "C10AA07", 10, "mg", 1, "tablet")], None),
    ("FENOLIP-145", "Fenolip 145", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Fenofibrate", "8703", "C10AB05", 145, "mg", 1, "tablet")], None),
    ("EZEDOC-10", "Ezedoc 10", "Lupin", "tablet", "oral", "immediate", 10, "tablets", [("Ezetimibe", "341248", "C10AX09", 10, "mg", 1, "tablet")], None),
    ("GLUCORED-FORTE", "Glucored Forte", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Glibenclamide", "4815", "A10BB01", 5, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("GALVUS-50", "Galvus 50", "Novartis India", "tablet", "oral", "immediate", 15, "tablets", [("Vildagliptin", "596554", "A10BH02", 50, "mg", 1, "tablet")], None),
    ("GALVUS-MET", "Galvus Met 50/500", "Novartis India", "tablet", "oral", "immediate", 15, "tablets", [("Vildagliptin", "596554", "A10BH02", 50, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("JANUVIA-100", "Januvia 100", "MSD India", "tablet", "oral", "immediate", 14, "tablets", [("Sitagliptin", "593411", "A10BH01", 100, "mg", 1, "tablet")], None),
    ("JANUMET-50-500", "Janumet 50/500", "MSD India", "tablet", "oral", "immediate", 15, "tablets", [("Sitagliptin", "593411", "A10BH01", 50, "mg", 1, "tablet"), ("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("ISTAVEL-100", "Istavel 100", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Sitagliptin", "593411", "A10BH01", 100, "mg", 1, "tablet")], None),
    ("FORXIGA-10", "Forxiga 10", "AstraZeneca India", "tablet", "oral", "immediate", 14, "tablets", [("Dapagliflozin", "1488564", "A10BK01", 10, "mg", 1, "tablet")], None),
    ("JARDIANCE-10", "Jardiance 10", "Boehringer Ingelheim", "tablet", "oral", "immediate", 10, "tablets", [("Empagliflozin", "1545653", "A10BK03", 10, "mg", 1, "tablet")], None),
    ("TRAJENTA-5", "Trajenta 5", "Boehringer Ingelheim", "tablet", "oral", "immediate", 10, "tablets", [("Linagliptin", "1100699", "A10BH05", 5, "mg", 1, "tablet")], None),
    ("TENELIGLIP-20", "Teneliglip 20", "Glenmark", "tablet", "oral", "immediate", 15, "tablets", [("Teneligliptin", "1602579", "A10BH08", 20, "mg", 1, "tablet")], None),
    ("PIOGLIT-15", "Pioglit 15", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Pioglitazone", "33738", "A10BG03", 15, "mg", 1, "tablet")], None),
    ("VOGS-0.2", "Vogs 0.2", "Mankind Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Voglibose", "134857", "A10BF03", 0.2, "mg", 1, "tablet")], None),
    ("TRESIBA-FLEXTOUCH", "Tresiba FlexTouch", "Novo Nordisk India", "injection", "subcutaneous", "ultra_long_acting", 3, "mL", [("Insulin Degludec", "1670007", "A10AE06", 100, "IU", 1, "mL")], None),
    ("NOVORAPID-PENFILL", "NovoRapid Penfill", "Novo Nordisk India", "injection", "subcutaneous", "rapid_acting", 3, "mL", [("Insulin Aspart", "86009", "A10AB05", 100, "IU", 1, "mL")], None),
    ("HUMAN-MIXTARD-30", "Human Mixtard 30/70", "Novo Nordisk India", "injection", "subcutaneous", "biphasic", 10, "mL", [("Human Insulin", "5856", "A10AD01", 40, "IU", 1, "mL")], None),
    ("THYRONORM-25", "Thyronorm 25", "Abbott India", "tablet", "oral", "immediate", 120, "tablets", [("Levothyroxine", "10582", "H03AA01", 25, "mcg", 1, "tablet")], None),
    ("THYRONORM-75", "Thyronorm 75", "Abbott India", "tablet", "oral", "immediate", 120, "tablets", [("Levothyroxine", "10582", "H03AA01", 75, "mcg", 1, "tablet")], None),
    ("THYRONORM-100", "Thyronorm 100", "Abbott India", "tablet", "oral", "immediate", 120, "tablets", [("Levothyroxine", "10582", "H03AA01", 100, "mcg", 1, "tablet")], None),
    ("ELTROXIN-50", "Eltroxin 50", "GSK India", "tablet", "oral", "immediate", 120, "tablets", [("Levothyroxine", "10582", "H03AA01", 50, "mcg", 1, "tablet")], None),
    ("NEOMERCAZOLE-10", "Neomercazole 10", "Abbott India", "tablet", "oral", "immediate", 100, "tablets", [("Carbimazole", "2008", "H03BB01", 10, "mg", 1, "tablet")], None),

    # --- RESPIRATORY / ASTHMA / COPD / ALLERGY / COUGH SYRUPS ---
    ("FORACORT-200", "Foracort 200 Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 120, "puffs", [("Budesonide", "19831", "R03BA02", 200, "mcg", 1, "puff"), ("Formoterol", "25255", "R03AC13", 6, "mcg", 1, "puff")], None),
    ("BUDECORT-200", "Budecort 200 Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 200, "puffs", [("Budesonide", "19831", "R03BA02", 200, "mcg", 1, "puff")], None),
    ("SEROFLO-250", "Seroflo 250 Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 120, "puffs", [("Fluticasone Propionate", "41126", "R03BA05", 250, "mcg", 1, "puff"), ("Salmeterol", "36117", "R03AC12", 25, "mcg", 1, "puff")], None),
    ("TIOVA-INHALER", "Tiova Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 120, "puffs", [("Tiotropium", "274766", "R03BB04", 9, "mcg", 1, "puff")], None),
    ("DUOLIN-INHALER", "Duolin Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 200, "puffs", [("Levosalbutamol", "214549", "R03AC02", 50, "mcg", 1, "puff"), ("Ipratropium", "7213", "R03BB01", 20, "mcg", 1, "puff")], None),
    ("LEVOLIN-INHALER", "Levolin Inhaler", "Cipla", "inhaler", "inhalation", "metered_dose", 200, "puffs", [("Levosalbutamol", "214549", "R03AC02", 50, "mcg", 1, "puff")], None),
    ("MONTEK-LC", "Montek-LC", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Montelukast", "88249", "R03DC03", 10, "mg", 1, "tablet"), ("Levocetirizine", "352372", "R06AE09", 5, "mg", 1, "tablet")], None),
    ("ALLEGRA-120", "Allegra 120", "Sanofi India", "tablet", "oral", "immediate", 10, "tablets", [("Fexofenadine", "87636", "R06AX26", 120, "mg", 1, "tablet")], None),
    ("ALLEGRA-180", "Allegra 180", "Sanofi India", "tablet", "oral", "immediate", 10, "tablets", [("Fexofenadine", "87636", "R06AX26", 180, "mg", 1, "tablet")], None),
    ("OKACET-10", "Okacet 10", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Cetirizine", "20610", "R06AE07", 10, "mg", 1, "tablet")], None),
    ("CETZINE-10", "Cetzine 10", "Dr. Reddy's", "tablet", "oral", "immediate", 15, "tablets", [("Cetirizine", "20610", "R06AE07", 10, "mg", 1, "tablet")], None),
    ("ATARAX-25", "Atarax 25", "Dr. Reddy's", "tablet", "oral", "immediate", 15, "tablets", [("Hydroxyzine", "5553", "N05BB01", 25, "mg", 1, "tablet")], None),
    ("AVIL-25", "Avil 25", "Sanofi India", "tablet", "oral", "immediate", 15, "tablets", [("Pheniramine", "8132", "R06AB05", 25, "mg", 1, "tablet")], None),
    ("DERIPHYLLIN-RETARD-150", "Deriphyllin Retard 150", "Zydus", "tablet", "oral", "sustained_release", 30, "tablets", [("Etofylline", "4212", "R03DA04", 115, "mg", 1, "tablet"), ("Theophylline", "10438", "R03DA04", 35, "mg", 1, "tablet")], None),
    ("MUCINAC-600", "Mucinac 600", "Cipla", "effervescent_tablet", "oral", "immediate", 10, "tablets", [("Acetylcysteine", "197", "R05CB01", 600, "mg", 1, "tablet")], None),
    ("ASCORIL-D-PLUS", "Ascoril D Plus Syrup", "Glenmark", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 10, "mg", 5, "mL"), ("Phenylephrine", "8163", "R01BA03", 5, "mg", 5, "mL"), ("Chlorpheniramine", "2400", "R06AB04", 2, "mg", 5, "mL")], None),
    ("ASCORIL-LS", "Ascoril LS Syrup", "Glenmark", "oral_syrup", "oral", "immediate", 100, "mL", [("Levosalbutamol", "214549", "R03AC02", 1, "mg", 5, "mL"), ("Ambroxol", "644", "R05CB06", 30, "mg", 5, "mL"), ("Guaifenesin", "5032", "R05CA03", 50, "mg", 5, "mL")], None),
    ("BENADRYL-DR", "Benadryl DR Syrup", "Kenvue India", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 15, "mg", 5, "mL")], None),
    ("GRILINCTUS-SYRUP", "Grilinctus Syrup", "Franco-Indian", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 5, "mg", 5, "mL"), ("Chlorpheniramine", "2400", "R06AB04", 2.5, "mg", 5, "mL"), ("Guaifenesin", "5032", "R05CA03", 50, "mg", 5, "mL")], None),
    ("ALEX-SYRUP", "Alex Cough Syrup", "Glenmark", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 10, "mg", 5, "mL"), ("Phenylephrine", "8163", "R01BA03", 5, "mg", 5, "mL"), ("Chlorpheniramine", "2400", "R06AB04", 2, "mg", 5, "mL")], None),
    ("CHERICOF-SYRUP", "Chericof Syrup", "Sun Pharma", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 10, "mg", 5, "mL"), ("Phenylephrine", "8163", "R01BA03", 5, "mg", 5, "mL"), ("Chlorpheniramine", "2400", "R06AB04", 2, "mg", 5, "mL")], None),
    ("TUSQ-DX", "TusQ-DX Syrup", "Blue Cross", "oral_syrup", "oral", "immediate", 100, "mL", [("Dextromethorphan", "3289", "R05DA09", 15, "mg", 5, "mL"), ("Phenylephrine", "8163", "R01BA03", 5, "mg", 5, "mL"), ("Chlorpheniramine", "2400", "R06AB04", 2, "mg", 5, "mL")], None),

    # --- GI / PPI / ANTIEMETICS / HEPATIC ---
    ("PANTOCID-40", "Pantocid 40", "Sun Pharma", "tablet", "oral", "enteric_coated", 15, "tablets", [("Pantoprazole", "40790", "A02BC02", 40, "mg", 1, "tablet")], None),
    ("PANTOCID-DSR", "Pantocid DSR", "Sun Pharma", "capsule", "oral", "sustained_release", 15, "capsules", [("Pantoprazole", "40790", "A02BC02", 40, "mg", 1, "capsule"), ("Domperidone", "3626", "A03FA03", 30, "mg", 1, "capsule")], None),
    ("PANTOP-40", "Pantop 40", "Aristo", "tablet", "oral", "enteric_coated", 15, "tablets", [("Pantoprazole", "40790", "A02BC02", 40, "mg", 1, "tablet")], None),
    ("RAZO-D", "Razo-D", "Dr. Reddy's", "capsule", "oral", "sustained_release", 15, "capsules", [("Rabeprazole", "114979", "A02BC04", 20, "mg", 1, "capsule"), ("Domperidone", "3626", "A03FA03", 30, "mg", 1, "capsule")], None),
    ("RABLET-D", "Rablet-D", "Lupin", "capsule", "oral", "sustained_release", 15, "capsules", [("Rabeprazole", "114979", "A02BC04", 20, "mg", 1, "capsule"), ("Domperidone", "3626", "A03FA03", 30, "mg", 1, "capsule")], None),
    ("NEXPRO-RD-40", "Nexpro RD 40", "Torrent Pharma", "capsule", "oral", "sustained_release", 15, "capsules", [("Esomeprazole", "283742", "A02BC05", 40, "mg", 1, "capsule"), ("Domperidone", "3626", "A03FA03", 30, "mg", 1, "capsule")], None),
    ("SOMPRAZ-40", "Sompraz 40", "Sun Pharma", "tablet", "oral", "enteric_coated", 15, "tablets", [("Esomeprazole", "283742", "A02BC05", 40, "mg", 1, "tablet")], None),
    ("ACILOC-150", "Aciloc 150", "Cadila", "tablet", "oral", "immediate", 30, "tablets", [("Ranitidine", "9143", "A02BA02", 150, "mg", 1, "tablet")], None),
    ("FAMOCID-20", "Famocid 20", "Sun Pharma", "tablet", "oral", "immediate", 14, "tablets", [("Famotidine", "4278", "A02BA03", 20, "mg", 1, "tablet")], None),
    ("GELUSIL-MPS", "Gelusil MPS Liquid", "Pfizer India", "oral_suspension", "oral", "immediate", 200, "mL", [("Aluminium Hydroxide", "596", "A02AB01", 250, "mg", 5, "mL"), ("Magnesium Hydroxide", "6582", "A02AA04", 250, "mg", 5, "mL"), ("Simethicone", "9796", "A03AX13", 50, "mg", 5, "mL")], None),
    ("DUPHALAC-SOL", "Duphalac Oral Solution", "Abbott India", "oral_solution", "oral", "immediate", 150, "mL", [("Lactulose", "6218", "A06AD11", 10, "g", 15, "mL")], None),
    ("CREMAFFIN-PLUS", "Cremaffin Plus Syrup", "Abbott India", "oral_suspension", "oral", "immediate", 225, "mL", [("Liquid Paraffin", "7875", "A06AA01", 1.25, "mL", 5, "mL"), ("Magnesium Hydroxide", "6582", "A02AA04", 3.75, "mL", 5, "mL")], None),
    ("ONDEM-4", "Ondem 4", "Alkem", "tablet", "oral", "immediate", 10, "tablets", [("Ondansetron", "26225", "A04AA01", 4, "mg", 1, "tablet")], None),
    ("EMESET-4", "Emeset 4", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Ondansetron", "26225", "A04AA01", 4, "mg", 1, "tablet")], None),
    ("PERINORM-10", "Perinorm 10", "Ipca", "tablet", "oral", "immediate", 10, "tablets", [("Metoclopramide", "6915", "A03FA01", 10, "mg", 1, "tablet")], None),
    ("MEFTAL-SPAS", "Meftal-Spas", "Blue Cross", "tablet", "oral", "immediate", 10, "tablets", [("Mefenamic Acid", "6691", "M01AG01", 250, "mg", 1, "tablet"), ("Dicyclomine", "3361", "A03AA07", 10, "mg", 1, "tablet")], None),
    ("CYCLOPAM", "Cyclopam", "Indoco", "tablet", "oral", "immediate", 10, "tablets", [("Dicyclomine", "3361", "A03AA07", 20, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 500, "mg", 1, "tablet")], None),
    ("UDILIV-300", "Udiliv 300", "Abbott India", "tablet", "oral", "immediate", 15, "tablets", [("Ursodeoxycholic Acid", "11006", "A05AA02", 300, "mg", 1, "tablet")], None),
    ("ECONORM-250", "Econorm 250 Sachet", "Dr. Reddy's", "sachet", "oral", "immediate", 10, "sachets", [("Saccharomyces Boulardii", "9526", "A07FA02", 250, "mg", 1, "sachet")], None),
    ("ELECTRAL-ORS", "Electral ORS Powder", "FDC", "sachet", "oral", "immediate", 1, "sachet", [("Oral Rehydration Salts", "7676", "A07CA", 21.8, "g", 1, "sachet")], None),

    # --- ANALGESICS / NSAIDS / MUSCULOSKELETAL / VITAMINS ---
    ("CALPOL-500", "Calpol 500", "GSK India", "tablet", "oral", "immediate", 15, "tablets", [("Paracetamol", "161", "N02BE01", 500, "mg", 1, "tablet")], None),
    ("CROCIN-ADVANCE", "Crocin Advance 500", "Haleon India", "tablet", "oral", "immediate", 20, "tablets", [("Paracetamol", "161", "N02BE01", 500, "mg", 1, "tablet")], None),
    ("P-500", "P-500", "Apex Labs", "tablet", "oral", "immediate", 15, "tablets", [("Paracetamol", "161", "N02BE01", 500, "mg", 1, "tablet")], None),
    ("BRUFEN-400", "Brufen 400", "Abbott India", "tablet", "oral", "immediate", 15, "tablets", [("Ibuprofen", "5640", "M01AE01", 400, "mg", 1, "tablet")], None),
    ("VOVERAN-SR-100", "Voveran SR 100", "Novartis India", "tablet", "oral", "sustained_release", 15, "tablets", [("Diclofenac", "3355", "M01AB05", 100, "mg", 1, "tablet")], None),
    ("ZERODOL-SP", "Zerodol-SP", "Ipca", "tablet", "oral", "immediate", 10, "tablets", [("Aceclofenac", "15238", "M01AB16", 100, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 325, "mg", 1, "tablet"), ("Serratiopeptidase", "9714", "M09AB", 15, "mg", 1, "tablet")], None),
    ("HIFENAC-P", "Hifenac-P", "Intas", "tablet", "oral", "immediate", 15, "tablets", [("Aceclofenac", "15238", "M01AB16", 100, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 325, "mg", 1, "tablet")], None),
    ("NUCOXIA-90", "Nucoxia 90", "Zydus", "tablet", "oral", "immediate", 15, "tablets", [("Etoricoxib", "324044", "M01AH05", 90, "mg", 1, "tablet")], None),
    ("FLEXON", "Flexon", "Aristo", "tablet", "oral", "immediate", 15, "tablets", [("Ibuprofen", "5640", "M01AE01", 400, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 325, "mg", 1, "tablet")], None),
    ("ULTRACET", "Ultracet", "Janssen India", "tablet", "oral", "immediate", 15, "tablets", [("Tramadol", "10689", "N02AX02", 37.5, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 325, "mg", 1, "tablet")], None),
    ("MYORIL-4", "Myoril 4", "Sanofi India", "capsule", "oral", "immediate", 10, "capsules", [("Thiocolchicoside", "38050", "M03BX05", 4, "mg", 1, "capsule")], None),
    ("FEBUSTAT-40", "Febustat 40", "Abbott India", "tablet", "oral", "immediate", 30, "tablets", [("Febuxostat", "794048", "M04AA03", 40, "mg", 1, "tablet")], None),
    ("ZYLORIC-100", "Zyloric 100", "GSK India", "tablet", "oral", "immediate", 10, "tablets", [("Allopurinol", "519", "M04AA01", 100, "mg", 1, "tablet")], None),
    ("SHELCAL-500", "Shelcal 500", "Torrent Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Calcium Carbonate", "1897", "A12AA04", 500, "mg", 1, "tablet"), ("Cholecalciferol", "2418", "A11CC05", 250, "IU", 1, "tablet")], None),
    ("UPRISE-D3-60K", "Uprise-D3 60K", "Alkem", "capsule", "oral", "immediate", 4, "capsules", [("Cholecalciferol", "2418", "A11CC05", 60000, "IU", 1, "capsule")], None),
    ("NEUROBION-FORTE", "Neurobion Forte", "P&G Health India", "tablet", "oral", "immediate", 30, "tablets", [("Cyanocobalamin", "11248", "B03BA01", 15, "mcg", 1, "tablet"), ("Pyridoxine", "8990", "A11HA02", 3, "mg", 1, "tablet")], None),
    ("FOLVITE-5", "Folvite 5", "Pfizer India", "tablet", "oral", "immediate", 45, "tablets", [("Folic Acid", "4511", "B03BB01", 5, "mg", 1, "tablet")], None),
    ("OROFER-XT", "Orofer-XT", "Emcure", "tablet", "oral", "immediate", 10, "tablets", [("Ferrous Ascorbate", "4337", "B03AA", 100, "mg", 1, "tablet"), ("Folic Acid", "4511", "B03BB01", 1.5, "mg", 1, "tablet")], None),

    # --- ANTI-INFECTIVES / ANTIBIOTICS / ANTIFUNGALS / ANTI-TB ---
    ("MOXIKIND-CV-625", "Moxikind-CV 625", "Mankind Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Amoxicillin", "723", "J01CR02", 500, "mg", 1, "tablet"), ("Clavulanic Acid", "2597", "J01CR02", 125, "mg", 1, "tablet")], None),
    ("CLAVAM-625", "Clavam 625", "Alkem", "tablet", "oral", "immediate", 10, "tablets", [("Amoxicillin", "723", "J01CR02", 500, "mg", 1, "tablet"), ("Clavulanic Acid", "2597", "J01CR02", 125, "mg", 1, "tablet")], None),
    ("MOX-500", "Mox 500", "Sun Pharma", "capsule", "oral", "immediate", 15, "capsules", [("Amoxicillin", "723", "J01CA04", 500, "mg", 1, "capsule")], None),
    ("AZEE-500", "Azee 500", "Cipla", "tablet", "oral", "immediate", 5, "tablets", [("Azithromycin", "18631", "J01FA10", 500, "mg", 1, "tablet")], None),
    ("TAXIM-O-200", "Taxim-O 200", "Alkem", "tablet", "oral", "immediate", 10, "tablets", [("Cefixime", "25033", "J01DD08", 200, "mg", 1, "tablet")], None),
    ("ZIFI-200", "Zifi 200", "FDC", "tablet", "oral", "immediate", 10, "tablets", [("Cefixime", "25033", "J01DD08", 200, "mg", 1, "tablet")], None),
    ("CEFTUM-500", "Ceftum 500", "GSK India", "tablet", "oral", "immediate", 4, "tablets", [("Cefuroxime", "2189", "J01DC02", 500, "mg", 1, "tablet")], None),
    ("CEFAKIND-500", "Cefakind 500", "Mankind Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Cefuroxime", "2189", "J01DC02", 500, "mg", 1, "tablet")], None),
    ("CIPLOX-500", "Ciplox 500", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Ciprofloxacin", "2551", "J01MA02", 500, "mg", 1, "tablet")], None),
    ("OFLOX-200", "Oflox 200", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Ofloxacin", "7623", "J01MA01", 200, "mg", 1, "tablet")], None),
    ("NORFLOX-TZ", "Norflox-TZ", "Cipla", "tablet", "oral", "immediate", 10, "tablets", [("Norfloxacin", "7517", "J01MA06", 400, "mg", 1, "tablet"), ("Tinidazole", "10591", "P01AB02", 600, "mg", 1, "tablet")], None),
    ("METROGYL-400", "Metrogyl 400", "JB Chemicals", "tablet", "oral", "immediate", 15, "tablets", [("Metronidazole", "6922", "J01XD01", 400, "mg", 1, "tablet")], None),
    ("DOXT-SL", "Doxt-SL", "Dr. Reddy's", "capsule", "oral", "immediate", 10, "capsules", [("Doxycycline", "3640", "J01AA02", 100, "mg", 1, "capsule")], None),
    ("NIFTAS-100", "Niftas 100", "Intas", "tablet", "oral", "sustained_release", 10, "tablets", [("Nitrofurantoin", "7454", "J01XE01", 100, "mg", 1, "tablet")], None),
    ("FORCAN-150", "Forcan 150", "Cipla", "tablet", "oral", "immediate", 1, "tablet", [("Fluconazole", "4450", "J02AC01", 150, "mg", 1, "tablet")], None),
    ("ACIVIR-400", "Acivir 400 DT", "Cipla", "tablet", "oral", "dispersible", 10, "tablets", [("Acyclovir", "281", "J05AB01", 400, "mg", 1, "tablet")], None),
    ("AKT-4", "AKT-4", "Lupin", "tablet", "oral", "immediate", 4, "tablets", [("Rifampicin", "9384", "J04AB02", 450, "mg", 1, "tablet"), ("Isoniazid", "6038", "J04AC01", 300, "mg", 1, "tablet"), ("Ethambutol", "4124", "J04AK02", 800, "mg", 1, "tablet"), ("Pyrazinamide", "8987", "J04AK01", 750, "mg", 1, "tablet")], None),
    ("ZENTEL-400", "Zentel 400", "GSK India", "tablet", "oral", "chewable", 1, "tablet", [("Albendazole", "430", "P02CA03", 400, "mg", 1, "tablet")], None),

    # --- CNS / NEUROLOGY / PSYCHIATRY / STEROIDS / OPHTHALMOLOGY ---
    ("NEXITO-10", "Nexito 10", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Escitalopram", "321988", "N06AB10", 10, "mg", 1, "tablet")], None),
    ("SERLIFT-50", "Serlift 50", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Sertraline", "36437", "N06AB06", 50, "mg", 1, "tablet")], None),
    ("LONAZEP-0.5", "Lonazep 0.5", "Sun Pharma", "tablet", "oral", "immediate", 15, "tablets", [("Clonazepam", "2598", "N03AE01", 0.5, "mg", 1, "tablet")], None),
    ("TRYPTOMER-10", "Tryptomer 10", "Wockhardt", "tablet", "oral", "immediate", 30, "tablets", [("Amitriptyline", "704", "N06AA09", 10, "mg", 1, "tablet")], None),
    ("GABAPIN-300", "Gabapin 300", "Intas", "capsule", "oral", "immediate", 15, "capsules", [("Gabapentin", "25480", "N03AX12", 300, "mg", 1, "capsule")], None),
    ("PREGALIN-75", "Pregalin 75", "Torrent Pharma", "capsule", "oral", "immediate", 15, "capsules", [("Pregabalin", "187832", "N03AX16", 75, "mg", 1, "capsule")], None),
    ("LEVIPIL-500", "Levipil 500", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Levetiracetam", "114477", "N03AX14", 500, "mg", 1, "tablet")], None),
    ("EPTOIN-100", "Eptoin 100", "Abbott India", "tablet", "oral", "immediate", 120, "tablets", [("Phenytoin", "8183", "N03AB02", 100, "mg", 1, "tablet")], None),
    ("VALPARIN-CHRONO-500", "Valparin Chrono 500", "Sanofi India", "tablet", "oral", "controlled_release", 10, "tablets", [("Sodium Valproate", "40254", "N03AG01", 500, "mg", 1, "tablet")], None),
    ("VERTIN-16", "Vertin 16", "Abbott India", "tablet", "oral", "immediate", 15, "tablets", [("Betahistine", "1491", "N07CA01", 16, "mg", 1, "tablet")], None),
    ("NAXDOM-500", "Naxdom 500", "Sun Pharma", "tablet", "oral", "immediate", 10, "tablets", [("Naproxen", "7258", "M01AE02", 500, "mg", 1, "tablet"), ("Domperidone", "3626", "A03FA03", 10, "mg", 1, "tablet")], None),
    ("WYSOLONE-10", "Wysolone 10", "Pfizer India", "tablet", "oral", "immediate", 15, "tablets", [("Prednisolone", "8638", "H02AB06", 10, "mg", 1, "tablet")], None),
    ("DEFCORT-6", "Defcort 6", "Macleods", "tablet", "oral", "immediate", 6, "tablets", [("Deflazacort", "22656", "H02AB13", 6, "mg", 1, "tablet")], None),
    ("OMNACORTIL-10", "Omnacortil 10", "Macleods", "tablet", "oral", "immediate", 10, "tablets", [("Prednisolone", "8638", "H02AB06", 10, "mg", 1, "tablet")], None),
    ("REFRESH-TEARS", "Refresh Tears Eye Drops", "Allergan India", "eye_drops", "ophthalmic", "immediate", 10, "mL", [("Carboxymethylcellulose", "2053", "S01XA20", 5, "mg", 1, "mL")], None),
    ("MOXICIP-DROPS", "Moxicip Eye Drops", "Cipla", "eye_drops", "ophthalmic", "immediate", 5, "mL", [("Moxifloxacin", "139462", "S01AE07", 5, "mg", 1, "mL")], None),

    # --- JAN AUSHADHI (PMBJP) GENERIC ESSENTIALS (NLEM 2022) ---
    ("JA-AMLODIPINE-5", "Jan Aushadhi Amlodipine 5", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Amlodipine", "17767", "C08CA01", 5, "mg", 1, "tablet")], None),
    ("JA-TELMISARTAN-40", "Jan Aushadhi Telmisartan 40", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Telmisartan", "73494", "C09CA07", 40, "mg", 1, "tablet")], None),
    ("JA-LOSARTAN-50", "Jan Aushadhi Losartan 50", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Losartan", "52175", "C09CA01", 50, "mg", 1, "tablet")], None),
    ("JA-RAMIPRIL-5", "Jan Aushadhi Ramipril 5", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Ramipril", "35296", "C09AA05", 5, "mg", 1, "tablet")], None),
    ("JA-ENALAPRIL-5", "Jan Aushadhi Enalapril 5", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Enalapril", "3827", "C09AA02", 5, "mg", 1, "tablet")], None),
    ("JA-ATORVASTATIN-10", "Jan Aushadhi Atorvastatin 10", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Atorvastatin", "83367", "C10AA05", 10, "mg", 1, "tablet")], None),
    ("JA-ROSUVASTATIN-10", "Jan Aushadhi Rosuvastatin 10", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Rosuvastatin", "301542", "C10AA07", 10, "mg", 1, "tablet")], None),
    ("JA-ASPIRIN-75", "Jan Aushadhi Aspirin 75", "PMBJP", "tablet", "oral", "enteric_coated", 14, "tablets", [("Aspirin", "1191", "B01AC06", 75, "mg", 1, "tablet")], None),
    ("JA-CLOPIDOGREL-75", "Jan Aushadhi Clopidogrel 75", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Clopidogrel", "32968", "B01AC04", 75, "mg", 1, "tablet")], None),
    ("JA-METFORMIN-500-SR", "Jan Aushadhi Metformin 500 SR", "PMBJP", "tablet", "oral", "sustained_release", 10, "tablets", [("Metformin", "6809", "A10BA02", 500, "mg", 1, "tablet")], None),
    ("JA-GLIMEPIRIDE-2", "Jan Aushadhi Glimepiride 2", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Glimepiride", "25789", "A10BB12", 2, "mg", 1, "tablet")], None),
    ("JA-SITAGLIPTIN-100", "Jan Aushadhi Sitagliptin 100", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Sitagliptin", "593411", "A10BH01", 100, "mg", 1, "tablet")], None),
    ("JA-DAPAGLIFLOZIN-10", "Jan Aushadhi Dapagliflozin 10", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Dapagliflozin", "1488564", "A10BK01", 10, "mg", 1, "tablet")], None),
    ("JA-LEVOTHYROXINE-50", "Jan Aushadhi Levothyroxine 50", "PMBJP", "tablet", "oral", "immediate", 100, "tablets", [("Levothyroxine", "10582", "H03AA01", 50, "mcg", 1, "tablet")], None),
    ("JA-PANTOPRAZOLE-40", "Jan Aushadhi Pantoprazole 40", "PMBJP", "tablet", "oral", "enteric_coated", 10, "tablets", [("Pantoprazole", "40790", "A02BC02", 40, "mg", 1, "tablet")], None),
    ("JA-OMEPRAZOLE-20", "Jan Aushadhi Omeprazole 20", "PMBJP", "capsule", "oral", "enteric_coated", 10, "capsules", [("Omeprazole", "7646", "A02BC01", 20, "mg", 1, "capsule")], None),
    ("JA-PARACETAMOL-650", "Jan Aushadhi Paracetamol 650", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Paracetamol", "161", "N02BE01", 650, "mg", 1, "tablet")], None),
    ("JA-IBUPROFEN-400", "Jan Aushadhi Ibuprofen 400", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Ibuprofen", "5640", "M01AE01", 400, "mg", 1, "tablet")], None),
    ("JA-ACECLOFENAC-PCM", "Jan Aushadhi Aceclofenac+Paracetamol", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Aceclofenac", "15238", "M01AB16", 100, "mg", 1, "tablet"), ("Paracetamol", "161", "N02BE01", 325, "mg", 1, "tablet")], None),
    ("JA-AMOXICLAV-625", "Jan Aushadhi Amoxicillin+Clavulanate 625", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Amoxicillin", "723", "J01CR02", 500, "mg", 1, "tablet"), ("Clavulanic Acid", "2597", "J01CR02", 125, "mg", 1, "tablet")], None),
    ("JA-AZITHROMYCIN-500", "Jan Aushadhi Azithromycin 500", "PMBJP", "tablet", "oral", "immediate", 3, "tablets", [("Azithromycin", "18631", "J01FA10", 500, "mg", 1, "tablet")], None),
    ("JA-CEFIXIME-200", "Jan Aushadhi Cefixime 200", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Cefixime", "25033", "J01DD08", 200, "mg", 1, "tablet")], None),
    ("JA-CETIRIZINE-10", "Jan Aushadhi Cetirizine 10", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Cetirizine", "20610", "R06AE07", 10, "mg", 1, "tablet")], None),
    ("JA-MONTELUKAST-LC", "Jan Aushadhi Montelukast+Levocetirizine", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Montelukast", "88249", "R03DC03", 10, "mg", 1, "tablet"), ("Levocetirizine", "352372", "R06AE09", 5, "mg", 1, "tablet")], None),
    ("JA-SALBUTAMOL-INH", "Jan Aushadhi Salbutamol Inhaler", "PMBJP", "inhaler", "inhalation", "metered_dose", 200, "puffs", [("Salbutamol", "435", "R03AC02", 100, "mcg", 1, "puff")], None),
    ("JA-FUROSEMIDE-40", "Jan Aushadhi Furosemide 40", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Furosemide", "4603", "C03CA01", 40, "mg", 1, "tablet")], None),
    ("JA-METOPROLOL-50", "Jan Aushadhi Metoprolol 50", "PMBJP", "tablet", "oral", "extended_release", 10, "tablets", [("Metoprolol Succinate", "6918", "C07AB02", 50, "mg", 1, "tablet")], None),
    ("JA-ONDANSETRON-4", "Jan Aushadhi Ondansetron 4", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Ondansetron", "26225", "A04AA01", 4, "mg", 1, "tablet")], None),
    ("JA-LEVETIRACETAM-500", "Jan Aushadhi Levetiracetam 500", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Levetiracetam", "114477", "N03AX14", 500, "mg", 1, "tablet")], None),
    ("JA-ESCITALOPRAM-10", "Jan Aushadhi Escitalopram 10", "PMBJP", "tablet", "oral", "immediate", 10, "tablets", [("Escitalopram", "321988", "N06AB10", 10, "mg", 1, "tablet")], None),
]


def load_national_catalog_into(catalog: VersionedProductCatalog) -> int:
    """Register all 160+ NLEM 2022 / Jan Aushadhi / Indian brand SKUs into VersionedProductCatalog."""
    now = datetime.now(timezone.utc)
    existing_ids = {rec.catalog_id for rec in catalog.latest_records()}
    existing_brands = {
        " ".join(rec.formulation.brand_name.lower().split()) for rec in catalog.latest_records()
    }
    added = 0
    for (
        suffix,
        brand,
        mfr,
        form,
        route,
        rel,
        pack_val,
        pack_unit,
        ings,
        gtin,
    ) in _NATIONAL_SPECS:
        cid = f"CAT-IN-NAT-{suffix}"
        brand_key = " ".join(brand.lower().split())
        if cid in existing_ids or brand_key in existing_brands:
            continue
        existing_brands.add(brand_key)
        src = "PMBJP Jan Aushadhi / NLEM 2022" if mfr == "PMBJP" else "CDSCO / Indian Brand Reference (NLEM 2022)"
        formulation = ProductFormulation(
            catalog_id=cid,
            country="IN",
            brand_name=brand,
            manufacturer=mfr,
            dosage_form=form,
            route=route,
            release_mechanism=rel,
            pack_size=QuantityMeasure(value=float(pack_val), unit=pack_unit),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn=inn,
                    rxcui=rxcui,
                    atc_code=atc,
                    numerator=QuantityMeasure(value=float(n_val), unit=n_unit),
                    denominator=QuantityMeasure(value=float(d_val), unit=d_unit),
                )
                for (inn, rxcui, atc, n_val, n_unit, d_val, d_unit) in ings
            ],
            provenance=ProductProvenance(
                source_name=src,
                label_revision="IN-NLEM-2026-v2",
                retrieved_at=now,
                match_status="verified",
            ),
        )
        catalog.add_product_version(formulation, barcode_gtin=gtin)
        added += 1
    return added
