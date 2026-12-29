import os
import smtplib
import uuid
from email.message import EmailMessage
from decimal import Decimal
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer


def generate_po_pdf(prop, vendor, po) -> str:
    """Generate a printable Purchase Order PDF and return its /uploads URL."""
    po_dir = os.path.join("uploads", "purchase_orders")
    os.makedirs(po_dir, exist_ok=True)
    filename = f"po_{po.po_number}_{uuid.uuid4().hex[:6]}.pdf"
    file_path = os.path.join(po_dir, filename)

    doc = SimpleDocTemplate(file_path, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=32, bottomMargin=32)
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0F172A")
    accent = colors.HexColor("#2563EB")
    title_style = ParagraphStyle("POTitle", parent=styles["Heading1"], alignment=1, fontSize=17, textColor=colors.white, spaceAfter=2)
    sub_style = ParagraphStyle("POSub", parent=styles["Normal"], alignment=1, fontSize=8.5, textColor=colors.HexColor("#CBD5E1"))
    section_style = ParagraphStyle("POSection", parent=styles["Heading3"], fontSize=10.5, textColor=navy, spaceBefore=10, spaceAfter=6)

    elements = []
    prop_name = prop.name if prop else "Hotel Property"
    prop_meta = "  •  ".join(filter(None, [
        getattr(prop, "address", None),
        getattr(prop, "city", None),
        getattr(prop, "state", None),
        f"Ph: {prop.phone}" if getattr(prop, "phone", None) else None,
        f"GSTIN: {prop.gstin}" if getattr(prop, "gstin", None) else None,
    ]))
    banner_rows = [[Paragraph(f"<b>{prop_name}</b>", title_style)]]
    if prop_meta:
        banner_rows.append([Paragraph(prop_meta, sub_style)])
    banner = Table(banner_rows, colWidths=[7.2 * inch])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("TOPPADDING", (0, 0), (-1, 0), 14),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 14),
        ("LEFTPADDING", (0, 0), (-1, -1), 16),
        ("RIGHTPADDING", (0, 0), (-1, -1), 16),
        ("LINEBELOW", (0, -1), (-1, -1), 3, accent),
    ]))
    elements.append(banner)
    elements.append(Spacer(1, 0.14 * inch))
    elements.append(Paragraph("<b>PURCHASE ORDER</b>", ParagraphStyle("POHead", parent=styles["Heading2"], alignment=1, fontSize=12, textColor=navy)))
    elements.append(Spacer(1, 0.12 * inch))

    vendor_name = vendor.name if vendor else "N/A"
    vendor_gstin = getattr(vendor, "gstin", None) or "N/A"
    vendor_phone = getattr(vendor, "phone", None) or "N/A"
    vendor_addr = getattr(vendor, "address", None) or "N/A"

    meta_rows = [
        ["PO Number:", po.po_number, "Order Date:", str(po.order_date or "")],
        ["Expected Date:", str(po.expected_date or "N/A"), "Category:", po.category or "General"],
        ["Vendor Name:", vendor_name, "Vendor GSTIN:", vendor_gstin],
        ["Vendor Phone:", vendor_phone, "Status:", po.status or "Draft"],
        ["Vendor Address:", vendor_addr, "", ""],
    ]
    meta_table = Table(meta_rows, colWidths=[1.2 * inch, 2.4 * inch, 1.2 * inch, 2.4 * inch])
    meta_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.whitesmoke),
    ]))
    elements.append(meta_table)
    elements.append(Spacer(1, 0.14 * inch))
    elements.append(Paragraph("<b>Order Line Items</b>", section_style))

    item_rows = [["#", "Item Name", "Unit", "Qty", "Unit Price", "Tax %", "Line Total"]]
    subtotal = Decimal("0.00")
    total_tax = Decimal("0.00")
    for idx, it in enumerate(po.items or [], start=1):
        qty = Decimal(str(it.get("quantity", 0)))
        price = Decimal(str(it.get("unit_price", 0)))
        tax_rate = Decimal(str(it.get("tax_rate", 0)))
        line_sub = qty * price
        line_tax = line_sub * (tax_rate / Decimal("100"))
        line_tot = line_sub + line_tax
        subtotal += line_sub
        total_tax += line_tax
        item_rows.append([
            str(idx),
            str(it.get("item_name", "")),
            str(it.get("unit", "Pcs")),
            f"{qty:.2f}",
            f"{price:.2f}",
            f"{tax_rate:.1f}%",
            f"{line_tot:.2f}",
        ])

    grand_total = Decimal(str(po.total_amount or (subtotal + total_tax)))
    item_rows.append(["", "", "", "", "", "Subtotal:", f"{subtotal:.2f}"])
    item_rows.append(["", "", "", "", "", "Tax:", f"{total_tax:.2f}"])
    item_rows.append(["", "", "", "", "", "Grand Total:", f"{grand_total:.2f}"])

    items_table = Table(item_rows, colWidths=[0.4 * inch, 2.5 * inch, 0.7 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch, 1.0 * inch])
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ("INNERGRID", (0, 0), (-1, -4), 0.25, colors.whitesmoke),
        ("FONTNAME", (-2, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (-2, -3), (-1, -3), 0.5, colors.grey),
    ]))
    elements.append(items_table)

    if po.notes:
        elements.append(Spacer(1, 0.14 * inch))
        elements.append(Paragraph(f"<b>Notes:</b> {po.notes}", styles["Normal"]))

    doc.build(elements)
    return f"/uploads/purchase_orders/{filename}"


def send_po_email_with_pdf(
    vendor_email: str,
    prop_name: str,
    po_number: str,
    pdf_url: str,
) -> tuple[bool, Optional[str]]:
    """Send PO PDF to vendor_email via SMTP if configured; logs simulated send in dev."""
    smtp_host = os.getenv("SMTP_HOST")
    local_pdf = pdf_url.lstrip("/")
    if not smtp_host:
        print(f"[PO EMAIL DEV] Simulated sending PO {po_number} ({local_pdf}) to {vendor_email}", flush=True)
        return True, None

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASSWORD", "")
    from_email = os.getenv("SMTP_FROM_EMAIL", smtp_user or "noreply@sirfbill.com")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = f"Purchase Order {po_number} from {prop_name}"
    msg["From"] = from_email
    msg["To"] = vendor_email
    msg.set_content(
        f"Dear Vendor,\n\nPlease find attached Purchase Order {po_number} from {prop_name}.\n\nRegards,\n{prop_name}"
    )

    if os.path.exists(local_pdf):
        with open(local_pdf, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=f"{po_number}.pdf")

    with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
        if use_tls:
            server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
    return True, None


def send_plain_email(to_email: str, subject: str, body: str) -> None:
    """Send a plain-text email via configured SMTP; raises ValueError if SMTP is not configured."""
    smtp_host = os.getenv("SMTP_HOST")
    if not smtp_host:
        raise ValueError("SMTP is not configured on the server (SMTP_HOST is missing)")

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASSWORD", "")
    from_email = os.getenv("SMTP_FROM_EMAIL", smtp_user or "noreply@sirfbill.com")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_email
    msg["To"] = to_email
    msg.set_content(body)

    with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
        if use_tls:
            server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
