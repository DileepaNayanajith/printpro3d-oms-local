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
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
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
FONTS=Path(__file__).parent/'data/fonts'
pdfmetrics.registerFont(TTFont('Waybill',FONTS/'Geist-Regular.ttf'))
pdfmetrics.registerFont(TTFont('Waybill-Bold',FONTS/'Geist-Bold.ttf'))
GLYPHS=pdfmetrics.getFont('Waybill').face.charToGlyph


def draw_care_icons(c,x,y):
    """Fragile glass and keep-dry umbrella, 9 mm tall, from the left edge x."""
    c.saveState();c.translate(x,y);c.scale(mm,mm)
    c.setLineWidth(0.55);c.setLineCap(1);c.setLineJoin(1)
    p=c.beginPath();p.moveTo(1,9);p.lineTo(6,9);p.curveTo(6,5.6,5.2,4.2,3.5,4.2);p.curveTo(1.8,4.2,1,5.6,1,9);p.close();c.drawPath(p)
    c.line(3.5,4.2,3.5,0.6);c.line(1.7,0.4,5.3,0.4)
    p=c.beginPath();p.moveTo(3.9,9);p.lineTo(3.1,7.6);p.lineTo(4,6.9);p.lineTo(3.4,5.8);c.drawPath(p)
    p=c.beginPath();p.moveTo(10,5);p.curveTo(10.3,10,17.7,10,18,5);p.curveTo(17.2,5.9,15.8,5.9,15.3,5)
    p.curveTo(14.7,5.9,13.3,5.9,12.7,5);p.curveTo(12.2,5.9,10.8,5.9,10,5);p.close();c.drawPath(p)
    p=c.beginPath();p.moveTo(14,5.6);p.lineTo(14,1.3);p.curveTo(14,0.1,12.2,0.1,12.2,1.3);c.drawPath(p)
    c.restoreState()


def draw_label(c, order, sender):
    """Black-only A5 waybill. The cash to collect is the one solid black area."""
    frame=6*mm; edge=142*mm; left=11*mm; right=137*mm; width=right-left; middle=75*mm
    ref='PP3D-%06d'%order['order_id']
    def text(value,x,y,size=11,bold=False,align='left'):
        c.setFont('Waybill-Bold' if bold else 'Waybill',size)
        {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x,y,str(value))
    def rule(y,thick=0.7):c.setLineWidth(thick);c.line(frame,y,edge,y)
    def clean(value):
        value=str(value or '').replace('\r','').replace('\t',' ').strip()
        value='\n'.join(line.strip() for line in value.split('\n') if line.strip())
        # Fail visibly rather than silently replacing unsupported glyphs.
        if any(ord(ch) not in GLYPHS for ch in value if ch!='\n'):raise ValueError('The label font cannot print some characters.')
        return value
    def block(parts,x,top,w,h,smallest=8):
        """Draw (text, size, bold) parts, shrinking them together until they fit."""
        largest=max(size for _,size,_ in parts);scale=1.0
        while largest*scale>=smallest:
            drawn=[]
            for value,size,bold in parts:
                style=ParagraphStyle('label',fontName='Waybill-Bold' if bold else 'Waybill',fontSize=size*scale,leading=size*scale*1.25,splitLongWords=1)
                p=Paragraph(escape(value).replace('\n','<br/>'),style)
                drawn.append((p,p.wrap(w,h)[1]))
            if sum(used for _,used in drawn)<=h:
                y=top
                for p,used in drawn:
                    p.drawOn(c,x,y-used);y-=used
                return
            scale-=0.05
        raise ValueError('Text is too long for the label; shorten the address or item description.')
    def phone(value):
        digits=clean(value)
        return digits[:3]+' '+digits[3:6]+' '+digits[6:] if re.fullmatch(r'0\d{9}',digits) else digits

    # Brand and order number
    text('PRINTPRO3D',left,190.5*mm,25,True)
    text('Order',right,197*mm,8.5,False,'right')
    text(ref,right,190.5*mm,15,True,'right')
    rule(185.5*mm,1.8)
    # Recipient: address, then the two things a rider looks for
    text('Deliver to',left,179.5*mm,8.5)
    block([(clean(order['name']),20,True),(clean(order['address']),15,False)],left,178*mm,width,36*mm,9)
    rule(140*mm)
    c.line(middle,122*mm,middle,140*mm)
    text('City',left,135*mm,8.5)
    block([(clean(order['city']),19,True)],left,133.5*mm,middle-left-3*mm,10.5*mm,7)
    text('Phone',middle+5*mm,135*mm,8.5)
    block([(phone(order['phone']),19,True)],middle+5*mm,133.5*mm,right-middle-5*mm,10.5*mm,7)
    # Money: solid black when the rider must collect, plain when not
    amount='Rs. '+format(order['cod_cents']/100,',.2f')
    if order['cod_cents']:
        c.rect(frame,101*mm,edge-frame,21*mm,fill=1,stroke=0)
        c.setFillColorRGB(1,1,1)
        text('COD',left,109.5*mm,20,True);text('Cash on delivery',left,104.7*mm,9)
        text(amount,right,107*mm,32,True,'right')
        c.setFillColorRGB(0,0,0)
    else:
        rule(122*mm);rule(101*mm)
        text('COD',left,109.5*mm,20,True);text('Nothing to collect',left,104.7*mm,9)
        text(amount,right,107*mm,32,True,'right')
    # Contents
    text('Contents',left,95.5*mm,8.5)
    block([(clean(str(order['quantity'])+' × '+order['product']),11.5,False)],left,94*mm,100*mm,11*mm,6.5)
    draw_care_icons(c,118.5*mm,86*mm)
    # Space for the courier's own sticker
    c.saveState();c.setLineWidth(0.8);c.setDash(3,3)
    c.roundRect(left,51*mm,width,30*mm,2.5*mm);c.restoreState()
    text('Courier tracking sticker here',(left+right)/2,65*mm,9,False,'center')
    # Sender, order barcode and shop
    rule(48*mm)
    text('From',left,42.5*mm,8.5)
    address=', '.join(line.strip(' ,') for line in clean(sender['address']).splitlines() if line.strip(' ,'))
    block([(clean(sender['name']),11,True),(address+'\n'+phone(sender['phone']),10,False)],left,41*mm,86*mm,15*mm,7)
    barcode=code128.Code128(ref,barHeight=10.5*mm,barWidth=0.34*mm)
    # Code128 adds its own quiet zone, so step back to line the bars up with the text.
    barcode.drawOn(c,left-barcode.lquiet,14.5*mm)
    text(ref,left,10*mm,9.5,True)
    side=30*mm;centre=right-13.5*mm
    code=qr.QrCodeWidget(SITE,barLevel='M',barBorder=2)
    x0,y0,x1,y1=code.getBounds()
    drawing=Drawing(side,side,transform=[side/(x1-x0),0,0,side/(y1-y0),0,0]);drawing.add(code)
    renderPDF.draw(drawing,c,centre-side/2,16.5*mm)
    text('printpro3d.lk',centre,11.5*mm,12,True,'center')
    # Frame last, so its corners stay clean over the black strip
    c.setLineWidth(1.4);c.roundRect(frame,7*mm,edge-frame,196*mm,3*mm)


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
