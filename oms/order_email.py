"""Customer order status mail. Durable event IDs; one email per order and status.

Resend (HTTPS) is preferred: Railway blocks SMTP below its Pro plan. Resend's
idempotency keys make retries safe. An uncertain SMTP send is never replayed.
"""
import json,os,re,time,sqlite3,smtplib,ssl,threading,urllib.error,urllib.request
from email.message import EmailMessage
from email.utils import formatdate
from flask import render_template,session,abort
from markupsafe import escape

STATUSES={'received':'Order received','awaiting_booking':'Order confirmed','booked':'Courier booking confirmed','packed':'Order packed','dispatched':'Parcel handed to courier','delivered':'Parcel delivered','collected':'Order collected'}
NOTES={
 'received':'We have your order and will contact you to confirm the details.',
 'awaiting_booking':'Your order is confirmed and we are getting it ready.',
 'booked':'Your parcel is registered with FDE and is being prepared for handover.',
 'packed':'Your order is packed and waiting to be handed over.',
 'dispatched':'Your parcel is with FDE and on its way to you.',
 'delivered':'FDE shows your parcel as delivered. If you have not received it, please contact us.',
 'collected':'Thank you for collecting your order.'}
OWNER_ALERT='new_order_alert'  # Outbox status for the shop owner's copy, never a customer email.
RESEND_TEST_SENDER='onboarding@resend.dev'  # Resend delivers from this only to its account owner.
SUPPORT='WhatsApp 072 127 2082'
def address(value):
 value=str(value or '').strip()
 return value if len(value)<=254 and re.fullmatch(r'[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]+',value) else ''
def from_data(data):
 value=address(data.get('email'))
 if value:return value
 match=re.search(r'(?:^|\n)\s*(?:customer\s+)?email\s*:\s*([^\s]+)',str(data.get('notes','')),re.I)
 return address(match[1]) if match else ''
def migrate(c):
 c.executescript('''
 CREATE TABLE IF NOT EXISTS order_email_contacts(lead_id INTEGER PRIMARY KEY REFERENCES leads(id),email TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS order_email_outbox(id INTEGER PRIMARY KEY,lead_id INTEGER NOT NULL,order_id INTEGER,status TEXT NOT NULL,tracking TEXT,email TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'queued',detail TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL DEFAULT (strftime('%s','now')),UNIQUE(lead_id,status));
 DROP TRIGGER IF EXISTS email_order_insert;
 CREATE TRIGGER email_order_insert AFTER INSERT ON orders
 BEGIN INSERT OR IGNORE INTO order_email_outbox(lead_id,order_id,status,tracking,email) SELECT NEW.lead_id,NEW.id,NEW.status,NEW.tracking,email FROM order_email_contacts WHERE lead_id=NEW.lead_id; END;
 DROP TRIGGER IF EXISTS email_order_update;
 CREATE TRIGGER email_order_update AFTER UPDATE OF status ON orders WHEN OLD.status!=NEW.status
 BEGIN INSERT OR IGNORE INTO order_email_outbox(lead_id,order_id,status,tracking,email) SELECT NEW.lead_id,NEW.id,NEW.status,NEW.tracking,email FROM order_email_contacts WHERE lead_id=NEW.lead_id AND NEW.status IN ('awaiting_booking','booked','packed','dispatched','collected'); END;
 -- Only customers already receiving updates hear about delivery, so the first
 -- courier refresh never mails old orders. NOT EXISTS is required here: the
 -- caller's INSERT OR REPLACE would override OR IGNORE and requeue the email.
 DROP TRIGGER IF EXISTS email_courier_delivered;
 CREATE TRIGGER email_courier_delivered AFTER INSERT ON fde_observations WHEN NEW.status='delivered'
 BEGIN INSERT INTO order_email_outbox(lead_id,order_id,status,tracking,email) SELECT o.lead_id,o.id,'delivered',o.tracking,k.email FROM orders o JOIN order_email_contacts k ON k.lead_id=o.lead_id
  WHERE replace(upper(o.tracking),'CCP','')=NEW.tracking AND EXISTS(SELECT 1 FROM order_email_outbox e WHERE e.lead_id=o.lead_id AND e.state='sent' AND e.status!='new_order_alert')
  AND NOT EXISTS(SELECT 1 FROM order_email_outbox e WHERE e.lead_id=o.lead_id AND e.status='delivered'); END;
 ''')
 columns={row[1] for row in c.execute('PRAGMA table_info(order_email_outbox)')}
 for name in ('attempts','next_attempt'):
  if name not in columns:c.execute(f'ALTER TABLE order_email_outbox ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0')
 # Retain explicit checkout email for future updates only; no historical mailing.
 for row in c.execute('SELECT w.lead_id,l.notes FROM website_orders w JOIN leads l ON l.id=w.lead_id').fetchall():
  email=from_data({'notes':row['notes']})
  if email:c.execute('INSERT OR IGNORE INTO order_email_contacts VALUES(?,?)',(row['lead_id'],email))
 c.commit()
def owner_address():
 return address(os.environ.get('OMS_OWNER_ALERT_EMAIL')) or address(os.environ.get('OMS_EMAIL_REPLY_TO'))
def remember(c,lead_id,data):
 owner=owner_address()
 if owner:c.execute('INSERT OR IGNORE INTO order_email_outbox(lead_id,status,email) VALUES(?,?,?)',(lead_id,OWNER_ALERT,owner))
 email=from_data(data)
 if email:
  c.execute('INSERT OR IGNORE INTO order_email_contacts VALUES(?,?)',(lead_id,email))
  c.execute("INSERT OR IGNORE INTO order_email_outbox(lead_id,status,email) VALUES(?,'received',?)",(lead_id,email))
def save_contact(c,lead_id,data):
 """Staff-entered order: keep or correct the address before the order is created."""
 email=from_data(data)
 if email:c.execute('INSERT INTO order_email_contacts VALUES(?,?) ON CONFLICT(lead_id) DO UPDATE SET email=excluded.email',(lead_id,email))
def contact(c,lead_id):
 row=c.execute('SELECT email FROM order_email_contacts WHERE lead_id=?',(lead_id,)).fetchone()
 return row[0] if row else ''
def provider():
 """'resend', 'smtp' or '' when sending is not configured."""
 if not address(os.environ.get('OMS_EMAIL_FROM')):return ''
 if os.environ.get('OMS_RESEND_API_KEY','').strip():return 'resend'
 return 'smtp' if all(os.environ.get(k) for k in ('OMS_SMTP_HOST','OMS_SMTP_USER','OMS_SMTP_PASSWORD')) else ''
def configured():return bool(provider())
def owner_only():
 """A Resend key alone is enough for owner alerts, before the domain is verified."""
 return not provider() and bool(os.environ.get('OMS_RESEND_API_KEY','').strip()) and bool(owner_address())
def owner_message(row):
 sender=address(os.environ.get('OMS_EMAIL_FROM')) or RESEND_TEST_SENDER;ref='WEB-%06d'%row['lead_id']
 total='Rs. {:,.2f}'.format((row['total_cents'] or 0)/100);bank=row['payment']=='bank'
 m=EmailMessage();m['From']=f'PRINTPRO3D OMS <{sender}>';m['To']=row['email']
 m['Subject']=f"New order {ref} · {total} · {'Bank transfer' if bank else 'Cash on delivery'}"
 m['Message-ID']=f"<oms-status-{row['id']}@{sender.split('@')[-1]}>";m['Date']=formatdate(localtime=False)
 facts=[('Order',ref),('Customer',row['name']),('Phone',row['phone']),('Address',f"{row['address']}, {row['city']}"),
  ('Items',row['product']),('Total',total),('Payment','Bank transfer, check the payment first' if bank else 'Cash on delivery'),('Notes',row['notes'])]
 host=os.environ.get('RAILWAY_PUBLIC_DOMAIN','').strip();link=f"https://{host}/leads/{row['lead_id']}" if host else ''
 m.set_content('New website order.\n\n'+''.join(f'{k}: {v}\n' for k,v in facts)+(f'\nOpen in OMS: {link}\n' if link else ''))
 cells=''.join(f'<tr><td style="padding:6px 16px 6px 0;color:#686868;vertical-align:top">{escape(k)}</td><td style="padding:6px 0;white-space:pre-line">{escape(v)}</td></tr>' for k,v in facts)
 button=f'<p style="margin:20px 0 0"><a href="{escape(link)}" style="display:inline-block;background:#111111;color:#ffffff;text-decoration:none;padding:12px 20px;border-radius:6px">Open in OMS</a></p>' if link else ''
 m.add_alternative(f'<!doctype html><html lang="en"><body style="margin:0;padding:24px 16px;font-family:Arial,Helvetica,sans-serif;color:#111111;font-size:15px;line-height:1.5"><h1 style="margin:0 0 12px;font-size:20px">New website order</h1><table role="presentation" style="border-collapse:collapse">{cells}</table>{button}</body></html>',subtype='html')
 return m
def message(row):
 if row['status']==OWNER_ALERT:return owner_message(row)
 sender=address(os.environ['OMS_EMAIL_FROM']);ref=('PP3D-%06d'%row['order_id']) if row['order_id'] else ('WEB-%06d'%row['lead_id'])
 title,note=STATUSES[row['status']],NOTES[row['status']]
 m=EmailMessage();m['From']=f'PRINTPRO3D <{sender}>';m['To']=row['email']
 reply=address(os.environ.get('OMS_EMAIL_REPLY_TO'))
 if reply:m['Reply-To']=reply
 m['Subject']=f"PRINTPRO3D · {title} · {ref}"
 m['Message-ID']=f"<oms-status-{row['id']}@{sender.split('@')[-1]}>";m['Date']=formatdate(localtime=False)
 facts=[('Order',ref),('Items',row['product'])]
 if row['tracking']:facts.append(('Tracking ID',row['tracking']))
 body=f"Hi {row['name']},\n\n{title}.\n{note}\n\n"+''.join(f'{k}: {v}\n' for k,v in facts)
 if row['tracking']:body+='Track at https://www.fdedomestic.com\n'
 body+=f'\nQuestions? {SUPPORT}\n\nThank you for choosing PRINTPRO3D!\nhttps://printpro3d.lk\n'
 m.set_content(body)
 cells=''.join(f'<tr><td style="padding:8px 16px 8px 0;color:#686868;vertical-align:top">{escape(k)}</td><td style="padding:8px 0;font-weight:600">{escape(v)}</td></tr>' for k,v in facts)
 track='<p style="margin:24px 0 0"><a href="https://www.fdedomestic.com" style="display:inline-block;background:#111111;color:#ffffff;text-decoration:none;padding:12px 20px;border-radius:6px">Track on FDE</a></p>' if row['tracking'] else ''
 m.add_alternative(f'''<!doctype html><html lang="en"><body style="margin:0;background:#f7f7f5;font-family:Arial,Helvetica,sans-serif;color:#111111;font-size:15px;line-height:1.5">
<div style="max-width:520px;margin:0 auto;padding:32px 16px"><p style="margin:0 0 16px;font-weight:700;letter-spacing:1px">PRINTPRO3D</p>
<div style="background:#ffffff;border:1px solid #e7e7e7;border-radius:8px;padding:24px"><h1 style="margin:0 0 16px;font-size:22px;line-height:1.3">{escape(title)}</h1>
<p style="margin:0 0 16px">Hi {escape(row['name'])},<br>{escape(note)}</p><table role="presentation" style="border-collapse:collapse;font-size:14px">{cells}</table>{track}</div>
<p style="margin:16px 0 0;color:#686868;font-size:13px">Questions? {SUPPORT}<br><a href="https://printpro3d.lk" style="color:#686868">printpro3d.lk</a></p></div></body></html>''',subtype='html')
 return m

class Retry(Exception):pass
class Rejected(Exception):pass
def send_smtp(mail,key):
 host=os.environ['OMS_SMTP_HOST'];port=int(os.environ.get('OMS_SMTP_PORT','587'));context=ssl.create_default_context()
 with smtplib.SMTP(host,port,timeout=25) as smtp:
  smtp.ehlo();smtp.starttls(context=context);smtp.ehlo();smtp.login(os.environ['OMS_SMTP_USER'],os.environ['OMS_SMTP_PASSWORD']);smtp.send_message(mail)
def send_resend(mail,key):
 """Resend drops a repeated key for 24 hours, matching the outbox age limit."""
 data=dict([('from',str(mail['From'])),('to',[str(mail['To'])]),('subject',str(mail['Subject'])),
  ('text',mail.get_body(('plain',)).get_content()),('html',mail.get_body(('html',)).get_content())])
 if mail['Reply-To']:data['reply_to']=str(mail['Reply-To'])
 request=urllib.request.Request('https://api.resend.com/emails',data=json.dumps(data).encode(),headers={
  'Authorization':'Bearer '+os.environ['OMS_RESEND_API_KEY'].strip(),'Content-Type':'application/json',
  'User-Agent':'printpro3d-oms/1.0','Idempotency-Key':key})
 try:
  with urllib.request.urlopen(request,timeout=25) as response:response.read()
 except urllib.error.HTTPError as exc:
  if exc.code==429 or exc.code>=500:raise Retry(f'Email service answered {exc.code}.') from None
  raise Rejected(f'Email service refused the message ({exc.code}). '+{401:'Check OMS_RESEND_API_KEY.',403:'Check the API key and that the sender domain is verified in Resend.'}.get(exc.code,'Check the address and sender settings.')) from None
 except OSError:raise Retry('Email service could not be reached.') from None

def send_one(c,transport=None):
 alerts_only=owner_only();kind='resend' if alerts_only else provider()
 if not kind:return False
 transport=transport or (send_resend if kind=='resend' else send_smtp);now=int(time.time())
 with c:
  c.execute('BEGIN IMMEDIATE')
  c.execute("UPDATE order_email_outbox SET state='stale',detail='Older than 24 hours; not sent automatically.' WHERE state='queued' AND created_at<?",(now-86400,))
  row=c.execute("SELECT e.*,l.name,l.product,l.phone,l.address,l.city,l.notes,w.payment,w.total_cents FROM order_email_outbox e JOIN leads l ON l.id=e.lead_id LEFT JOIN website_orders w ON w.lead_id=l.id WHERE e.state='queued' AND e.next_attempt<=? AND (? OR e.status=?) ORDER BY e.id LIMIT 1",(now,not alerts_only,OWNER_ALERT)).fetchone()
  if not row:return False
  c.execute("UPDATE order_email_outbox SET state='sending',attempts=attempts+1 WHERE id=?",(row['id'],))
 later=0
 try:
  transport(message(row),f"oms-status-{row['id']}-{row['created_at']}")
  state,detail='sent','Mail service accepted message; delivery is not confirmed.'
 except Retry as exc:later=now+min(3600,30*2**min(row['attempts'],7));state,detail='queued',f'{exc} Will try again automatically.'
 except Rejected as exc:state,detail='needs_review',str(exc)
 except Exception:state,detail='needs_review','Mail attempt failed or result uncertain. Review before resending.'
 with c:c.execute('UPDATE order_email_outbox SET state=?,detail=?,next_attempt=? WHERE id=?',(state,detail,later,row['id']))
 return True

def recover(c):
 """A restart mid-send: safe to repeat with Resend, uncertain with SMTP."""
 with c:
  if provider()=='resend' or owner_only():c.execute("UPDATE order_email_outbox SET state='queued' WHERE state='sending'")
  else:c.execute("UPDATE order_email_outbox SET state='needs_review',detail='Server restarted during send. Review before resending.' WHERE state='sending'")

def start(app):
 if not configured() and not owner_only():return
 with sqlite3.connect(app.config['DATABASE'],timeout=10) as c:recover(c)
 def work():
  while True:
   try:
    c=sqlite3.connect(app.config['DATABASE'],timeout=10);c.row_factory=sqlite3.Row
    try:send_one(c)
    finally:c.close()
   except Exception:app.logger.warning('Order email worker needs attention')
   time.sleep(5)
 threading.Thread(target=work,daemon=True,name='order-email').start()
def register(app,db):
 app.jinja_env.globals['order_email_contact']=lambda lead_id:contact(db(),lead_id)
 with app.app_context():migrate(db())
 @app.get('/email-updates')
 def email_updates():
  if session.get('role')!='admin':abort(403)
  return render_template('email_updates.html',configured=configured(),rows=db().execute('SELECT * FROM order_email_outbox ORDER BY id DESC LIMIT 100').fetchall())
