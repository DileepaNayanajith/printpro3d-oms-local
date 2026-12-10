import json,sqlite3
from test_intake import Intake
class GramPrint(Intake):
 def test_authoritative_weight_price_quantity_discount(self):
  rows=[dict(id=None,title='Bracket',kind='print_grams',grams=12.5,quantity=2,price=1)]
  self.assertEqual(self.post(items_json=json.dumps(rows),discount_type='percent',discount_value='10').status_code,302)
  with sqlite3.connect(self.app.config['DATABASE']) as c:
   total,raw=c.execute('SELECT cod_cents,items_json FROM leads').fetchone()
   self.assertEqual(total,27000);item=json.loads(raw)[0];self.assertEqual(item['price'],150);self.assertEqual(item['rate_per_gram'],12)
  self.assertIn('12.5g @ Rs.12/g',self.client.get('/orders/1/invoice').text)
 def test_invalid_weight(self):
  for weight in [0,-1,'NaN','Infinity',100001,1.001,None]:
   rows=[dict(id=None,title='Print',kind='print_grams',grams=weight,quantity=1,price=1)]
   self.assertEqual(self.post(items_json=json.dumps(rows)).status_code,400)
