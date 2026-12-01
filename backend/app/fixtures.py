"""DEMO-ONLY simulated inbound supplier replies (EMAIL_MODE=simulated).

When a chase email to a supplier with a fixture has been 'sent', the inbox poll delivers this reply,
exactly as a real IMAP/webhook integration would hand a message to the DATA-EXTRACTOR.
"""
import base64
import io

from openpyxl import Workbook


def _xlsx(rows: list[tuple], title: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "CBAM data"
    ws.append([title])
    ws.append([])
    for r in rows:
        ws.append(list(r))
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 44
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def ua_reply(contact_name: str) -> dict:
    rows = [
        ("Installation", "Dnipro Extrusion Plant (UA-INST-12-0318)"),
        ("CN code of good", "7604 29 10"),
        ("Reporting period", "2026 (Jan-Sep actuals)"),
        ("Direct specific embedded emissions (tCO2e/t)", 0.24),
        ("Indirect specific embedded emissions (tCO2e/t)", 0.71),
        ("Verified by accredited verifier", "Yes"),
        ("Verifier", "TUV Demo Cert Ukraine (DEMO)"),
        ("Precursor CN code", "7601 10 00"),
        ("Precursor source installation", "Primary smelter, Zaporizhzhia region (DEMO)"),
        ("Precursor mass per tonne of good (t/t)", 1.03),
        ("Precursor direct SEE (tCO2e/t)", "1,71"),
        ("Precursor indirect SEE (tCO2e/t)", 9.85),
        ("Precursor data verified", "Yes"),
    ]
    data = _xlsx(rows, "Supplier emissions data sheet (simplified CBAM communication template)")
    return {
        "from": "o.bondarenko@dniproalu.example",
        "subject": "RE: CBAM emissions data request - Baltic Steel Trading OÜ",
        "body": (
            f"Dear {contact_name},\n\n"
            "Добрий день! Please find attached our emissions data sheet for 2026, now including the "
            "unwrought aluminium we use as input for the bars and profiles.\n\n"
            "The verification statement (ref VS-UA-2026-0771) for the precursor smelter is available on "
            "request.\n\nBest regards,\nOleksandr Bondarenko\nQuality & Environment, Dnipro Alu Profile LLC"
        ),
        "attachments": [{"filename": "DAP_CBAM_emissions_2026.xlsx",
                         "content_b64": base64.b64encode(data).decode()}],
    }


# keyed by supplier country code in the demo dataset
FIXTURES = {"UA": ua_reply}
