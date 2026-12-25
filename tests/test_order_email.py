import json,os,sqlite3,tempfile,unittest,urllib.error
from unittest.mock import patch
from oms import create_app,order_email
class EmailTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.app=create_app({'TESTING':True,'DATABASE':self.tmp.name+'/db','WEBSITE_TOKEN':'test'})
  self.client=self.app.test_client();self.c=sqlite3.connect(self.app.config['DATABASE']);self.c.row_factory=sqlite3.Row
 def tearDown(self):self.c.close();self.tmp.cleanup()
 def intake(self,**extra):
  data=dict(request_id='a'*24,name='Test',phone='0771234567',address='Street',city='Colombo',product='Rack',quantity=1,total_cents=200000,payment='cod',notes='');data.update(extra)
  return self.client.post('/api/website/orders',json=data,headers={'Authorization':'Bearer test'})
 def test_email_optional_and_invalid_header_rejected(self):
  self.assertEqual(self.intake(email='bad\r\nBcc: x@example.com').status_code,201)
  self.assertEqual(self.c.execute('SELECT count(*) FROM order_email_outbox').fetchone()[0],0)
 def test_events_deduplicate_and_capture_tracking(self):
  self.assertEqual(self.intake(notes='Email: buyer@example.com').status_code,201)
  self.intake(notes='Email: buyer@example.com')
  with self.c:
   self.c.execute("INSERT INTO orders(lead_id) VALUES(1)")
   self.c.execute("UPDATE orders SET status='booked',tracking='17770000' WHERE id=1")
   self.c.execute("UPDATE orders SET status='booked' WHERE id=1")
  rows=self.c.execute('SELECT * FROM order_email_outbox').fetchall()
  self.assertEqual(len(rows),3);self.assertEqual(rows[-1]['tracking'],'17770000')
 def test_uncertain_send_not_replayed(self):
  self.intake(email='buyer@example.com')
  with patch.dict(os.environ,{'OMS_SMTP_HOST':'smtp.example.com','OMS_SMTP_USER':'test','OMS_SMTP_PASSWORD':'test','OMS_EMAIL_FROM':'shop@example.com'}):
   calls=[]
   def fail(mail,key):calls.append(mail);raise TimeoutError()
   self.assertTrue(order_email.send_one(self.c,fail));self.assertFalse(order_email.send_one(self.c,fail));self.assertEqual(len(calls),1)
  self.assertEqual(self.c.execute('SELECT state FROM order_email_outbox').fetchone()[0],'needs_review')
 def test_not_configured_does_not_claim(self):
  self.intake(email='buyer@example.com')
  with patch.dict(os.environ,{},clear=True):self.assertFalse(order_email.send_one(self.c))
  self.assertEqual(self.c.execute('SELECT state FROM order_email_outbox').fetchone()[0],'queued')
 def test_migration_no_historical_messages(self):
  self.intake(notes='Email: buyer@example.com')
  with self.c:self.c.execute('DELETE FROM order_email_outbox')
  order_email.migrate(self.c)
  self.assertEqual(self.c.execute('SELECT count(*) FROM order_email_outbox').fetchone()[0],0)
 RESEND={'OMS_RESEND_API_KEY':'re_test','OMS_EMAIL_FROM':'orders@example.com'}
 def states(self):return {r['status']:r['state'] for r in self.c.execute('SELECT status,state FROM order_email_outbox')}
 def deliver(self):
  with self.c:self.c.execute("INSERT OR REPLACE INTO fde_observations VALUES('17770000','delivered','x',1)")
 def test_delivered_once_and_only_after_an_earlier_update(self):
  self.intake(email='buyer@example.com')
  with self.c:
   self.c.execute('INSERT INTO orders(lead_id) VALUES(1)')
   self.c.execute("UPDATE orders SET status='dispatched',tracking='CCP17770000' WHERE id=1")
  self.deliver();self.assertNotIn('delivered',self.states())
  with patch.dict(os.environ,self.RESEND,clear=True):
   while order_email.send_one(self.c,lambda mail,key:None):pass
   self.deliver();self.assertEqual(self.states()['delivered'],'queued')
   while order_email.send_one(self.c,lambda mail,key:None):pass
  self.deliver();self.assertEqual(self.states()['delivered'],'sent')
 def test_resend_request_and_message(self):
  self.intake(email='buyer@example.com',name='<b>Sam</b>')
  seen=[]
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self):return b'{}'
  with patch.dict(os.environ,self.RESEND,clear=True),patch('urllib.request.urlopen',lambda q,timeout:seen.append(q) or Response()):
   self.assertTrue(order_email.send_one(self.c))
  data=json.loads(seen[0].data)
  self.assertEqual(data['to'],['buyer@example.com']);self.assertEqual(data['from'],'PRINTPRO3D <orders@example.com>')
  self.assertIn('WEB-000001',data['subject']);self.assertIn('Order received',data['text'])
  self.assertNotIn('<b>Sam',data['html']);self.assertTrue(seen[0].get_header('Idempotency-key'))
  self.assertEqual(self.states(),{'received':'sent'})
 def test_temporary_failure_retries_and_refusal_does_not(self):
  self.intake(email='buyer@example.com')
  def answer(code):
   def call(q,timeout):raise urllib.error.HTTPError(q.full_url,code,'x',{},None)
   return patch('urllib.request.urlopen',call)
  with patch.dict(os.environ,self.RESEND,clear=True):
   with answer(503):self.assertTrue(order_email.send_one(self.c));self.assertFalse(order_email.send_one(self.c))
   self.assertEqual(self.states(),{'received':'queued'})
   with self.c:self.c.execute('UPDATE order_email_outbox SET next_attempt=0')
   with answer(403):self.assertTrue(order_email.send_one(self.c))
  self.assertEqual(self.states(),{'received':'needs_review'})
 def test_restart_mid_send(self):
  self.intake(email='buyer@example.com')
  for env,state in ((self.RESEND,'queued'),({},'needs_review')):
   with self.c:self.c.execute("UPDATE order_email_outbox SET state='sending'")
   with patch.dict(os.environ,env,clear=True):order_email.recover(self.c)
   self.assertEqual(self.states(),{'received':state})
 def staff_order(self,**extra):
  self.client.get('/')
  with self.client.session_transaction() as s:s.update(role='admin',csrf='test')
  form=dict(csrf='test',action='confirm',intake_key='k'*24,name='Staff buyer',phone='0771234567',address='Street',city='Colombo',product='Custom part',quantity='1',cod='100',weight_g='100');form.update(extra)
  return self.client.post('/leads',data=form)
 def test_staff_order_email(self):
  self.assertEqual(self.staff_order(email='not-an-email').status_code,400)
  self.assertEqual(self.staff_order(email='buyer@example.com').status_code,302)
  row=self.c.execute('SELECT * FROM order_email_outbox').fetchone()
  self.assertEqual((row['email'],row['status'],row['order_id']),('buyer@example.com','awaiting_booking',1))
 def test_hand_collection_and_order_without_email(self):
  self.assertEqual(self.staff_order(delivery_method='hand',email='buyer@example.com').status_code,302)
  self.client.post('/orders/1/hand-delivered',data={'csrf':'test'})
  self.assertEqual(set(self.states()),{'awaiting_booking','collected'})
  self.assertEqual(self.staff_order(intake_key='n'*24).status_code,302)
  self.assertEqual(self.c.execute('SELECT count(*) FROM order_email_outbox').fetchone()[0],2)
 def test_lead_page_shows_and_corrects_email(self):
  self.intake(email='old@example.com')
  self.staff_order()
  self.assertIn(b'old@example.com',self.client.get('/leads/1').data)
  form=dict(csrf='test',action='qualify',name='Test',phone='0771234567',address='Street',city='Colombo',product='Rack',quantity='1',cod='2000',weight_g='100',email='new@example.com')
  self.assertEqual(self.client.post('/leads/1',data=form).status_code,302)
  self.assertEqual(self.c.execute("SELECT email FROM order_email_outbox WHERE lead_id=1 AND status='awaiting_booking'").fetchone()[0],'new@example.com')
 def test_every_status_renders(self):
  with patch.dict(os.environ,self.RESEND,clear=True):
   for status in order_email.STATUSES:
    mail=order_email.message(dict(id=1,lead_id=1,order_id=1,status=status,tracking='1777',email='a@example.com',name='A',product='Rack'))
    self.assertIn('Tracking ID: 1777',mail.get_body(('plain',)).get_content())
 def drain(self):
  sent=[]
  while order_email.send_one(self.c,lambda mail,key:sent.append(mail)):pass
  return sent
 def test_owner_alert_for_order_without_customer_email(self):
  with patch.dict(os.environ,dict(self.RESEND,OMS_OWNER_ALERT_EMAIL='owner@example.com',RAILWAY_PUBLIC_DOMAIN='oms.example.com'),clear=True):
   self.intake();self.intake();sent=self.drain()
  self.assertEqual([m['To'] for m in sent],['owner@example.com'])
  self.assertIn('Rs. 2,000.00',sent[0]['Subject'])
  text=sent[0].get_body(('plain',)).get_content()
  self.assertIn('0771234567',text);self.assertIn('https://oms.example.com/leads/1',text)
 def test_key_only_sends_owner_alert_but_no_customer_email(self):
  with patch.dict(os.environ,{'OMS_RESEND_API_KEY':'re_test','OMS_OWNER_ALERT_EMAIL':'owner@example.com'},clear=True):
   self.intake(email='buyer@example.com');sent=self.drain()
  self.assertEqual([m['To'] for m in sent],['owner@example.com']);self.assertIn('onboarding@resend.dev',sent[0]['From'])
  self.assertEqual(self.states(),{'new_order_alert':'sent','received':'queued'})
 def test_owner_alert_alone_does_not_unlock_delivered_email(self):
  with patch.dict(os.environ,{'OMS_RESEND_API_KEY':'re_test','OMS_OWNER_ALERT_EMAIL':'owner@example.com'},clear=True):
   self.intake(email='buyer@example.com');self.drain()
  with self.c:self.c.execute("INSERT INTO orders(lead_id,tracking,status) VALUES(1,'17770000','dispatched')")
  self.deliver();self.assertNotIn('delivered',self.states())
