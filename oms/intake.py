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
    for key,kind in [('delivery_method',"TEXT NOT NULL DEFAULT 'courier'"),('catalog_product_id','INTEGER'),('product_color',"TEXT NOT NULL DEFAULT ''"),('items_json',"TEXT NOT NULL DEFAULT ''"),('discount_type',"TEXT NOT NULL DEFAULT 'fixed'"),('discount_value',"TEXT NOT NULL DEFAULT '0'"),('discount_cents','INTEGER NOT NULL DEFAULT 0')]:
        if key not in cols:c.execute('ALTER TABLE leads ADD COLUMN '+key+' '+kind)
    c.commit()

def apply(data,form):
    method=form.get('delivery_method','courier')
    if method not in ('courier','hand'):raise ValueError('Choose courier or hand delivery.')
    data['delivery_method']=method
    data['catalog_product_id']=None;data['product_color']=''
    pid=form.get('catalog_product_id','')
    if form.get('items_json'):
        apply_cart(data,form['items_json'],method)
        apply_discount(data,form,method)
    elif pid:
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


def apply_cart(data,raw,method):
    from decimal import Decimal, InvalidOperation
    try:rows=json.loads(raw)
    except (ValueError,TypeError):raise ValueError('Invalid cart. Reload the order page.')
    if not isinstance(rows,list) or not 1<=len(rows)<=8:raise ValueError('Add between 1 and 8 different items.')
    products={p['id']:p for p in catalog()};counts={};items=[]
    for r in rows:
        if not isinstance(r,dict):raise ValueError('Invalid cart item.')
        q=r.get('quantity');pid=r.get('id');color=r.get('color','')
        if type(q)!=int or not 1<=q<=99:raise ValueError('Quantity must be between 1 and 99.')
        if r.get('kind')=='print_grams' and pid is not None:raise ValueError('A custom print cannot be a catalogue product.')
        if pid is not None:
            if type(pid)!=int or pid not in products:raise ValueError('Product no longer available. Select it again.')
            p=products[pid]
            if p.get('colors') and color not in p['colors']:raise ValueError('Choose a valid colour.')
            if not p.get('colors'):color=''
            title=p['title'];price=p['price'];counts[pid]=counts.get(pid,0)+q
            if counts[pid]>99:raise ValueError('Maximum 99 units per product.')
        else:
            title=str(r.get('title','')).strip();color=''
            if not title or len(title)>80:raise ValueError('Custom item name must be 1–80 characters.')
            if r.get('kind')=='print_grams':
                try:
                    grams=Decimal(str(r.get('grams')))
                    if not grams.is_finite() or not 0<grams<=100000 or grams!=grams.quantize(Decimal('.01')):raise ValueError()
                except (ValueError,InvalidOperation):raise ValueError('Enter a valid print weight in grams (up to 2 decimals).')
                price=grams*12
                title=title+' ('+format(grams,'f')+'g @ Rs.12/g)'
            else:
                price=r.get('price')
            try:
                price=Decimal(str(price))
                if not price.is_finite() or price<0 or price>10000000 or price!=price.quantize(Decimal('.01')):raise ValueError()
            except (ValueError,InvalidOperation):raise ValueError('Enter a valid custom price.')
        items.append(dict(id=pid,title=title,color=color,quantity=q,price=float(price)))
        if r.get('kind')=='print_grams':items[-1].update(kind='print_grams',grams=str(grams),rate_per_gram=12)
    total=0
    for r in items:
        p=products.get(r['id'])
        if p and p.get('bulkMin') and p.get('bulkPrice') is not None and counts[r['id']]>=p['bulkMin']:r['price']=p['bulkPrice']
        total+=round(r['price']*100)*r['quantity']
    if total>1000000000:raise ValueError('Order total is too large.')
    summary='; '.join(str(r['quantity'])+' x '+r['title']+(' - '+r['color'] if r['color'] else '') for r in items)
    if len(summary)>500:raise ValueError('Too many long item names for one parcel label. Split this order.')
    from reportlab.platypus import Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from xml.sax.saxutils import escape
    _,height=Paragraph(escape('1 x '+summary),ParagraphStyle('items',fontName='Helvetica',fontSize=9,leading=11.7)).wrap(128*mm,9*mm)
    if height>9*mm:raise ValueError('These item names are too long for one parcel label. Split this order or use shorter custom names.')
    data.update(items_json=json.dumps(items,ensure_ascii=False),product=summary,quantity=1,cod_cents=total+(40000 if method=='courier' else 0))


def apply_discount(data,form,method):
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
    kind=form.get('discount_type','fixed')
    if kind not in ('fixed','percent'):raise ValueError('Choose a fixed or percentage discount.')
    try:
        value=Decimal(str(form.get('discount_value','0') or '0'))
        if not value.is_finite() or value<0 or value>10000000 or value!=value.quantize(Decimal('.01')):raise ValueError()
    except (ValueError,InvalidOperation):raise ValueError('Enter a valid discount with up to 2 decimal places.')
    subtotal=data['cod_cents']-(40000 if method=='courier' else 0)
    if kind=='percent' and value>100:raise ValueError('Percentage discount cannot exceed 100%.')
    cents=int((Decimal(subtotal)*value/100 if kind=='percent' else value*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    if cents>subtotal:raise ValueError('Discount cannot exceed the product subtotal.')
    data.update(discount_type=kind,discount_value=str(value),discount_cents=cents,cod_cents=data['cod_cents']-cents)
