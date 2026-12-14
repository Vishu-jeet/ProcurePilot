from pathlib import Path
p=Path('app/models.py'); s=p.read_text(); s=s.replace('    notes: Mapped[str] = mapped_column(Text, default="")\n    created_at:', '''    notes: Mapped[str] = mapped_column(Text, default="")
    email_status: Mapped[str] = mapped_column(String(30), default="not_sent")
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    supplier_confirmation: Mapped[str] = mapped_column(String(30), default="not_requested")
    supplier_confirmation_note: Mapped[str] = mapped_column(Text, default="")
    tracking_status: Mapped[str] = mapped_column(String(30), default="not_dispatched")
    tracking_number: Mapped[str] = mapped_column(String(120), default="")
    expected_delivery_date: Mapped[str] = mapped_column(String(40), default="")
    dispatch_date: Mapped[str] = mapped_column(String(40), default="")
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at:''')
p.write_text(s)

p=Path('app/main.py'); s=p.read_text()
s=s.replace('import csv, io', 'import csv, io, smtplib, urllib.parse, json\nfrom email.message import EmailMessage\nfrom datetime import timedelta')
# migration additions
needle='''    additions = {"products": {"brand":"VARCHAR(80) DEFAULT \'\'", "model":"VARCHAR(120) DEFAULT \'\'", "processor":"VARCHAR(100) DEFAULT \'\'", "ram_gb":"INTEGER DEFAULT 0", "storage_gb":"INTEGER DEFAULT 0", "storage_type":"VARCHAR(30) DEFAULT \'\'", "warranty_months":"INTEGER DEFAULT 0"}, "supplier_offers": {"supplier_sku":"VARCHAR(80) DEFAULT \'\'", "warranty_months":"INTEGER DEFAULT 0", "quote_notes":"TEXT DEFAULT \'\'"}}'''
repl='''    additions = {"products": {"brand":"VARCHAR(80) DEFAULT \'\'", "model":"VARCHAR(120) DEFAULT \'\'", "processor":"VARCHAR(100) DEFAULT \'\'", "ram_gb":"INTEGER DEFAULT 0", "storage_gb":"INTEGER DEFAULT 0", "storage_type":"VARCHAR(30) DEFAULT \'\'", "warranty_months":"INTEGER DEFAULT 0"}, "supplier_offers": {"supplier_sku":"VARCHAR(80) DEFAULT \'\'", "warranty_months":"INTEGER DEFAULT 0", "quote_notes":"TEXT DEFAULT \'\'"}, "purchase_orders": {"email_status":"VARCHAR(30) DEFAULT 'not_sent'", "email_sent_at":"DATETIME", "supplier_confirmation":"VARCHAR(30) DEFAULT 'not_requested'", "supplier_confirmation_note":"TEXT DEFAULT ''", "tracking_status":"VARCHAR(30) DEFAULT 'not_dispatched'", "tracking_number":"VARCHAR(120) DEFAULT ''", "expected_delivery_date":"VARCHAR(40) DEFAULT ''", "dispatch_date":"VARCHAR(40) DEFAULT ''", "delivered_at":"DATETIME"}}'''
if needle not in s: print('migration needle missing')
else: s=s.replace(needle,repl)
# order dict
old='''return {"id":o.id,"po_number":o.po_number,"supplier":o.supplier.name,"supplier_id":o.supplier_id,"status":o.status,"total_amount":o.total_amount,"expected_delivery":o.expected_delivery,"notes":o.notes,"created_at":o.created_at.isoformat() if o.created_at else "","items":'''
new='''return {"id":o.id,"po_number":o.po_number,"supplier":o.supplier.name,"supplier_id":o.supplier_id,"supplier_email":o.supplier.email,"supplier_phone":o.supplier.phone,"status":o.status,"total_amount":o.total_amount,"expected_delivery":o.expected_delivery,"notes":o.notes,"email_status":o.email_status,"email_sent_at":o.email_sent_at.isoformat() if o.email_sent_at else "","supplier_confirmation":o.supplier_confirmation,"supplier_confirmation_note":o.supplier_confirmation_note,"tracking_status":o.tracking_status,"tracking_number":o.tracking_number,"expected_delivery_date":o.expected_delivery_date,"dispatch_date":o.dispatch_date,"delivered_at":o.delivered_at.isoformat() if o.delivered_at else "","created_at":o.created_at.isoformat() if o.created_at else "","items":'''
if old not in s: print('orderdict missing')
else:s=s.replace(old,new)
# append endpoints before activity
marker='@app.get("/api/activity")'
endpoints=r'''
def _po_email_content(order):
    lines=[f"Purchase Order: {order.po_number}",f"Supplier: {order.supplier.name}",f"Expected delivery: {order.expected_delivery_date or order.expected_delivery or 'As agreed'}","","Items:"]
    for item in order.items:
        lines.append(f"- {item.product.name} | Qty {item.quantity} | INR {item.unit_price:,.2f} each | INR {item.quantity*item.unit_price:,.2f}")
    lines += ["",f"Total: INR {order.total_amount:,.2f}","Please confirm acceptance, stock availability and expected dispatch/delivery date.","Regards,","ProcurePilot Procurement Team"]
    return "\n".join(lines)

def _po_pdf_bytes(order):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table
    b=io.BytesIO(); doc=SimpleDocTemplate(b,pagesize=A4); st=getSampleStyleSheet()
    story=[Paragraph("PROCUREPILOT — PURCHASE ORDER",st['Title']),Paragraph(f"{order.po_number} | {order.supplier.name}",st['Heading2']),Spacer(1,8*mm)]
    rows=[["Product","Qty","Unit price","Line total"]]
    for i in order.items: rows.append([i.product.name,str(i.quantity),f"INR {i.unit_price:,.2f}",f"INR {i.quantity*i.unit_price:,.2f}"])
    rows.append(["","","TOTAL",f"INR {order.total_amount:,.2f}"])
    story += [Table(rows),Spacer(1,5*mm),Paragraph("Expected delivery: "+(order.expected_delivery_date or order.expected_delivery or "As agreed"),st['BodyText']),Paragraph("Please confirm acceptance and delivery schedule.",st['BodyText'])]
    doc.build(story); return b.getvalue()

@app.get("/api/orders/{oid}/communication-preview")
def communication_preview(oid:int, db:Session=Depends(get_db)):
    o=db.query(models.PurchaseOrder).options(joinedload(models.PurchaseOrder.supplier),joinedload(models.PurchaseOrder.items).joinedload(models.PurchaseOrderItem.product)).filter_by(id=oid).first()
    if not o: raise HTTPException(404,"Purchase order not found")
    return {"to":o.supplier.email,"subject":f"Purchase Order {o.po_number} — {o.supplier.name}","body":_po_email_content(o),"whatsapp_url":"https://wa.me/"+''.join(c for c in (o.supplier.phone or '') if c.isdigit())+"?text="+urllib.parse.quote(_po_email_content(o))}

@app.post("/api/orders/{oid}/send-email")
def send_po_email(oid:int, db:Session=Depends(get_db)):
    o=db.query(models.PurchaseOrder).options(joinedload(models.PurchaseOrder.supplier),joinedload(models.PurchaseOrder.items).joinedload(models.PurchaseOrderItem.product)).filter_by(id=oid).first()
    if not o: raise HTTPException(404,"Purchase order not found")
    if o.status not in ("approved",): raise HTTPException(409,"Approve the purchase order before emailing the supplier")
    if not o.supplier.email: raise HTTPException(400,"Supplier email address is missing. Edit supplier details first.")
    host=os.getenv("SMTP_HOST",""); port=int(os.getenv("SMTP_PORT","587")); username=os.getenv("SMTP_USERNAME",""); password=os.getenv("SMTP_PASSWORD",""); sender=os.getenv("SMTP_FROM",username)
    if not host or not sender: raise HTTPException(503,"Email is not configured. Add SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM to your .env file.")
    msg=EmailMessage(); msg["Subject"]=f"Purchase Order {o.po_number} — {o.supplier.name}"; msg["From"]=sender; msg["To"]=o.supplier.email; msg.set_content(_po_email_content(o)); msg.add_attachment(_po_pdf_bytes(o),maintype="application",subtype="pdf",filename=f"{o.po_number}.pdf")
    try:
        with smtplib.SMTP(host,port,timeout=25) as server:
            server.starttls(); server.login(username,password); server.send_message(msg)
    except Exception as exc:
        o.email_status="failed"; log(db,"Supplier email failed",f"{o.po_number}: {type(exc).__name__}"); db.commit(); raise HTTPException(502,"Email could not be sent. Check SMTP settings and supplier email address.")
    o.email_status="sent"; o.email_sent_at=datetime.now(timezone.utc); o.supplier_confirmation="awaiting"; log(db,"Purchase order emailed",f"{o.po_number} emailed to {o.supplier.email} with PDF attachment."); db.commit()
    return {"message":"Email accepted by the configured mail server","email_status":o.email_status,"email_sent_at":o.email_sent_at.isoformat()}

@app.post("/api/orders/{oid}/confirmation")
def update_supplier_confirmation(oid:int, payload:dict, db:Session=Depends(get_db)):
    o=db.get(models.PurchaseOrder,oid)
    if not o: raise HTTPException(404,"Purchase order not found")
    status=str(payload.get("status","awaiting"))
    if status not in ("awaiting","confirmed","declined","not_requested"): raise HTTPException(422,"Invalid supplier confirmation status")
    o.supplier_confirmation=status; o.supplier_confirmation_note=str(payload.get("note",""))[:2000]
    log(db,"Supplier confirmation updated",f"{o.po_number}: {status}. {o.supplier_confirmation_note}"); db.commit()
    return {"supplier_confirmation":o.supplier_confirmation,"note":o.supplier_confirmation_note}

@app.post("/api/orders/{oid}/tracking")
def update_order_tracking(oid:int, payload:dict, db:Session=Depends(get_db)):
    o=db.get(models.PurchaseOrder,oid)
    if not o: raise HTTPException(404,"Purchase order not found")
    status=str(payload.get("status",o.tracking_status))
    if status not in ("not_dispatched","confirmed","dispatched","in_transit","delayed","delivered"): raise HTTPException(422,"Invalid tracking status")
    o.tracking_status=status; o.tracking_number=str(payload.get("tracking_number",o.tracking_number))[:120]
    o.expected_delivery_date=str(payload.get("expected_delivery_date",o.expected_delivery_date))[:40]
    o.dispatch_date=str(payload.get("dispatch_date",o.dispatch_date))[:40]
    if status=="delivered": o.delivered_at=datetime.now(timezone.utc)
    log(db,"Delivery tracking updated",f"{o.po_number}: {status}; tracking {o.tracking_number or 'not provided'}. "); db.commit()
    return {"tracking_status":o.tracking_status,"tracking_number":o.tracking_number,"expected_delivery_date":o.expected_delivery_date}

'''
s=s.replace(marker,endpoints+marker)
# WhatsApp route data preview already gives url; no direct send endpoint required
p.write_text(s)
