"""Shared stock ledger. Only explicitly counted products are managed."""
import json
from . import intake

def migrate(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS inventory(product_id INTEGER PRIMARY KEY, quantity INTEGER NOT NULL CHECK(quantity>=0), version INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS stock_moves(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL, delta INTEGER NOT NULL, balance INTEGER NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, reference TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(product_id,reference));''')
    c.commit()

def snapshot(c):
    return {str(r['product_id']):r['quantity'] for r in c.execute('SELECT * FROM inventory')}

def products(c):
    saved={r['product_id']:dict(r) for r in c.execute('SELECT * FROM inventory')}
    return [dict(p,managed=p['id'] in saved,quantity=saved.get(p['id'],{}).get('quantity'),version=saved.get(p['id'],{}).get('version',0)) for p in intake.catalog()]

def adjust(c,form,actor):
    try:
        pid=int(form['product_id']);qty=int(form['quantity']);version=int(form['version']);mode=form['mode'];key=form['key'];reason=form.get('reason','').strip()
        if pid not in {p['id'] for p in intake.catalog()} or not 0<=qty<=1000000 or mode not in ('set','add') or not reason or len(reason)>200 or not 20<=len(key)<=80:raise ValueError()
    except (KeyError,ValueError,TypeError):raise ValueError('Choose a product, whole-number quantity and a short reason.')
    if c.execute('SELECT 1 FROM stock_moves WHERE product_id=? AND reference=?',(pid,'adjust:'+key)).fetchone():return
    old=c.execute('SELECT * FROM inventory WHERE product_id=?',(pid,)).fetchone()
    if (old['version'] if old else 0)!=version:raise ValueError('Stock changed since this page opened. Refresh and check the new balance.')
    before=old['quantity'] if old else 0
    if mode=='add' and not old:raise ValueError('Set an opening stock count first.')
    after=before+qty if mode=='add' else qty
    if after>1000000:raise ValueError('Stock count is too large.')
    c.execute('INSERT INTO inventory(product_id,quantity,version) VALUES(?,?,1) ON CONFLICT(product_id) DO UPDATE SET quantity=excluded.quantity,version=inventory.version+1',(pid,after))
    c.execute('INSERT INTO stock_moves(product_id,delta,balance,reason,actor,reference) VALUES(?,?,?,?,?,?)',(pid,after-before,after,reason,actor,'adjust:'+key))

def consume(c,items,reference,actor):
    counts={}
    if not isinstance(items,list) or len(items)>50:raise ValueError('Invalid stock items.')
    for i in items:
        if not isinstance(i,dict):raise ValueError('Invalid stock item.')
        pid=i.get('id');qty=i.get('quantity')
        if pid is None:continue
        if type(pid)!=int or type(qty)!=int or not 1<=qty<=1000:raise ValueError('Invalid stock quantity.')
        counts[pid]=counts.get(pid,0)+qty
    changes=[]
    for pid,qty in counts.items():
        row=c.execute('SELECT * FROM inventory WHERE product_id=?',(pid,)).fetchone()
        if not row or c.execute('SELECT 1 FROM stock_moves WHERE product_id=? AND reference=?',(pid,reference)).fetchone():continue
        if qty>row['quantity']:
            title=next((p['title'] for p in intake.catalog() if p['id']==pid),str(pid))
            raise ValueError('%s: only %s available. Update stock or reduce quantity.'%(title,row['quantity']))
        changes.append((pid,qty,row['quantity']-qty))
    for pid,qty,balance in changes:
        c.execute('UPDATE inventory SET quantity=?,version=version+1 WHERE product_id=?',(balance,pid))
        c.execute('INSERT INTO stock_moves(product_id,delta,balance,reason,actor,reference) VALUES(?,?,?,?,?,?)',(pid,-qty,balance,'Order allocation',actor,reference))

def order_items(row):
    return json.loads(row['items_json']) if row['items_json'] else ([dict(id=row['catalog_product_id'],quantity=row['quantity'])] if row['catalog_product_id'] else [])
