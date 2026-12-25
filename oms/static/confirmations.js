// Kept in a file because the page security policy blocks inline scripts.
const select=document.getElementById('confirmation-product'),previews=JSON.parse(select.dataset.previews);
function showProduct(){document.getElementById('confirmation-preview').textContent=previews[select.value];const photo=document.getElementById('confirmation-photo');photo.src=select.value==='mochi-diy'?'/static/products/mochi-diy.webp':'/static/products/hot-wheels-rack.png';photo.alt=select.options[select.selectedIndex].text;}
select.addEventListener('change',showProduct);showProduct();
