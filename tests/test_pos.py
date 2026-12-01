import json,sqlite3
from test_intake import Intake
class POS(Intake):
 def test_multi_item_discount_and_total(self):
  rows=[dict(id=8,color='Black',quantity=2,price=1),dict(id=8,color='White',quantity=1,price=1)]
  self.assertEqual(self.post(items_json=json.dumps(rows),catalog_product_id='').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:
   total,items,quantity=c.execute('SELECT cod_cents,items_json,quantity FROM leads').fetchone()
   self.assertEqual(total,525000);self.assertEqual(quantity,1);self.assertEqual(len(json.loads(items)),2)
   self.assertEqual(c.execute('SELECT black,white,gray FROM rack_counts').fetchone(),(2,1,0))
 def test_invalid_cart_and_error_json(self):
  response=self.client.post('/leads',data=dict(csrf=self.csrf,name='Customer',phone='0771234567',quantity=1,cod=0,weight_g=0,items_json='[]'),headers={'Accept':'application/json'})
  self.assertEqual(response.status_code,400);self.assertIn('error',response.json)
  self.assertEqual(self.post(items_json=json.dumps([dict(id=1037,color='Purple',quantity=1)])).status_code,400)
  self.assertEqual(self.post(items_json=json.dumps([dict(id=None,title='Test',price=-1,quantity=1)])).status_code,400)
 def test_custom_and_courier_fee_once(self):
  rows=[dict(id=None,title='Test custom',price=100,quantity=2),dict(id=1037,color='Black',quantity=1)]
  self.assertEqual(self.post(items_json=json.dumps(rows),delivery_method='courier',address='Road',city='City',weight_g=300).status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:self.assertEqual(c.execute('SELECT cod_cents FROM leads').fetchone()[0],810000)
