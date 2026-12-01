import json
from test_intake import Intake
class Invoice(Intake):
 def test_cart_invoice(self):
  self.post(items_json=json.dumps([dict(id=8,color='Black',quantity=3)]),delivery_method='courier',address='Road',city='Colombo',weight_g=300)
  r=self.client.get('/orders/1/invoice')
  self.assertEqual(r.status_code,200)
  for text in ['5,250.00','5,650.00','400.00','1,750.00','Print / Save PDF','Black']:
   self.assertIn(text,r.text)
  self.assertEqual(self.client.get('/orders/999/invoice').status_code,404)
 def test_legacy_invoice(self):
  self.post()
  r=self.client.get('/orders/1/invoice')
  self.assertEqual(r.status_code,200)
  self.assertIn('15,000.00',r.text)
  self.assertIn('breakdown was not recorded',r.text)
