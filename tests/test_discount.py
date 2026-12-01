import json,sqlite3
from test_intake import Intake
class Discount(Intake):
 def cart(self,**kw):
  return self.post(items_json=json.dumps([dict(id=8,color='Black',quantity=3)]),delivery_method='courier',address='Road',city='City',weight_g=300,**kw)
 def test_percentage(self):
  self.assertEqual(self.cart(discount_type='percent',discount_value='10').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:self.assertEqual(c.execute('SELECT cod_cents,discount_cents FROM leads').fetchone(),(512500,52500))
  h=self.client.get('/orders/1/invoice').text
  for value in ['5,125.00','525.00','400.00','(10%)']:self.assertIn(value,h)
 def test_fixed(self):
  self.assertEqual(self.cart(discount_type='fixed',discount_value='250').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:self.assertEqual(c.execute('SELECT cod_cents FROM leads').fetchone()[0],540000)
 def test_invalid(self):
  for kind,value in [('percent','101'),('fixed','5251'),('fixed','-1'),('fixed','NaN'),('bad','0'),('fixed','1.001')]:
   self.assertEqual(self.cart(discount_type=kind,discount_value=value).status_code,400)
 def test_full_discount_keeps_delivery(self):
  self.assertEqual(self.cart(discount_type='percent',discount_value='100').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:self.assertEqual(c.execute('SELECT cod_cents FROM leads').fetchone()[0],40000)
