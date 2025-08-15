import io

from reportlab.pdfgen.canvas import Canvas

from backend.extract import extract


def test_page_dates_never_bleed_across_visits():
    output = io.BytesIO()
    pdf = Canvas(output)
    for page, dates in enumerate(
        [["01-03-2025"], ["02-04-2025"], [], ["31-02-2025"], ["02-03-2025", "01-03-2025"]]
    ):
        for idx, day in enumerate(dates):
            pdf.drawString(70, 760 - idx * 25, "Collected: " + day)
        pdf.drawString(70, 660, f"Example {page + 10} mg/dL")
        pdf.drawString(70, 600, "Clinical notes")
        pdf.showPage()
    pdf.save()
    items = extract(output.getvalue(), "application/pdf")
    assert [r["fields"]["date"] for r in items] == ["2025-03-01", "2025-04-02", None, None, None]
    assert all("date" in r["missing"] for r in items[2:])
    assert [r["page"] for r in items] == [1, 2, 3, 4, 5]
