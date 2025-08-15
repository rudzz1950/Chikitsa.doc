"""Synthetic Indian Prescriptions, Lab Report PDFs, Pharmacy Receipts & Pack Label Generator.

Generates both visual artifacts (PDFs and PNG images via ReportLab + Pillow) AND their paired
expected Pydantic extraction JSON ground truths for Modules U1, U2, U3, and U4.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from medai.u1_data.extraction_schemas import (
    DocumentProvenanceMeta,
    ExtractedField,
    ExtractedLabAnalyte,
    ExtractedMedicationItem,
    ExtractedReceiptLineItem,
    FieldStatus,
    LabReportExtraction,
    MedicinePackExtraction,
    PharmacyReceiptExtraction,
    PrescriptionExtraction,
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("arial.ttf", "DejaVuSans.ttf", "consola.ttf"):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _generate_apollo_opd_prescription(out_dir: Path) -> dict[str, Any]:
    """Generate a realistic Indian OPD Prescription PDF + PNG + expected JSON."""
    pdf_path = out_dir / "opd_prescription_apollo_2026_01.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    w, h = A4

    # Header
    c.setFont("Helvetica-Bold", 15)
    c.drawString(20 * mm, h - 22 * mm, "APOLLO HOSPITALS — INTERNAL MEDICINE OPD")
    c.setFont("Helvetica", 9.5)
    c.drawString(20 * mm, h - 28 * mm, "Bannerghatta Road, Bengaluru | Reg No: KMC-48219")
    c.drawString(20 * mm, h - 33 * mm, "Consultant: Dr. Rajesh Sharma, MD (Internal Medicine)")
    c.line(20 * mm, h - 37 * mm, w - 20 * mm, h - 37 * mm)

    # Patient & Visit Block
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(20 * mm, h - 45 * mm, "Patient Name: Aarav Mehta    Age/Sex: 54Y / M    UID: PAT-IN-001")
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, h - 52 * mm, "Visit Date: 12-01-2026    OPD Visit ID: ENC-APOLLO-2026-01")
    c.drawString(20 * mm, h - 59 * mm, "Vitals: BP 152/94 mmHg | Pulse 78/min | SpO2 98% RA | Weight 79 kg")

    # Chief Complaint & Diagnosis
    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, h - 71 * mm, "Chief Complaints & Clinical Notes:")
    c.setFont("Helvetica", 10)
    c.drawString(24 * mm, h - 78 * mm, "- Elevated home BP readings over past 3 weeks; mild morning occipital headache.")
    c.drawString(24 * mm, h - 84 * mm, "- Known T2DM on oral hypoglycemics; history of GERD (2024, currently asymptomatic).")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, h - 96 * mm, "Diagnosis:")
    c.setFont("Helvetica", 10)
    c.drawString(24 * mm, h - 103 * mm, "1. Essential Hypertension (newly diagnosed)")
    c.drawString(24 * mm, h - 109 * mm, "2. Type 2 Diabetes Mellitus (suboptimal glycemic control, HbA1c 7.8%)")

    # Rx Section (Indian clinical shorthand)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(20 * mm, h - 123 * mm, "Rx:")
    c.setFont("Helvetica", 10.5)
    c.drawString(24 * mm, h - 132 * mm, "1. Tab. Envas 5 mg (Enalapril)        1 - 0 - 0   (OD morning)    x 60 days")
    c.drawString(24 * mm, h - 140 * mm, "2. Tab. Glycomet-GP 1 (Glimepiride 1mg + Metformin 500mg SR)  1 - 0 - 0 AC  x 60 days")
    c.drawString(24 * mm, h - 148 * mm, "3. Tab. Dolo-650 (Paracetamol 650mg)   SOS for headache/fever (max 3/day)")

    # Advice
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(20 * mm, h - 165 * mm, "Advice & Follow-Up:")
    c.setFont("Helvetica", 10)
    c.drawString(24 * mm, h - 172 * mm, "- Low salt diet (<5g/day), daily brisk walking 30 mins, home BP log.")
    c.drawString(24 * mm, h - 178 * mm, "- Repeat Serum Creatinine, Electrolytes (K+), and HbA1c in 6 weeks.")
    c.drawString(24 * mm, h - 184 * mm, "- Review in OPD after 6 weeks or earlier if dizziness / persistent cough occurs.")

    c.setFont("Helvetica-Oblique", 9.5)
    c.drawRightString(w - 20 * mm, 35 * mm, "Sd/- Dr. Rajesh Sharma, MD")
    c.save()

    digest = sha256_file(pdf_path)
    expected = PrescriptionExtraction(
        provenance=DocumentProvenanceMeta(
            document_ref_id="DOC-RX-APOLLO-2026-01",
            minio_object_uri=f"s3://raw-vault/PAT-IN-001/{pdf_path.name}",
            source_sha256=digest,
            doc_type="opd_prescription",
            extracted_at=datetime(2026, 1, 12, 10, 30, tzinfo=timezone.utc),
        ),
        patient_name=ExtractedField(value="Aarav Mehta", raw_text="Aarav Mehta", confidence=0.99),
        visit_date=ExtractedField(value=date(2026, 1, 12), raw_text="12-01-2026", confidence=0.99),
        hospital_or_clinic=ExtractedField(value="Apollo Hospitals", raw_text="APOLLO HOSPITALS", confidence=0.99),
        doctor_name=ExtractedField(value="Dr. Rajesh Sharma", raw_text="Dr. Rajesh Sharma, MD", confidence=0.99),
        doctor_specialty=ExtractedField(value="Internal Medicine", raw_text="Internal Medicine", confidence=0.98),
        chief_complaints=[
            ExtractedField(value="Elevated home BP readings", raw_text="Elevated home BP readings over past 3 weeks", confidence=0.96),
            ExtractedField(value="Mild morning occipital headache", raw_text="mild morning occipital headache", confidence=0.95),
        ],
        diagnoses=[
            ExtractedField(value="Essential Hypertension", raw_text="Essential Hypertension (newly diagnosed)", confidence=0.98),
            ExtractedField(value="Type 2 Diabetes Mellitus", raw_text="Type 2 Diabetes Mellitus", confidence=0.98),
        ],
        medications=[
            ExtractedMedicationItem(
                brand_or_drug_name=ExtractedField(value="Envas", raw_text="Tab. Envas 5 mg (Enalapril)", confidence=0.99),
                strength=ExtractedField(value="5 mg", raw_text="5 mg", confidence=0.99),
                dosage_form=ExtractedField(value="tablet", raw_text="Tab.", confidence=0.99),
                frequency_pattern=ExtractedField(value="1-0-0 (OD)", raw_text="1 - 0 - 0 (OD morning)", confidence=0.98),
                duration_days=ExtractedField(value=60, raw_text="x 60 days", confidence=0.98),
            ),
            ExtractedMedicationItem(
                brand_or_drug_name=ExtractedField(value="Glycomet-GP 1", raw_text="Tab. Glycomet-GP 1", confidence=0.99),
                strength=ExtractedField(value="1 mg + 500 mg SR", raw_text="Glimepiride 1mg + Metformin 500mg SR", confidence=0.98),
                dosage_form=ExtractedField(value="tablet", raw_text="Tab.", confidence=0.99),
                frequency_pattern=ExtractedField(value="1-0-0 (OD)", raw_text="1 - 0 - 0 AC", confidence=0.98),
                meal_timing=ExtractedField(value="AC (before food)", raw_text="AC", confidence=0.97),
                duration_days=ExtractedField(value=60, raw_text="x 60 days", confidence=0.98),
            ),
            ExtractedMedicationItem(
                brand_or_drug_name=ExtractedField(value="Dolo-650", raw_text="Tab. Dolo-650 (Paracetamol 650mg)", confidence=0.99),
                strength=ExtractedField(value="650 mg", raw_text="650mg", confidence=0.99),
                dosage_form=ExtractedField(value="tablet", raw_text="Tab.", confidence=0.99),
                frequency_pattern=ExtractedField(value="SOS", raw_text="SOS for headache/fever (max 3/day)", confidence=0.97),
            ),
        ],
        vitals_noted={
            "blood_pressure": ExtractedField(value="152/94 mmHg", raw_text="BP 152/94 mmHg", confidence=0.99),
            "pulse": ExtractedField(value="78 /min", raw_text="Pulse 78/min", confidence=0.99),
            "spo2": ExtractedField(value="98 %", raw_text="SpO2 98% RA", confidence=0.99),
        },
        follow_up_advice=ExtractedField(
            value="Repeat Serum Creatinine, Potassium, HbA1c and review in 6 weeks",
            raw_text="Repeat Serum Creatinine, Electrolytes (K+), and HbA1c in 6 weeks",
            confidence=0.95,
        ),
    )

    json_path = out_dir / "opd_prescription_apollo_2026_01.expected.json"
    json_path.write_text(expected.model_dump_json(indent=2), encoding="utf-8")
    return {"pdf": str(pdf_path), "expected_json": str(json_path), "sha256": digest}


def _generate_lalpath_lab_report(out_dir: Path) -> dict[str, Any]:
    """Generate a realistic Indian tabular Lab Report PDF (Dr. Lal PathLabs style) + expected JSON."""
    pdf_path = out_dir / "lab_report_lalpath_2025_11.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    w, h = A4

    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, h - 22 * mm, "METRO PATHLABS & DIAGNOSTICS (NABL ACCREDITED)")
    c.setFont("Helvetica", 9.5)
    c.drawString(20 * mm, h - 28 * mm, "Indiranagar, Bengaluru | Lab Ref: MPL-2025-88412")
    c.line(20 * mm, h - 32 * mm, w - 20 * mm, h - 32 * mm)

    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, h - 40 * mm, "Patient: Aarav Mehta (54Y/M)   UID: PAT-IN-001")
    c.drawString(20 * mm, h - 46 * mm, "Collected: 02-11-2025 07:45 IST   Reported: 02-11-2025 14:20 IST")

    table_data = [
        ["Test Name", "Result", "Unit", "Biological Ref. Interval", "Flag"],
        ["HbA1c (HPLC)", "7.8", "%", "4.0 - 5.6", "H"],
        ["Fasting Blood Glucose (Serum)", "148", "mg/dL", "70 - 99", "H"],
        ["Serum Creatinine (Jaffe)", "1.3", "mg/dL", "0.7 - 1.2", "H"],
        ["eGFR (CKD-EPI)", "61", "mL/min/1.73m2", "> 60", "N"],
        ["Hemoglobin", "13.8", "g/dL", "13.0 - 17.0", "N"],
        ["LDL Cholesterol (Calculated)", "118", "mg/dL", "< 100", "H"],
    ]
    tbl = Table(table_data, colWidths=[62 * mm, 22 * mm, 30 * mm, 42 * mm, 14 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
                ("ALIGN", (1, 1), (1, -1), "RIGHT"),
                ("ALIGN", (4, 1), (4, -1), "CENTER"),
            ]
        )
    )
    tbl.wrapOn(c, w, h)
    tbl.drawOn(c, 20 * mm, h - 115 * mm)

    c.setFont("Helvetica-Bold", 10)
    c.drawString(20 * mm, h - 130 * mm, "Pathologist Impression:")
    c.setFont("Helvetica", 9.5)
    c.drawString(20 * mm, h - 137 * mm, "Suboptimal diabetic control (HbA1c 7.8%). Mildly elevated serum creatinine (1.3 mg/dL,")
    c.drawString(20 * mm, h - 143 * mm, "upward trend compared to 0.9 mg/dL in 2024). Clinical correlation advised.")
    c.save()

    digest = sha256_file(pdf_path)
    expected = LabReportExtraction(
        provenance=DocumentProvenanceMeta(
            document_ref_id="DOC-LAB-METRO-2025-11",
            minio_object_uri=f"s3://raw-vault/PAT-IN-001/{pdf_path.name}",
            source_sha256=digest,
            doc_type="lab_report",
            extracted_at=datetime(2025, 11, 2, 14, 20, tzinfo=timezone.utc),
        ),
        patient_name=ExtractedField(value="Aarav Mehta", raw_text="Aarav Mehta", confidence=0.99),
        lab_name=ExtractedField(value="Metro PathLabs & Diagnostics", raw_text="METRO PATHLABS & DIAGNOSTICS", confidence=0.99),
        report_date=ExtractedField(value=date(2025, 11, 2), raw_text="02-11-2025", confidence=0.99),
        sample_collected_date=ExtractedField(value=date(2025, 11, 2), raw_text="02-11-2025 07:45 IST", confidence=0.99),
        analytes=[
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="HbA1c", raw_text="HbA1c (HPLC)"),
                loinc_key="hba1c",
                value_numeric=ExtractedField(value=7.8, raw_text="7.8"),
                unit=ExtractedField(value="%", raw_text="%"),
                reference_range_text=ExtractedField(value="4.0 - 5.6", raw_text="4.0 - 5.6"),
                abnormal_flag="H",
            ),
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="Fasting Blood Glucose", raw_text="Fasting Blood Glucose (Serum)"),
                loinc_key="fasting_glucose",
                value_numeric=ExtractedField(value=148.0, raw_text="148"),
                unit=ExtractedField(value="mg/dL", raw_text="mg/dL"),
                reference_range_text=ExtractedField(value="70 - 99", raw_text="70 - 99"),
                abnormal_flag="H",
            ),
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="Serum Creatinine", raw_text="Serum Creatinine (Jaffe)"),
                loinc_key="serum_creatinine",
                value_numeric=ExtractedField(value=1.3, raw_text="1.3"),
                unit=ExtractedField(value="mg/dL", raw_text="mg/dL"),
                reference_range_text=ExtractedField(value="0.7 - 1.2", raw_text="0.7 - 1.2"),
                abnormal_flag="H",
            ),
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="eGFR", raw_text="eGFR (CKD-EPI)"),
                loinc_key="egfr",
                value_numeric=ExtractedField(value=61.0, raw_text="61"),
                unit=ExtractedField(value="mL/min/1.73m2", raw_text="mL/min/1.73m2"),
                reference_range_text=ExtractedField(value="> 60", raw_text="> 60"),
                abnormal_flag="N",
            ),
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="Hemoglobin", raw_text="Hemoglobin"),
                loinc_key="hemoglobin",
                value_numeric=ExtractedField(value=13.8, raw_text="13.8"),
                unit=ExtractedField(value="g/dL", raw_text="g/dL"),
                reference_range_text=ExtractedField(value="13.0 - 17.0", raw_text="13.0 - 17.0"),
                abnormal_flag="N",
            ),
            ExtractedLabAnalyte(
                test_name=ExtractedField(value="LDL Cholesterol", raw_text="LDL Cholesterol (Calculated)"),
                loinc_key="ldl_cholesterol",
                value_numeric=ExtractedField(value=118.0, raw_text="118"),
                unit=ExtractedField(value="mg/dL", raw_text="mg/dL"),
                reference_range_text=ExtractedField(value="< 100", raw_text="< 100"),
                abnormal_flag="H",
            ),
        ],
        clinical_impression=ExtractedField(
            value="Suboptimal diabetic control (HbA1c 7.8%). Mildly elevated serum creatinine (1.3 mg/dL, upward trend vs 0.9 mg/dL in 2024).",
            raw_text="Suboptimal diabetic control (HbA1c 7.8%). Mildly elevated serum creatinine (1.3 mg/dL, upward trend compared to 0.9 mg/dL in 2024).",
            confidence=0.97,
        ),
    )

    json_path = out_dir / "lab_report_lalpath_2025_11.expected.json"
    json_path.write_text(expected.model_dump_json(indent=2), encoding="utf-8")
    return {"pdf": str(pdf_path), "expected_json": str(json_path), "sha256": digest}


def _generate_pharmacy_receipt_and_pack(out_dir: Path) -> dict[str, Any]:
    """Generate a synthetic Indian pharmacy receipt PNG + medicine syrup pack label PNG + expected JSONs."""
    # 1. Pharmacy Receipt PNG
    receipt_path = out_dir / "pharmacy_receipt_medplus_2026_03.png"
    img = Image.new("RGB", (680, 520), color=(252, 250, 244))
    draw = ImageDraw.Draw(img)
    f_title = _load_font(22)
    f_body = _load_font(16)

    lines = [
        ("MEDPLUS PHARMACY — BENGALURU", f_title),
        ("GSTIN: 29AABCM1234F1Z5  |  Bill No: MP-2026-0304-771", f_body),
        ("Date: 04-Mar-2026 19:15 IST   Phone: +91-9876543210", f_body),
        ("-" * 58, f_body),
        ("ITEM                        PACK     QTY    MRP(INR)", f_body),
        ("-" * 58, f_body),
        ("1. Example Cough Syrup      100 mL    1     118.00", f_body),
        ("   Mfr: Example Pharma India | Batch: EX2601", f_body),
        ("2. Combiflam Tab (Strip)    20 Tab    1      46.50", f_body),
        ("   Mfr: Sanofi India | Ibuprofen 400 + PCM 325", f_body),
        ("-" * 58, f_body),
        ("TOTAL PAID (UPI):                          INR 164.50", f_body),
        ("Note: OTC / Retail Cash Memo — Verify patient before linking", f_body),
    ]
    y = 24
    for text, font in lines:
        draw.text((28, y), text, fill=(25, 25, 28), font=font)
        y += 34
    img.save(receipt_path)
    receipt_sha = sha256_file(receipt_path)

    expected_receipt = PharmacyReceiptExtraction(
        provenance=DocumentProvenanceMeta(
            document_ref_id="DOC-RCPT-MEDPLUS-2026-03",
            minio_object_uri=f"s3://raw-vault/PAT-IN-001/{receipt_path.name}",
            source_sha256=receipt_sha,
            doc_type="pharmacy_receipt",
            extracted_at=datetime(2026, 3, 4, 19, 15, tzinfo=timezone.utc),
        ),
        pharmacy_name=ExtractedField(value="MedPlus Pharmacy", raw_text="MEDPLUS PHARMACY — BENGALURU", confidence=0.98),
        receipt_ref=ExtractedField(value="MP-2026-0304-771", raw_text="MP-2026-0304-771", confidence=0.98),
        purchased_at=ExtractedField(
            value=datetime(2026, 3, 4, 19, 15, tzinfo=timezone.utc),
            raw_text="04-Mar-2026 19:15 IST",
            confidence=0.97,
        ),
        items=[
            ExtractedReceiptLineItem(
                printed_product_name=ExtractedField(value="Example Cough Syrup", raw_text="Example Cough Syrup", confidence=0.97),
                manufacturer=ExtractedField(value="Example Pharma India", raw_text="Example Pharma India", confidence=0.95),
                dosage_form=ExtractedField(value="oral_syrup", raw_text="Syrup", confidence=0.96),
                pack_size_text=ExtractedField(value="100 mL", raw_text="100 mL", confidence=0.98),
                quantity=ExtractedField(value=1.0, raw_text="1", confidence=0.99),
            ),
            ExtractedReceiptLineItem(
                printed_product_name=ExtractedField(value="Combiflam Tab", raw_text="Combiflam Tab (Strip)", confidence=0.98),
                manufacturer=ExtractedField(value="Sanofi India", raw_text="Sanofi India", confidence=0.95),
                strength_text=ExtractedField(value="Ibuprofen 400 mg + Paracetamol 325 mg", raw_text="Ibuprofen 400 + PCM 325", confidence=0.95),
                dosage_form=ExtractedField(value="tablet", raw_text="Tab", confidence=0.98),
                pack_size_text=ExtractedField(value="20 tablets", raw_text="20 Tab", confidence=0.97),
                quantity=ExtractedField(value=1.0, raw_text="1", confidence=0.99),
            ),
        ],
        bought_for_patient_confirmed=False,  # Requires user profile confirmation!
    )
    receipt_json = out_dir / "pharmacy_receipt_medplus_2026_03.expected.json"
    receipt_json.write_text(expected_receipt.model_dump_json(indent=2), encoding="utf-8")

    # 2. Medicine Pack Label PNG (showing concentration separate from bottle volume)
    pack_path = out_dir / "pack_label_example_syrup.png"
    pimg = Image.new("RGB", (700, 420), color=(238, 245, 252))
    pdraw = ImageDraw.Draw(pimg)
    pdraw.rectangle([(16, 16), (684, 404)], outline=(30, 80, 140), width=4)
    pack_lines = [
        ("EXAMPLE COUGH SYRUP  (Oral Liquid)   100 mL Bottle", f_title),
        ("Composition — Each 5 mL contains:", f_body),
        ("  * Dextromethorphan Hydrobromide IP ...... 10 mg", f_body),
        ("  * Chlorpheniramine Maleate IP ...........  2 mg", f_body),
        ("  * Flavoured syrupy base .................  q.s.", f_body),
        ("Excipients: Sucrose, Sodium Benzoate (Preservative), Menthol", f_body),
        ("Mfd by: Example Pharma India Pvt. Ltd. | GTIN: 8901234567890", f_body),
        ("Warning: May cause drowsiness. Keep out of reach of children.", f_body),
    ]
    y = 36
    for text, font in pack_lines:
        pdraw.text((34, y), text, fill=(20, 35, 60), font=font)
        y += 42
    pimg.save(pack_path)
    pack_sha = sha256_file(pack_path)

    expected_pack = MedicinePackExtraction(
        provenance=DocumentProvenanceMeta(
            document_ref_id="DOC-PACK-EXAMPLE-SYRUP",
            minio_object_uri=f"s3://raw-vault/PAT-IN-001/{pack_path.name}",
            source_sha256=pack_sha,
            doc_type="medicine_pack",
            extracted_at=datetime(2026, 3, 4, 19, 30, tzinfo=timezone.utc),
        ),
        barcode_gtin=ExtractedField(value="8901234567890", raw_text="GTIN: 8901234567890", confidence=0.99),
        brand_name=ExtractedField(value="Example Cough Syrup", raw_text="EXAMPLE COUGH SYRUP", confidence=0.99),
        manufacturer=ExtractedField(value="Example Pharma India Pvt. Ltd.", raw_text="Example Pharma India Pvt. Ltd.", confidence=0.98),
        dosage_form=ExtractedField(value="oral_syrup", raw_text="Oral Liquid", confidence=0.98),
        pack_volume_or_count=ExtractedField(value="100 mL", raw_text="100 mL Bottle", confidence=0.99),
        composition_lines=[
            ExtractedField(value="Dextromethorphan Hydrobromide 10 mg / 5 mL", raw_text="Dextromethorphan Hydrobromide IP ...... 10 mg (Each 5 mL)", confidence=0.98),
            ExtractedField(value="Chlorpheniramine Maleate 2 mg / 5 mL", raw_text="Chlorpheniramine Maleate IP ........... 2 mg (Each 5 mL)", confidence=0.98),
        ],
        excipients_text=ExtractedField(
            value="Sucrose, Sodium Benzoate, Menthol",
            raw_text="Sucrose, Sodium Benzoate (Preservative), Menthol",
            confidence=0.96,
        ),
    )
    pack_json = out_dir / "pack_label_example_syrup.expected.json"
    pack_json.write_text(expected_pack.model_dump_json(indent=2), encoding="utf-8")

    # 3. Intentionally Ambiguous/Blurry Prescription PNG (SAFE-2 test fixture)
    amb_path = out_dir / "opd_prescription_ambiguous_glycomet.png"
    aimg = Image.new("RGB", (640, 320), color=(248, 248, 245))
    adraw = ImageDraw.Draw(aimg)
    adraw.text((30, 30), "LOCAL CLINIC OPD SLIP — 18-02-2026", fill=(40, 40, 40), font=f_title)
    adraw.text((30, 90), "Patient: Aarav Mehta", fill=(40, 40, 40), font=f_body)
    adraw.text((30, 140), "Rx: Tab. Glycomet-GP   [strength smudged]   1-0-0 AC", fill=(60, 60, 60), font=f_body)
    adraw.text((30, 195), "Note: Multiple strengths exist (GP 1 vs GP 2) — confirm!", fill=(90, 90, 90), font=f_body)
    aimg = aimg.filter(ImageFilter.GaussianBlur(radius=1.1))
    aimg.save(amb_path)
    amb_sha = sha256_file(amb_path)

    expected_amb = PrescriptionExtraction(
        provenance=DocumentProvenanceMeta(
            document_ref_id="DOC-RX-AMBIGUOUS-2026-02",
            minio_object_uri=f"s3://raw-vault/PAT-IN-001/{amb_path.name}",
            source_sha256=amb_sha,
            doc_type="opd_prescription",
            extracted_at=datetime(2026, 2, 18, 11, 0, tzinfo=timezone.utc),
        ),
        patient_name=ExtractedField(value="Aarav Mehta", raw_text="Aarav Mehta", confidence=0.92),
        visit_date=ExtractedField(value=date(2026, 2, 18), raw_text="18-02-2026", confidence=0.90),
        hospital_or_clinic=ExtractedField(value="Local Clinic", raw_text="LOCAL CLINIC OPD SLIP", confidence=0.88),
        doctor_name=ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0, review_note="Doctor name not printed"),
        medications=[
            ExtractedMedicationItem(
                brand_or_drug_name=ExtractedField(
                    value="Glycomet-GP",
                    raw_text="Tab. Glycomet-GP",
                    status=FieldStatus.UNCERTAIN,
                    confidence=0.72,
                    review_note="Ambiguous FDC variant (Glycomet-GP 1 vs Glycomet-GP 2)",
                ),
                strength=ExtractedField(
                    value=None,
                    raw_text="[strength smudged]",
                    status=FieldStatus.ILLEGIBLE,
                    confidence=0.20,
                    review_note="Strength smudged; request blister pack photo",
                ),
                dosage_form=ExtractedField(value="tablet", raw_text="Tab.", confidence=0.90),
                frequency_pattern=ExtractedField(value="1-0-0", raw_text="1-0-0 AC", confidence=0.88),
                meal_timing=ExtractedField(value="AC", raw_text="AC", confidence=0.85),
            )
        ],
    )
    amb_json = out_dir / "opd_prescription_ambiguous_glycomet.expected.json"
    amb_json.write_text(expected_amb.model_dump_json(indent=2), encoding="utf-8")

    return {
        "receipt_png": str(receipt_path),
        "receipt_expected_json": str(receipt_json),
        "pack_png": str(pack_path),
        "pack_expected_json": str(pack_json),
        "ambiguous_png": str(amb_path),
        "ambiguous_expected_json": str(amb_json),
    }


def generate_all_indian_fixtures(output_dir: Path) -> dict[str, Any]:
    """Generate all Module U1 Indian clinical PDFs, PNGs, and paired expected Pydantic JSONs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    return {
        "opd_prescription": _generate_apollo_opd_prescription(output_dir),
        "lab_report": _generate_lalpath_lab_report(output_dir),
        "pharmacy_and_packs": _generate_pharmacy_receipt_and_pack(output_dir),
    }
