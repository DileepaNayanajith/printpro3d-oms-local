"""Staff product selection and hand-delivery pricing."""
import json,time,urllib.request
from pathlib import Path
_cache=None
_at=0

def catalog(refresh=False):
    global _cache,_at
    if _cache is None:_cache=json.loads((Path(__file__).parent/'data/products.json').read_text())
    if refresh and time.time()-_at>300:
        _at=time.time()
        try:
            with urllib.request.urlopen('https://raw.githubusercontent.com/DileepaNayanajith/printpro3d-store/main/src/data/products.json',timeout=3) as r:
                data=json.load(r)
            if isinstance(data,list) and all(isinstance(p,dict) and isinstance(p.get('price'),(int,float)) and p['price']>=0 and 'title' in p and 'id' in p for p in data):_cache=data
        except (OSError,ValueError):pass
    return [dict(p,price=1800 if p['id']==8 else p['price']) for p in _cache if p.get('published',True) and not p.get('deleted')]

def migrate(c):
    cols={r[1] for r in c.execute('PRAGMA table_info(leads)')}
    for key,kind in [('delivery_method',"TEXT NOT NULL DEFAULT 'courier'"),('catalog_product_id','INTEGER'),('product_color',"TEXT NOT NULL DEFAULT ''")]:
        if key not in cols:c.execute('ALTER TABLE leads ADD COLUMN '+key+' '+kind)
    c.commit()

def apply(data,form):
    method=form.get('delivery_method','courier')
    if method not in ('courier','hand'):raise ValueError('Choose courier or hand delivery.')
    data['delivery_method']=method
    data['catalog_product_id']=None;data['product_color']=''
    pid=form.get('catalog_product_id','')
    if pid:
        p=next((p for p in catalog() if str(p['id'])==str(pid)),None)
        if not p:raise ValueError('Choose a product from the list again.')
        color=form.get('product_color','')
        if p.get('colors') and color not in p['colors']:raise ValueError('Choose a product colour.')
        qty=data['quantity']
        price=p['bulkPrice'] if p.get('bulkMin') and p.get('bulkPrice') is not None and qty>=p['bulkMin'] else p['price']
        data.update(catalog_product_id=p['id'],product_color=color,product=p['title']+(' — '+color if color else ''),cod_cents=round(price*100)*qty+(40000 if method=='courier' else 0))
    if method=='hand':
        data['address']=data['address'] or 'Hand delivery / customer pickup'
        data['city']=data['city'] or 'Customer pickup'
