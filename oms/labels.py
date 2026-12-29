"""A5 parcel label on the left half of landscape A4; durable local print queue."""
import json
import io
import re
import subprocess
import uuid
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle


def migrate(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS print_jobs (
      order_id INTEGER PRIMARY KEY REFERENCES orders(id),
      state TEXT NOT NULL DEFAULT 'queued', spool_id TEXT, message TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    if 'batch_id' not in {r[1] for r in conn.execute('PRAGMA table_info(print_jobs)')}:
        conn.execute('ALTER TABLE print_jobs ADD COLUMN batch_id TEXT')
        conn.execute("UPDATE print_jobs SET state='ready',message='Ready for batch printing' WHERE state='queued'")
    if 'marked_printed' not in {r[1] for r in conn.execute('PRAGMA table_info(print_jobs)')}:
        conn.execute('ALTER TABLE print_jobs ADD COLUMN marked_printed INTEGER NOT NULL DEFAULT 0')
        conn.execute("UPDATE print_jobs SET marked_printed=1 WHERE batch_id IS NOT NULL OR state='spooled'")
    conn.commit()


def enqueue(conn, order_id):
    conn.execute("INSERT OR IGNORE INTO print_jobs(order_id,state,message) VALUES(?,'ready','Ready for batch printing')",(order_id,))


SITE='https://printpro3d.lk'
# Catalogue titles use inch marks that Helvetica cannot draw.
INCH_MARKS=str.maketrans({'\u2033':'"','\u2032':"'"})


def draw_label(c, order, sender):
    """Black-only A5 waybill: who and where first, then money, then our own details."""
    left=10*mm; right=138*mm; width=right-left
    ref='PP3D-%06d'%order['order_id']
    def text(value,x,y,size=11,bold=False,align='left'):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica',size)
        {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x,y,str(value))
    def block(parts,x,top,w,h,smallest=8):
        """Draw (text, size, bold) parts, shrinking them together until they fit."""
        for value,_,_ in parts:
            # Fail visibly rather than silently replacing unsupported glyphs.
            value.encode('cp1252')
        largest=max(size for _,size,_ in parts);scale=1.0
        while largest*scale>=smallest:
            drawn=[]
            for value,size,bold in parts:
                style=ParagraphStyle('label',fontName='Helvetica-Bold' if bold else 'Helvetica',fontSize=size*scale,leading=size*scale*1.25,splitLongWords=1)
                p=Paragraph(escape(value).replace('\n','<br/>'),style)
                drawn.append((p,p.wrap(w,h)[1]))
            if sum(used for _,used in drawn)<=h:
                y=top
                for p,used in drawn:
                    p.drawOn(c,x,y-used);y-=used
                return
            scale-=0.05
        raise ValueError('Text is too long for the label; shorten the address or item description.')
    def clean(value):return str(value or '').translate(INCH_MARKS).strip()
    def phone(value):
        digits=clean(value)
        return digits[:3]+' '+digits[3:6]+' '+digits[6:] if re.fullmatch(r'0\d{9}',digits) else digits

    c.setLineWidth(1.2)
    c.rect(6*mm,7*mm,136*mm,196*mm)
    # Brand and order number
    c.rect(6*mm,187*mm,136*mm,16*mm,fill=1)
    c.setFillColorRGB(1,1,1)
    text('PRINTPRO3D',left,192*mm,23,True)
    text(ref,right,192*mm,16,True,'right')
    c.setFillColorRGB(0,0,0)
    # Recipient
    text('DELIVER TO',left,180.5*mm,9,True)
    block([(clean(order['name']),18,True),(clean(order['address']),14,False),(clean(order['city']),17,True)],left,178*mm,width,47*mm,9)
    text('TEL',left,121*mm,10,True)
    text(phone(order['phone']),left+11*mm,120*mm,21,True)
    # Money
    c.rect(6*mm,98*mm,136*mm,17*mm)
    c.rect(6*mm,98*mm,32*mm,17*mm,fill=1)
    c.setFillColorRGB(1,1,1);text('COD',22*mm,103*mm,22,True,'center');c.setFillColorRGB(0,0,0)
    text('Rs. '+format(order['cod_cents']/100,',.2f'),43*mm,103*mm,24,True)
    if not order['cod_cents']:text('Nothing to collect',right,104*mm,11,True,'right')
    # Contents
    block([(clean(str(order['quantity'])+' x '+order['product']),11,False)],left,96*mm,width,11*mm,7)
    # Space for the courier's own sticker
    c.saveState();c.setLineWidth(0.8);c.setDash(4,3)
    c.rect(left,53*mm,width,30*mm);c.restoreState()
    text('COURIER TRACKING STICKER',left+3*mm,55.5*mm,8)
    # Sender, order barcode and shop
    c.line(6*mm,49*mm,142*mm,49*mm)
    text('FROM',left,43.5*mm,9,True)
    block([(clean(sender['name']),11,True),(', '.join(line.strip(' ,') for line in clean(sender['address']).splitlines() if line.strip(' ,'))+'\nTel '+phone(sender['phone']),10,False)],left,42*mm,84*mm,17*mm,7)
    barcode=code128.Code128(ref,barHeight=10*mm,barWidth=0.32*mm)
    # Code128 adds its own quiet zone, so step back to line the bars up with the text.
    barcode.drawOn(c,left-barcode.lquiet,14.5*mm)
    text(ref,left,10*mm,10,True)
    side=30*mm
    code=qr.QrCodeWidget(SITE,barLevel='M',barBorder=2)
    x0,y0,x1,y1=code.getBounds()
    drawing=Drawing(side,side,transform=[side/(x1-x0),0,0,side/(y1-y0),0,0]);drawing.add(code)
    renderPDF.draw(drawing,c,107*mm,17*mm)
    text('printpro3d.lk',122*mm,12.5*mm,12,True,'center')


def render_batch(orders, sender, target):
    c=canvas.Canvas(target if hasattr(target,'write') else str(target),pagesize=landscape(A4))
    c.setTitle('PRINTPRO3D paired parcel labels')
    for index,order in enumerate(orders):
        c.saveState()
        c.translate((index%2)*148.5*mm,0)
        draw_label(c,order,sender)
        c.restoreState()
        if index%2==1 or index==len(orders)-1:
            c.saveState();c.setDash(3,3)
            c.line(148.5*mm,5*mm,148.5*mm,205*mm)
            c.restoreState();c.showPage()
    c.save()


def render_label(order,sender,target):
    render_batch([order],sender,target)


def load_settings(root):
    return json.loads((Path(root)/'printing.json').read_text())


def preview_label(order, root):
    output=io.BytesIO()
    render_label(order,load_settings(root)['sender'],output)
    output.seek(0)
    return output


def queue_batch(conn, order_ids):
    ids=sorted(set(order_ids))
    if not ids or len(ids)>200:
        raise ValueError('Select between 1 and 200 labels.')
    marks=','.join('?' for _ in ids)
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        rows=conn.execute(f'SELECT order_id,state FROM print_jobs WHERE order_id IN ({marks})',ids).fetchall()
        if len(rows)!=len(ids) or any(row['state'] not in ('ready','spooled','manual','failed','needs_review') for row in rows):
            raise ValueError('Some selected labels are still being sent to the printer. Refresh and try again.')
        batch=uuid.uuid4().hex
        conn.execute(f"UPDATE print_jobs SET batch_id=?,state='queued',spool_id=NULL,marked_printed=1,message='Batch queued for HP printing' WHERE order_id IN ({marks})",[batch]+ids)
        return batch


def print_one(conn, root, runner=subprocess.run):
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        first=conn.execute("SELECT order_id,batch_id FROM print_jobs WHERE state='queued' ORDER BY created_at,order_id LIMIT 1").fetchone()
        if not first:return False
        batch=first['batch_id'] or uuid.uuid4().hex
        if first['batch_id']:
            rows=conn.execute("SELECT order_id FROM print_jobs WHERE batch_id=? AND state='queued' ORDER BY order_id",(batch,)).fetchall()
            ids=[r['order_id'] for r in rows]
        else:ids=[first['order_id']]
        marks=','.join('?' for _ in ids)
        conn.execute(f"UPDATE print_jobs SET state='rendering',batch_id=?,message='Preparing paired A4 labels' WHERE order_id IN ({marks})",[batch]+ids)
    def status(state,message,spool=None):
        with conn:conn.execute(f'UPDATE print_jobs SET state=?,message=?,spool_id=? WHERE order_id IN ({marks})',[state,message,spool]+ids)
    try:
        settings=json.loads((Path(root)/'printing.json').read_text())
        orders=[dict(conn.execute('SELECT l.*,o.id AS order_id FROM orders o JOIN leads l ON l.id=o.lead_id WHERE o.id=?',(oid,)).fetchone()) for oid in ids]
        folder=Path(root)/'labels';folder.mkdir(exist_ok=True)
        target=folder/f'batch-{batch}.pdf'
        render_batch(orders,settings['sender'],target)
        for order in orders:render_label(order,settings['sender'],folder/f"{order['order_id']}.pdf")
    except Exception:
        status('failed','Batch could not be prepared. Check sender settings, unsupported characters and text length.')
        return True
    status('sending','Sending batch once to printer')
    try:
        result=runner(['/usr/bin/lp','-d',settings['printer'],'-n','1','-o','media=A4','-o','PageSize=A4','-o','orientation-requested=4','-o','fit-to-page','-o','number-up=1','-o','sides=one-sided',str(target)],capture_output=True,text=True,timeout=25)
        match=re.search(r'request id is (\S+)',result.stdout)
        if result.returncode or not match:raise RuntimeError('Unknown print response')
    except Exception:
        status('needs_review','Print result uncertain. Check printer queue before requesting another copy.')
    else:
        status('spooled','Sent to HP printer. Check paper output before scanning.',match.group(1))
    return True
