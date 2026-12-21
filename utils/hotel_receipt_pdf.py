import os
import uuid
from decimal import Decimal
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer


def generate_reservation_receipt_pdf(prop, guest, reservation, folio, room_lines, payments) -> str:
    """Generate a PDF receipt for a hotel reservation/folio and return its /uploads URL."""
    receipts_dir = os.path.join("uploads", "receipts")
    os.makedirs(receipts_dir, exist_ok=True)
    filename = f"receipt_{reservation.booking_code}_{uuid.uuid4().hex[:6]}.pdf"
    file_path = os.path.join(receipts_dir, filename)

    doc = SimpleDocTemplate(file_path, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReceiptTitle", parent=styles["Heading1"], alignment=1, fontSize=16, spaceAfter=4)
    subtitle_style = ParagraphStyle("ReceiptSub", parent=styles["Normal"], alignment=1, fontSize=9, textColor=colors.grey)
    section_style = ParagraphStyle("SectionHead", parent=styles["Heading3"], fontSize=11, spaceBefore=10, spaceAfter=6)
    normal = styles["Normal"]

    elements = []
    elements.append(Paragraph(f"<b>{prop.name}</b>", title_style))
    prop_meta = " | ".join(filter(None, [prop.address, prop.city, prop.state, f"Phone: {prop.phone}" if prop.phone else None, f"GSTIN: {prop.gstin}" if prop.gstin else None]))
    if prop_meta:
        elements.append(Paragraph(prop_meta, subtitle_style))
    elements.append(Spacer(1, 0.18 * inch))
    elements.append(Paragraph("<b>RESERVATION &amp; PAYMENT RECEIPT</b>", ParagraphStyle("SubH", parent=styles["Heading2"], alignment=1, fontSize=12)))
    elements.append(Spacer(1, 0.15 * inch))

    meta_rows = [
        ["Booking Code:", reservation.booking_code, "Folio Number:", folio.folio_number if folio else "N/A"],
        ["Guest Name:", guest.full_name if guest else "N/A", "Phone:", guest.phone if guest else "N/A"],
        ["Check-In:", str(reservation.check_in_date), "Check-Out:", str(reservation.check_out_date)],
        ["Nights:", str(reservation.nights), "Status:", f"{reservation.status} ({reservation.payment_status})"],
    ]
    meta_table = Table(meta_rows, colWidths=[1.2 * inch, 2.3 * inch, 1.2 * inch, 2.3 * inch])
    meta_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.whitesmoke),
    ]))
    elements.append(meta_table)

    elements.append(Paragraph("Room Details", section_style))
    room_rows = [["Room", "Category / Pricing Rule", "Nightly Rate", "Discount", "Nights", "Line Total"]]
    for rl in room_lines:
        line_total = Decimal("0.00") if rl["is_complimentary"] else max(Decimal(str(rl["nightly_rate"])) - Decimal(str(rl["discount_amount"])), Decimal("0.00")) * reservation.nights
        cat_label = rl["category_name"]
        rule_name = rl.get("pricing_rule_name")
        adj = Decimal(str(rl.get("pricing_adjustment_amount") or 0))
        if rule_name:
            sign = "+" if adj > 0 else ""
            cat_label = f"{cat_label}\n[{rule_name}: {sign}INR {adj:.2f}/night]"
        room_rows.append([
            rl["room_number"],
            cat_label,
            "COMP" if rl["is_complimentary"] else f"INR {rl['nightly_rate']:.2f}",
            f"INR {rl['discount_amount']:.2f}",
            str(reservation.nights),
            f"INR {line_total:.2f}",
        ])
    room_table = Table(room_rows, colWidths=[0.9 * inch, 1.9 * inch, 1.15 * inch, 1.0 * inch, 0.7 * inch, 1.35 * inch])
    room_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(room_table)

    elements.append(Paragraph("Payment Summary", section_style))
    total_charges = folio.total_charges if folio else Decimal("0.00")
    total_taxes = folio.total_taxes if folio else Decimal("0.00")
    total_payments = folio.total_payments if folio else Decimal("0.00")
    balance_due = folio.balance_due if folio else Decimal("0.00")

    summary_rows = [
        ["Total Room & Folio Charges", f"INR {total_charges:.2f}"],
        ["Taxes", f"INR {total_taxes:.2f}"],
        ["Total Paid (Advance / Payments)", f"INR {total_payments:.2f}"],
        ["Balance Due", f"INR {balance_due:.2f}"],
    ]
    summary_table = Table(summary_rows, colWidths=[4.8 * inch, 2.2 * inch])
    summary_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(summary_table)

    if payments:
        elements.append(Paragraph("Payment Transactions", section_style))
        pay_rows = [["Date", "Mode", "Reference", "Amount"]]
        for p in payments:
            pay_rows.append([
                p.paid_at.strftime("%Y-%m-%d %H:%M") if p.paid_at else "-",
                p.mode or "-",
                p.reference_no or "-",
                f"INR {p.amount:.2f}",
            ])
        pay_table = Table(pay_rows, colWidths=[1.8 * inch, 1.5 * inch, 2.2 * inch, 1.5 * inch])
        pay_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("ALIGN", (3, 1), (3, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements.append(pay_table)

    elements.append(Spacer(1, 0.25 * inch))
    elements.append(Paragraph("Thank you for choosing us. This is a computer-generated receipt.", subtitle_style))

    doc.build(elements)
    return f"/uploads/receipts/{filename}"
