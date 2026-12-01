import sqlite3,tempfile,unittest
from oms import create_app
class Intake(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.app=create_app({'TESTING':True,'DATABASE':self.tmp.name+'/db','SECRET_KEY':'test','ADMIN_PASSWORD':None});self.client=self.app.test_client();self.client.get('/')
  with self.client.session_transaction() as s:self.csrf=s['csrf']
 def tearDown(self):self.tmp.cleanup()
 def post(self,**changes):
  d=dict(csrf=self.csrf,name='Pickup customer',phone='0771234567',address='',city='',product='Mochi',quantity='2',cod='1',weight_g='0',delivery_method='hand',catalog_product_id='1037',product_color='Black',action='confirm',intake_key='x'*24);d.update(changes);return self.client.post('/leads',data=d)
 def test_hand_delivery_no_courier_and_once_only(self):
  self.assertEqual(self.post().status_code,302);self.assertEqual(self.post().status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:
   self.assertEqual(c.execute('SELECT cod_cents,delivery_method FROM leads').fetchone(),(1500000,'hand'))
   self.assertEqual(c.execute('SELECT COUNT(*) FROM booking_jobs').fetchone()[0],0)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM orders').fetchone()[0],1)
  self.assertEqual(self.client.get('/orders/1').status_code,200)
  self.assertEqual(self.client.post('/orders/1/hand-delivered',data={'csrf':self.csrf}).status_code,302)
  self.assertEqual(self.client.post('/orders/1/hand-delivered',data={'csrf':self.csrf}).status_code,409)
 def test_courier_discount_authoritative(self):
  self.assertEqual(self.post(delivery_method='courier',address='Road',city='Colombo',weight_g='300',catalog_product_id='8',quantity='3').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:
   self.assertEqual(c.execute('SELECT cod_cents FROM leads').fetchone()[0],565000)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM booking_jobs').fetchone()[0],1)
 def test_invalid_and_custom(self):
  self.assertEqual(self.post(product_color='invalid').status_code,400)
  self.assertEqual(self.post(delivery_method='bad').status_code,400)
  self.assertEqual(self.post(catalog_product_id='',cod='500').status_code,302)
  self.assertEqual(self.client.get('/intake-products').status_code,200)
