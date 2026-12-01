"""Human-readable PDF of a compliance package (rendered from the frozen JSON package only)."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# Unicode font (Turkish/Ukrainian names). DejaVu is installed in the Docker image; Helvetica fallback locally.
FONT, FONT_B = "Helvetica", "Helvetica-Bold"
for _reg, _bold in (("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),):
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", _reg))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", _bold))
        pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold")
        FONT, FONT_B = "DejaVu", "DejaVu-Bold"
    except Exception:
        pass

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#616e7c")
RAG = {"green": colors.HexColor("#2f9e44"), "yellow": colors.HexColor("#e0a100"), "red": colors.HexColor("#d9480f"),
       "grey": colors.HexColor("#868e96")}


def _fmt(v, nd=2):
    if v is None:
        return "-"
    try:
        return f"{float(v):,.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def render(package: dict, sha: str, signoff: dict | None) -> bytes:
    buf = io.BytesIO()
    st = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=st["BodyText"], fontName=FONT, fontSize=7.5, leading=9.5, textColor=INK)
    body = ParagraphStyle("body", parent=st["BodyText"], fontName=FONT, fontSize=9, leading=12, textColor=INK)
    h1 = ParagraphStyle("h1", parent=st["Heading1"], fontName=FONT_B, fontSize=16, textColor=INK)
    h2 = ParagraphStyle("h2", parent=st["Heading2"], fontName=FONT_B, fontSize=11.5, textColor=INK, spaceBefore=8)
    status = "SIGNED" if signoff else "DRAFT - NOT SIGNED OFF"

    def on_page(c, d):
        c.saveState()
        c.setFont(FONT, 7)
        c.setFillColor(MUTED)
        c.drawString(12 * mm, 8 * mm, f"{package['importer']['name']} | {package['period']} | package sha256 {sha}")
        c.drawRightString(d.pagesize[0] - 12 * mm, 8 * mm, f"{status} | page {d.page}")
        if not signoff:
            c.setFont(FONT_B, 60)
            c.setFillColor(colors.Color(0.85, 0.2, 0.1, alpha=0.08))
            c.translate(d.pagesize[0] / 2, d.pagesize[1] / 2)
            c.rotate(25)
            c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm, title=f"CBAM package {package['period']}")
    imp = package["importer"]
    s = package["summary"]
    el = [
        Paragraph(f"CBAM compliance package - {package['period']}", h1),
        Paragraph(f"{package['package_type']} | Status: <b>{status}</b>", body),
        Spacer(1, 4),
    ]
    meta = [
        ["Importer", f"{imp['name']} ({imp['city']}, {imp['country']}) - EORI {imp['eori']}"],
        ["Authorised declarant", f"{imp['authorised_declarant_status']} - {imp.get('declarant_ref') or '-'}"],
        ["Generated", f"{package['generated_at']} by {package['generated_by']}"],
        ["Engine", f"{package['engine']['version']} | input {package['engine']['input_hash'][:16]}... | "
                   f"output {package['engine']['output_hash'][:16]}..."],
        ["Audit anchor", f"calc entry #{package['audit']['calculation_audit_seq']} | chain head "
                         f"#{package['audit']['chain_head_seq_at_draft']} {package['audit']['chain_head_hash_at_draft'][:24]}..."],
    ]
    if signoff:
        meta.append(["Signed off", f"{signoff['signed_by']} at {signoff['signed_at']} "
                                   f"(audit #{signoff.get('audit_seq')} {str(signoff.get('audit_hash', ''))[:16]}...)"])
    t = Table([[Paragraph(f"<b>{a}</b>", small), Paragraph(b, small)] for a, b in meta], colWidths=[40 * mm, 228 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el += [t, Paragraph("Summary", h2)]
    for p in package["narrative"]:
        el.append(Paragraph("• " + p, body))
    ob = package["obligation_indicative_ytd"]
    kpis = [["Quantity (t)", "Counted emissions (tCO2e)", "Actual-data share", "Indicative certificates YTD",
             "Phase-in", "Data errors"],
            [_fmt(s["quantity_t"], 1), _fmt(s["counted_emissions_t"], 1), f"{_fmt(s['share_actual_pct'])}%",
             _fmt(ob["certificates_gross"], 1), f"{ob['phase_in_pct']}%", str(s["error_count"])]]
    kt = Table(kpis)
    kt.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), FONT), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f2")),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey)]))
    el += [Spacer(1, 6), kt, Paragraph("Per CN code", h2)]

    rows = [["CN code", "Sector", "Qty (t)", "Weighted SEE", "Counted tCO2e", "Direct tCO2e", "Indirect tCO2e (tracked)",
             "Source", "Status"]]
    styles = []
    for i, r in enumerate(package["by_cn"], start=1):
        rows.append([r["cn_code"], r["sector"] or "-", _fmt(r["quantity_t"], 1), _fmt(r["weighted_see"], 4),
                     _fmt(r["counted_emissions_t"], 1), _fmt(r["embedded_direct_t"], 1),
                     _fmt(r["embedded_indirect_t"], 1), r["source"], r["rag"].upper()])
        styles.append(("TEXTCOLOR", (8, i), (8, i), RAG.get(r["rag"], INK)))
    ct = Table(rows, repeatRows=1)
    ct.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), FONT), ("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f2")),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey), *styles]))
    el += [ct, PageBreak(), Paragraph("Line detail with data provenance", h2)]

    rows = [["Goods", "Supplier / installation", "Qty (t)", "Direct SEE", "Indirect SEE", "Counted SEE",
             "Counted tCO2e", "Provenance", "Flags"]]
    for l in package["lines"]:
        prov = l.get("provenance") or {}
        ptxt = []
        for k, v in prov.items():
            if k == "precursors":
                for pr in v:
                    ptxt.append(f"precursor {pr['cn_code']} x{pr['mass_per_t']}: {pr['source']} ({pr['ref']})")
            else:
                ptxt.append(f"{k}: {v.get('source')} ({v.get('ref')})")
        flags = "<br/>".join(f"[{f['severity']}] {f['code']}" for f in l["flags"]) or "-"
        rows.append([Paragraph(f"<b>{l['cn_code']}</b><br/>{l.get('description', '')}", small),
                     Paragraph(f"{l.get('supplier_name')}<br/>{l.get('installation_name')} ({l['origin_country']})", small),
                     _fmt(l["quantity_t"], 1), _fmt(l["direct_see"], 4), _fmt(l["indirect_see"], 4),
                     _fmt(l["counted_see"], 4), _fmt(l["counted_emissions_t"], 1),
                     Paragraph("<br/>".join(ptxt), small), Paragraph(flags, small)])
    lt = Table(rows, repeatRows=1, colWidths=[38 * mm, 42 * mm, 16 * mm, 17 * mm, 17 * mm, 17 * mm, 20 * mm, 70 * mm, 36 * mm])
    lt.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), FONT), ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f2")),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey)]))
    el += [lt, Paragraph("Open items", h2)]
    oi = package["open_items"]
    el.append(Paragraph(f"Submissions pending human review: {len(oi['submissions_pending_review'])} | "
                        f"Agent actions awaiting approval: {len(oi['agent_actions_awaiting_approval'])} | "
                        f"Suppliers flagged non-responsive: {', '.join(oi['suppliers_flagged_non_responsive']) or 'none'}",
                        body))
    el += [Paragraph("Rules applied (versioned configuration)", h2),
           Paragraph(", ".join(package["rules_applied"]), small),
           Paragraph("Disclaimer", h2), Paragraph(package["disclaimer"], small)]
    doc.build(el, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
