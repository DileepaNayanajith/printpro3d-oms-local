
(()=>{
 const script=document.currentScript,form=script.closest('form'),product=form.elements.product,qty=form.elements.quantity,total=form.elements.cod,method=form.elements.delivery_method,pid=form.elements.catalog_product_id,color=form.elements.product_color,box=form.querySelector('#catalog-colour'),help=form.querySelector('#product-price-help');
 let products=[],selected=null;
 product.setAttribute('list','website-products');product.setAttribute('autocomplete','off');product.placeholder='Search website products or type a custom item';
 function calculate(){
  if(!selected)return;
  const q=Number(qty.value);if(!Number.isInteger(q)||q<1)return;
  const price=selected.bulkMin && selected.bulkPrice!=null && q>=selected.bulkMin?selected.bulkPrice:selected.price;
  const delivery=method.value==='hand'?0:400;
  total.value=(q*price+delivery).toFixed(2);
  help.textContent=`Rs.${price.toLocaleString()} each × ${q} + Rs.${delivery} delivery = Rs.${(q*price+delivery).toLocaleString()}.`+(selected.stock===0?' Website stock: sold out. Confirm physical availability before saving.':'');
 }
 function select(p,preserve=false){
  selected=p;pid.value=p?String(p.id):'';
  const old=color.value;color.replaceChildren();
  box.hidden=!p?.colors?.length;box.style.display=box.hidden?'none':'';color.required=!box.hidden;
  if(!box.hidden){color.add(new Option('Choose colour',''));p.colors.forEach(c=>color.add(new Option(c,c)));if(preserve)color.value=old;}
  total.readOnly=!!p;
  if(!preserve)calculate();
 }
 product.addEventListener('input',()=>{select(products.find(p=>p.title===product.value)||null);if(!selected)help.textContent='Custom product: enter the final amount to collect manually (include delivery if applicable).';});
 qty.addEventListener('input',calculate);method.addEventListener('change',calculate);
 fetch('/intake-products').then(r=>{if(!r.ok)throw Error();return r.json()}).then(data=>{
  products=data;const list=form.querySelector('#website-products');products.forEach(p=>{const o=document.createElement('option');o.value=p.title;o.label=`Rs.${p.price.toLocaleString()}${p.stock===0?' · Sold out':''}`;list.append(o);});
  if(pid.value){const p=products.find(p=>String(p.id)===pid.value);if(p){select(p,true);color.value=script.dataset.color || '';}}
 }).catch(()=>{help.textContent='Product list unavailable. Enter a custom product and total manually.';});
})();
