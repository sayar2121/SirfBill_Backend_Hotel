import os
import uuid
from decimal import Decimal
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer


def generate_reservation_receipt_pdf(prop, guest, reservation, folio, room_lines, payments, folio_items=None) -> str:
    """Generate a PDF receipt for a hotel reservation/folio and return its /uploads URL."""
    receipts_dir = os.path.join("uploads", "receipts")
    os.makedirs(receipts_dir, exist_ok=True)
    filename = f"receipt_{reservation.booking_code}_{uuid.uuid4().hex[:6]}.pdf"
    file_path = os.path.join(receipts_dir, filename)

    doc = SimpleDocTemplate(file_path, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=32, bottomMargin=32)
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0F172A")
    accent_gold = colors.HexColor("#D97706")
    title_style = ParagraphStyle("ReceiptTitle", parent=styles["Heading1"], alignment=1, fontSize=18, textColor=colors.white, spaceAfter=2)
    subtitle_style = ParagraphStyle("ReceiptSub", parent=styles["Normal"], alignment=1, fontSize=8.5, textColor=colors.HexColor("#CBD5E1"))
    section_style = ParagraphStyle("SectionHead", parent=styles["Heading3"], fontSize=10.5, textColor=navy, spaceBefore=12, spaceAfter=6)
    normal = styles["Normal"]

    elements = []
    prop_meta = "  •  ".join(filter(None, [prop.address, prop.city, prop.state, f"Ph: {prop.phone}" if prop.phone else None, f"GSTIN: {prop.gstin}" if prop.gstin else None]))
    banner_rows = [[Paragraph(f"<b>{prop.name}</b>", title_style)]]
    if prop_meta:
        banner_rows.append([Paragraph(prop_meta, subtitle_style)])
    banner = Table(banner_rows, colWidths=[7.2 * inch])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("TOPPADDING", (0, 0), (-1, 0), 14),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 14),
        ("LEFTPADDING", (0, 0), (-1, -1), 16),
        ("RIGHTPADDING", (0, 0), (-1, -1), 16),
        ("LINEBELOW", (0, -1), (-1, -1), 3, accent_gold),
    ]))
    elements.append(banner)
    elements.append(Spacer(1, 0.14 * inch))
    elements.append(Paragraph("<b>RESERVATION &amp; PAYMENT RECEIPT</b>", ParagraphStyle("SubH", parent=styles["Heading2"], alignment=1, fontSize=11.5, textColor=navy)))
    elements.append(Spacer(1, 0.12 * inch))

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

    if folio_items:
        elements.append(Paragraph("Folio Charges Breakdown", section_style))
        fi_rows = [["Type", "Description", "Qty", "Unit Price", "Amount"]]
        for fi in folio_items:
            fi_type = getattr(fi, "item_type", None) or fi.source_module or "Other"
            qty_val = Decimal(str(getattr(fi, "quantity", None) or 1))
            amt_val = Decimal(str(fi.amount or 0))
            unit_val = Decimal(str(getattr(fi, "unit_price", None) or 0))
            if unit_val == 0 and qty_val > 0:
                unit_val = (amt_val / qty_val).quantize(Decimal("0.01"))
            fi_rows.append([
                str(fi_type),
                str(fi.description or ""),
                f"{qty_val:.2f}",
                f"INR {unit_val:.2f}",
                f"INR {amt_val:.2f}",
            ])
        fi_table = Table(fi_rows, colWidths=[1.3 * inch, 2.7 * inch, 0.7 * inch, 1.1 * inch, 1.2 * inch])
        fi_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements.append(fi_table)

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

    elements.append(Spacer(1, 0.35 * inch))
    sig_table = Table([["Guest Signature", "Authorized Signatory / Front Desk"]], colWidths=[3.6 * inch, 3.6 * inch])
    sig_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#475569")),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("LINEABOVE", (0, 0), (0, 0), 0.6, colors.HexColor("#CBD5E1")),
        ("LINEABOVE", (1, 0), (1, 0), 0.6, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sig_table)
    elements.append(Spacer(1, 0.18 * inch))
    elements.append(Paragraph("Thank you for choosing us! Powered by SirfBill Hotel • Computer-generated receipt.", ParagraphStyle("FooterNote", parent=styles["Normal"], alignment=1, fontSize=8, textColor=colors.HexColor("#475569"))))

    doc.build(elements)
    return f"/uploads/receipts/{filename}"


def generate_banquet_receipt_pdf(prop, hall, booking, payments) -> str:
    """Generate a PDF quotation/receipt for a banquet event booking and return its /uploads URL."""
    receipts_dir = os.path.join("uploads", "receipts")
    os.makedirs(receipts_dir, exist_ok=True)
    code = booking.booking_code or str(booking.id)[:8].upper()
    filename = f"banquet_{code}_{uuid.uuid4().hex[:6]}.pdf"
    file_path = os.path.join(receipts_dir, filename)

    doc = SimpleDocTemplate(file_path, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("BanquetTitle", parent=styles["Heading1"], alignment=1, fontSize=16, spaceAfter=4)
    subtitle_style = ParagraphStyle("BanquetSub", parent=styles["Normal"], alignment=1, fontSize=9, textColor=colors.grey)
    section_style = ParagraphStyle("BanquetSec", parent=styles["Heading3"], fontSize=11, spaceBefore=10, spaceAfter=6)

    elements = []
    if prop:
        elements.append(Paragraph(f"<b>{prop.name}</b>", title_style))
        prop_meta = " | ".join(filter(None, [prop.address, prop.city, prop.state, f"Phone: {prop.phone}" if prop.phone else None, f"GSTIN: {prop.gstin}" if prop.gstin else None]))
        if prop_meta:
            elements.append(Paragraph(prop_meta, subtitle_style))
    elements.append(Spacer(1, 0.16 * inch))
    elements.append(Paragraph("<b>BANQUET &amp; EVENT QUOTATION / RECEIPT</b>", ParagraphStyle("BanquetSubH", parent=styles["Heading2"], alignment=1, fontSize=12)))
    elements.append(Spacer(1, 0.14 * inch))

    days_cnt = getattr(booking, "days_count", None) or 1
    end_dt = getattr(booking, "event_end_date", None) or booking.event_date
    date_label = f"{booking.event_date} to {end_dt} ({days_cnt} days)" if days_cnt > 1 else str(booking.event_date)
    time_slot = f"{booking.start_time or '-'} to {booking.end_time or '-'}" if (booking.start_time or booking.end_time) else "-"
    meta_rows = [
        ["Booking Code:", code, "Event Type:", booking.event_type],
        ["Event Title:", booking.event_title or f"{booking.client_name} ({booking.event_type})", "Event Dates:", date_label],
        ["Hall / Venue:", hall.name if hall else "N/A", "Time Slot:", time_slot],
        ["Client Name:", booking.client_name, "Phone:", booking.client_phone],
        ["Guests:", str(booking.expected_guests or 50), "Status:", f"{booking.status} ({booking.payment_status or 'Pending'})"],
    ]
    meta_table = Table(meta_rows, colWidths=[1.15 * inch, 2.35 * inch, 1.15 * inch, 2.35 * inch])
    meta_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.whitesmoke),
    ]))
    elements.append(meta_table)

    elements.append(Paragraph("Pricing &amp; Quotation Breakdown", section_style))
    hall_rent = Decimal(str(booking.hall_rent or 0))
    catering = Decimal(str(booking.catering_amount or 0))
    decoration = Decimal(str(booking.decoration_amount or 0))
    additional = Decimal(str(booking.additional_services or 0))
    discount = Decimal(str(booking.discount_amount or 0))
    disc_pct = Decimal(str(booking.discount_percentage or 0))
    tax = Decimal(str(booking.tax_amount or 0))
    total_q = Decimal(str(booking.total_quotation or 0))
    adv_paid = Decimal(str(booking.advance_paid or 0))
    bal_due = Decimal(str(booking.balance_due if booking.balance_due is not None else max(total_q - adv_paid, Decimal("0.00"))))

    disc_label = f"Discount ({disc_pct:.1f}%)" if disc_pct > 0 else "Discount"
    hall_label = f"Hall Rent ({days_cnt} days)" if days_cnt > 1 else "Hall Rent"
    charge_rows = [
        ["Description", "Amount"],
        [hall_label, f"INR {hall_rent:.2f}"],
        ["Catering", f"INR {catering:.2f}"],
        ["Decoration", f"INR {decoration:.2f}"],
        ["Additional Services / Packages", f"INR {additional:.2f}"],
        [disc_label, f"- INR {discount:.2f}"],
        ["Taxes", f"INR {tax:.2f}"],
        ["Total Quotation", f"INR {total_q:.2f}"],
        ["Advance / Payments Received", f"INR {adv_paid:.2f}"],
        ["Remaining Balance Due", f"INR {bal_due:.2f}"],
    ]
    charge_table = Table(charge_rows, colWidths=[4.8 * inch, 2.2 * inch])
    charge_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("FONTNAME", (0, 7), (-1, 7), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(charge_table)

    if payments:
        elements.append(Paragraph("Payment Transactions", section_style))
        pay_rows = [["Date", "Mode", "Reference", "Amount"]]
        for p in payments:
            pay_rows.append([
                p.paid_at.strftime("%Y-%m-%d %H:%M") if p.paid_at else "-",
                p.mode or "-",
                p.reference_no or "-",
                f"INR {Decimal(str(p.amount)):.2f}",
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
    elements.append(Paragraph("Thank you for choosing us. This is a computer-generated quotation &amp; receipt.", subtitle_style))
    doc.build(elements)
    return f"/uploads/receipts/{filename}"
