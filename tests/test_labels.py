import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from oms import create_app
from oms import labels


class LabelFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.app=create_app({'TESTING':True,'DATABASE':str(self.root/'test.db'),'SECRET_KEY':'test','ADMIN_PASSWORD':None})
        self.client=self.app.test_client();self.client.get('/')
        with self.client.session_transaction() as s:self.csrf=s['csrf']
        self.conn=sqlite3.connect(self.root/'test.db');self.conn.row_factory=sqlite3.Row
        self.data=dict(name='Test',phone='0771234567',address='Sample road',city='Colombo',product='Print',quantity=1,cod='100',weight_g=300,action='confirm',intake_key='x'*24)
        self.post('/leads',self.data)
        (self.root/'printing.json').write_text(json.dumps({'printer':'TEST_PRINTER','sender':{'name':'Test sender','address':'Sample sender address','phone':'0771234567'}}))

    def tearDown(self):self.conn.close();self.temp.cleanup()
    def post(self,url,data):return self.client.post(url,data=dict(csrf=self.csrf,**data))

    def test_duplicate_order_only_queues_one_label_and_print_once(self):
        self.post('/leads',self.data)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM print_jobs').fetchone()[0],1)
        self.assertFalse(labels.print_one(self.conn,self.root,Mock()))
        labels.queue_batch(self.conn,[1])
        runner=Mock(return_value=Mock(returncode=0,stdout='request id is TEST_PRINTER-123 (1 file(s))'))
        self.assertTrue(labels.print_one(self.conn,self.root,runner))
        self.assertFalse(labels.print_one(self.conn,self.root,runner))
        runner.assert_called_once()
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs').fetchone()[0],'spooled')
        self.assertTrue((self.root/'labels/1.pdf').read_bytes().startswith(b'%PDF'))

    def test_uncertain_print_never_retries_itself(self):
        labels.queue_batch(self.conn,[1])
        runner=Mock(side_effect=TimeoutError())
        labels.print_one(self.conn,self.root,runner)
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs').fetchone()[0],'needs_review')
        self.assertFalse(labels.print_one(self.conn,self.root,runner))
        self.assertEqual(self.post('/orders/1/print-label',{}).status_code,400)

    def test_scan_requires_print_then_authorizes_one_booking(self):
        payload={'reference':'PP3D-000001','waybill_number':'CCP17779999'}
        self.assertEqual(self.post('/scan',payload).status_code,409)
        with self.conn:self.conn.execute("UPDATE print_jobs SET state='spooled'")
        self.assertEqual(self.post('/scan',payload).status_code,302)
        row=self.conn.execute('SELECT state,packing_confirmed,assigned_waybill FROM booking_jobs').fetchone()
        self.assertEqual(tuple(row),('queued',1,'17779999'))
        self.assertEqual(self.post('/scan',payload).status_code,409)
        self.assertEqual(self.post('/orders/1/pack',{}).status_code,409)
        with self.conn:self.conn.execute("UPDATE orders SET status='booked',tracking='17779999'")
        self.assertEqual(self.post('/orders/1/pack',{}).status_code,302)

    def test_scan_does_not_guess_an_order_from_courier_barcode(self):
        self.assertEqual(self.post('/scan',{'reference':'CCP17779999','waybill_number':'17779999'}).status_code,400)
        self.assertEqual(self.conn.execute('SELECT state FROM booking_jobs').fetchone()[0],'pending')

    def test_selected_batch_pairs_labels_and_keeps_unselected_ready(self):
        for n in range(2,5):self.post('/leads',dict(self.data,intake_key=str(n)*24))
        response=self.post('/labels',{'orders':['1','2','3']})
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.post('/labels',{'orders':['1','4']}).status_code,400)
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs WHERE order_id=4').fetchone()[0],'ready')
        runner=Mock(return_value=Mock(returncode=0,stdout='request id is TEST-42 (1 file(s))'))
        labels.print_one(self.conn,self.root,runner)
        runner.assert_called_once()
        target=Path(runner.call_args[0][0][-1])
        self.assertIn(b'/Count 2',target.read_bytes())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM print_jobs WHERE state='spooled'").fetchone()[0],3)
        self.assertEqual(self.conn.execute('SELECT COUNT(DISTINCT spool_id) FROM print_jobs').fetchone()[0],1)
        self.assertFalse(labels.print_one(self.conn,self.root,runner))

    def test_waybill_fits_long_details_and_inch_marks_but_rejects_sinhala(self):
        sender={'name':'PRINTPRO3D','address':'No. 1, Sample Road,\nSample Town,\nSri Lanka','phone':'0771234567'}
        order=dict(order_id=7,name='A long customer name with several parts',address='\n'.join(['No. 128/4B, Second Lane off the Old Temple Road,']*6),
            city='Kirindiwela',phone='0771234567',product='1.3\u2033 White OLED Display \u2014 SH1106; '*4,quantity=1,cod_cents=0)
        target=self.root/'long.pdf'
        labels.render_label(order,sender,target)
        self.assertIn(b'/Count 1',target.read_bytes())
        for change in ({'address':'\u0d9a\u0ddc\u0dc5\u0db9'},{'address':'word '*2000}):
            with self.assertRaises(ValueError):labels.render_label(dict(order,**change),sender,target)

    def test_batch_rejects_empty_and_duplicate_click(self):
        self.assertEqual(self.post('/labels',{}).status_code,400)
        self.assertEqual(self.post('/labels',{'orders':['1','1']}).status_code,302)
        self.assertEqual(self.post('/labels',{'orders':['1']}).status_code,400)
        self.assertEqual(self.client.get('/labels').status_code,200)
        self.assertEqual(self.client.get('/scan/status').status_code,200)

    def test_save_and_add_next_returns_to_desk_without_printing(self):
        r=self.post('/leads',dict(self.data,intake_key='y'*24,return_to='desk'))
        self.assertIn('/?saved=',r.location)
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs WHERE order_id=2').fetchone()[0],'ready')

    def test_unprinted_label_preview_does_not_queue_print_or_booking(self):
        settings=json.loads((self.root/'printing.json').read_text())
        with patch('oms.labels.load_settings',return_value=settings):
            response=self.client.get('/orders/1/label')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,'application/pdf')
        self.assertTrue(response.data.startswith(b'%PDF'))
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs').fetchone()[0],'ready')
        self.assertEqual(self.conn.execute('SELECT state FROM booking_jobs').fetchone()[0],'pending')

    def test_preview_missing_settings_has_actionable_error(self):
        with patch('oms.labels.load_settings',side_effect=FileNotFoundError()):
            response=self.client.get('/orders/1/label')
        self.assertEqual(response.status_code,422)
        self.assertIn(b'No print was queued',response.data)

    def test_print_selected_immediately_unlocks_scan_while_job_stays_queued(self):
        self.assertEqual(self.post('/labels',{'orders':['1']}).status_code,302)
        row=self.conn.execute('SELECT state,marked_printed FROM print_jobs').fetchone()
        self.assertEqual(tuple(row),('queued',1))
        page=self.client.get('/labels').data
        self.assertIn(b'Printed',page)
        self.assertNotIn(b'In print queue',page)
        self.assertEqual(self.post('/scan',{'reference':'PP3D-000001','waybill_number':'17779999'}).status_code,302)
        with self.conn:self.conn.execute("UPDATE orders SET status='booked',tracking='17779999'")
        self.assertEqual(self.post('/orders/1/pack',{}).status_code,302)

    def test_cancel_pending_unlocks_reprint_without_requeue(self):
        labels.queue_batch(self.conn,[1])
        self.assertEqual(self.post('/labels/clear-pending',{}).status_code,400)
        self.assertEqual(self.post('/labels/clear-pending',{'printer_stopped':'yes'}).status_code,302)
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs').fetchone()[0],'manual')
        labels.queue_batch(self.conn,[1])
        self.assertEqual(self.conn.execute('SELECT state FROM print_jobs').fetchone()[0],'queued')

    def test_empty_address_lines_do_not_change_the_label(self):
        from reportlab.pdfgen import canvas
        sender={'name':'Test sender','address':'Sample sender address','phone':'0771234567'}
        order=dict(order_id=1,name='Test',city='Colombo',phone='0771234567',product='Print',quantity=1,cod_cents=10000)
        def content(address):
            c=canvas.Canvas(str(self.root/'x.pdf'),pageCompression=0,invariant=1)
            labels.draw_label(c,{**order,'address':address},sender)
            return '\n'.join(c._code)
        self.assertEqual(content('No. 1\r\n\r\n \r\nTemple Road\r\n\r\n'),content('No. 1\nTemple Road'))
