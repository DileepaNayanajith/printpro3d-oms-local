import json,sqlite3
from test_intake import Intake
class Stock(Intake):
 def adjust(self,qty=5,version=0,key='a'*24,mode='set'):
  return self.client.post('/inventory',data=dict(csrf=self.csrf,product_id=8,quantity=qty,version=version,key=key,mode=mode,reason='Counted stock'))
 def count(self):
  with sqlite3.connect(self.app.config['DATABASE']) as c:return c.execute('SELECT quantity FROM inventory WHERE product_id=8').fetchone()[0]
 def test_count_deduction_and_retry(self):
  self.assertEqual(self.adjust().status_code,302)
  rows=json.dumps([dict(id=8,color='Black',quantity=3)])
  self.assertEqual(self.post(items_json=rows).status_code,302);self.assertEqual(self.count(),2)
  self.assertEqual(self.post(items_json=rows).status_code,302);self.assertEqual(self.count(),2)
  self.assertEqual(self.post(items_json=rows,intake_key='b'*24).status_code,409);self.assertEqual(self.count(),2)
  with sqlite3.connect(self.app.config['DATABASE']) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM orders').fetchone()[0],1)
 def test_adjust_retry_and_stale(self):
  self.adjust();self.assertEqual(self.adjust().status_code,302);self.assertEqual(self.count(),5)
  self.assertEqual(self.adjust(2,0,'b'*24).status_code,409)
  self.assertEqual(self.adjust(2,1,'c'*24,'add').status_code,302);self.assertEqual(self.count(),7)
 def test_web_reservation_and_conflict(self):
  self.adjust(1);self.app.config['WEBSITE_TOKEN']='test-token'
  data=dict(request_id='web'+'a'*24,name='Customer',phone='0771234567',address='Road',city='Colombo',product='Rack',quantity=1,total_cents=225000,payment='cod',items=[dict(id=8,quantity=1)])
  headers={'Authorization':'Bearer test-token'}
  r=self.client.post('/api/website/orders',json=data,headers=headers)
  self.assertEqual(r.status_code,201);self.assertEqual(self.count(),0)
  self.assertEqual(self.client.post('/api/website/orders',json=data,headers=headers).status_code,200)
  data['request_id']='web'+'b'*24
  self.assertEqual(self.client.post('/api/website/orders',json=data,headers=headers).status_code,409)
  self.assertEqual(self.client.get('/api/website/stock',headers=headers).json['stock']['8'],0)
  self.assertEqual(self.client.get('/api/website/stock').status_code,401)
 def test_navigation(self):
  h=self.client.get('/').text
  for title in ['Tracking messages','Email updates','04 · Packing','>SMS<']:self.assertNotIn(title,h)
  self.assertEqual(self.client.get('/inventory').status_code,200)
