const $ = (selector, root = document) => root.querySelector(selector);
const state = {
  token: sessionStorage.getItem('orderflow_token') || '',
  user: null, page: 'dashboard', data: {}, query: '', filter: 'all', pageNum: 1,
};
const pageSize = 12;
const titles = {dashboard:'Overview',orders:'Orders',products:'Products',inventory:'Inventory',customers:'Customers',analytics:'Analytics',team:'Team access'};
const descriptions = {
  dashboard:'Monitor order activity, inventory and customer records.',
  orders:'Create, inspect and cancel customer orders.',
  products:'Maintain your product catalogue and prices.',
  inventory:'Track on-hand stock and make quantity adjustments.',
  customers:'Manage customer records and account status.',
  analytics:'Explore confirmed order value and order status.',
  team:'Create workspace accounts and assign access permissions.',
};
const admin = () => state.user?.role === 'ADMIN';
const canWrite = () => ['ADMIN','OPERATOR'].includes(state.user?.role);
const e = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2,minimumFractionDigits:0}).format(Number(n||0));
const amount = n => Number(n || 0).toLocaleString('en-IN');
const date = value => value ? new Date(value).toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'}) : '—';
const initials = value => String(value || 'User').trim().split(/\s+/).slice(0,2).map(x=>x[0]?.toUpperCase()).join('');
let toastTimer, generation = 0, busy = false;

function toast(message, error=false) {
  const t = $('#toast'); t.textContent = message; t.classList.toggle('error',error); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(()=>t.hidden=true,4500);
}
function setToken(token) {
  state.token = token;
  if (token) sessionStorage.setItem('orderflow_token',token);
  else sessionStorage.removeItem('orderflow_token');
}
function loginView() {
  generation++;
  state.user = null; state.data = {}; setToken('');
  $('#workspace').hidden = true; $('#login-screen').hidden = false;
  if ($('#dialog').open) $('#dialog').close();
  $('#login-form').reset(); $('#login-error').hidden = true;
}
async function api(path, opts={}) {
  const {method='GET', body, headers={}, token=state.token, signal} = opts;
  const controller = new AbortController();
  const timer = setTimeout(()=>controller.abort(),30000);
  let response;
  try {
    response = await fetch('/api/v1'+path, {
      method, headers: {...(body!==undefined?{'Content-Type':'application/json'}:{}), ...(token?{Authorization:'Bearer '+token}:{}),...headers},
      body:body!==undefined?JSON.stringify(body):undefined, signal:signal||controller.signal,
      cache:'no-store'
    });
  } catch (err) {
    throw new Error(err.name==='AbortError'?'Request timed out. For an order retry, keep the same form and key.':'Cannot connect to OrderFlow. Check the running API.');
  } finally {clearTimeout(timer);}
  const payload = response.status===204?null:await response.json().catch(()=>null);
  if(!response.ok){
    if(response.status===401 && path!=='/auth/login'){loginView();toast('Your session ended. Please sign in again.',true);}
    const detail = payload?.detail;
    const explanation = Array.isArray(detail)?detail.map(x=>x.msg).join('; '):detail;
    const error = new Error(explanation||'Request failed ('+response.status+')');
    error.status=response.status; throw error;
  }
  return {data:payload, headers:response.headers, status:response.status};
}
async function readAll(path) {
  const rows=[];
  for(let offset=0;;offset+=100){
    const {data}=await api(path+'?limit=100&offset='+offset);
    rows.push(...data);
    if(data.length<100) return rows;
  }
}
async function status() {
  const label=$('#service-status');
  try{
    const res=await fetch('/ready',{cache:'no-store'});
    if(!res.ok) throw Error('offline');
    const d=await res.json();
    label.className='service-status '+(d.status==='ready'?'online':'offline');
    label.innerHTML='<i></i>'+(d.status==='ready'?'Systems online':'Cache degraded');
  }catch{label.className='service-status offline';label.innerHTML='<i></i>API unavailable';}
}
function showWorkspace(user) {
  state.user=user;
  $('#login-screen').hidden=true; $('#workspace').hidden=false;
  $('#avatar').textContent=initials(user.name);
  $('#account-name').textContent=user.name; $('#account-role').textContent=user.role.charAt(0)+user.role.slice(1).toLowerCase();
  $('#team-nav').hidden=!admin();
  navigate();
}
$('#login-form').addEventListener('submit', async ev=>{
  ev.preventDefault(); const form=ev.currentTarget, button=$('button[type=submit]',form), error=$('#login-error');
  error.hidden=true;button.disabled=true;button.textContent='Signing in…';
  const values=new FormData(form);
  try{
    const {data}=await api('/auth/login',{method:'POST',token:'',body:{email:values.get('email'),password:values.get('password')}});
    form.reset(); setToken(data.access_token);showWorkspace(data.user);
  }catch(err){error.textContent=err.message;error.hidden=false;}
  finally{button.disabled=false;button.innerHTML='Sign in <span aria-hidden="true">→</span>';}
});
$('#logout').addEventListener('click',async()=>{
  try{await api('/auth/logout',{method:'POST'});}
  catch{toast('Session ended locally. The server session may remain until expiry.',true);}
  finally{loginView();}
});
$('#menu').addEventListener('click',()=>{const open=$('#sidebar').classList.toggle('open');$('#menu').setAttribute('aria-expanded',String(open));});
$('#refresh').addEventListener('click',()=>refresh());
window.addEventListener('hashchange',()=>{if(state.user)navigate();});
function navigate(){
  let page=location.hash.slice(1)||'dashboard';
  if(!titles[page]||(page==='team'&&!admin()))page='dashboard';
  state.page=page;state.query='';state.filter='all';state.pageNum=1;
  $('#breadcrumb').textContent=titles[page];
  document.querySelectorAll('#nav a').forEach(a=>{a.classList.toggle('active',a.dataset.page===page);if(a.dataset.page===page)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
  $('#sidebar').classList.remove('open');$('#menu').setAttribute('aria-expanded','false');refresh();
}
async function refresh(){
  if(!state.user)return;
  const current=++generation;
  $('#content').innerHTML='<div class="loading">Loading '+e(titles[state.page].toLowerCase())+'…</div>';
  status();
  try{
    const [customers,products,orders,dashboard,users]=await Promise.all([
      readAll('/customers'),readAll('/products'),readAll('/orders'),api('/dashboard').then(x=>x.data),
      state.page==='team'&&admin()?api('/users').then(x=>x.data):Promise.resolve([])
    ]);
    if(current!==generation||!state.user)return;
    state.data={customers,products,orders,dashboard,users};render();
  }catch(err){
    if(current!==generation||!state.user)return;
    $('#content').innerHTML='<div class="error-panel"><h2>Could not load workspace</h2><p>'+e(err.message)+'</p><button class="secondary" data-action="refresh">Try again</button></div>';
  }
}
function pageHeader(action=''){
  return '<div class="page-head"><div><h1>'+e(titles[state.page])+'</h1><p>'+e(descriptions[state.page])+'</p></div><div class="page-actions">'+action+'</div></div>';
}
function button(action,label,id=null,cls='secondary small'){
  return '<button type="button" class="'+cls+'" data-action="'+action+'"'+(id!==null?' data-id="'+Number(id)+'"':'')+'>'+e(label)+'</button>';
}
function tag(label,cls=''){return '<span class="tag '+cls+'">'+e(label)+'</span>';}
function activeTag(active){return active?tag('Active','good'):tag('Inactive');}
function orderTag(status){return tag(status==='CONFIRMED'?'Confirmed':'Cancelled',status==='CONFIRMED'?'good':'bad');}
function stockTag(stock){return Number(stock)===0?tag('Out of stock','bad'):Number(stock)<=5?tag('Low stock','warn'):tag('In stock','good');}
function nameBy(rows,id,fallback){return rows.find(row=>row.id===id)?.name||fallback+' #'+id;}
function customerName(id){return nameBy(state.data.customers||[],id,'Customer');}
function productName(id){return nameBy(state.data.products||[],id,'Product');}
function metric(label,value,sub,symbol,attention=false){
  return '<div class="metric'+(attention?' attention':'')+'"><div class="metric-top">'+e(label)+'<span class="metric-symbol" aria-hidden="true">'+e(symbol)+'</span></div><b>'+e(value)+'</b><small>'+e(sub)+'</small></div>';
}
function metrics(d){
  return '<div class="metrics">'+metric('Confirmed order value',money(d.revenue),'All time · includes shipping','₹')+
    metric('Total orders',amount(d.orders),amount(d.confirmed)+' confirmed','▤')+
    metric('Customers',amount(d.customers),'Registered customer records','◎')+
    metric('Low-stock items',amount(d.low_stock_count),'Active products with ≤5 units','▥',d.low_stock_count>0)+'</div>';
}
function chartPanel(d){
  const vals=d.sales.map(x=>Number(x.revenue||0)), max=Math.max(...vals,1);
  return '<section class="panel"><div class="panel-head"><div><h2>Order value</h2><p>Confirmed orders · last 7 UTC days</p></div></div><div class="chart"><div class="chart-bars" role="img" aria-label="Confirmed order value in INR over the last seven days">'+d.sales.map((x,i)=>'<div class="bar-col"><div class="bar '+(vals[i]===0?'zero':'')+'" style="--height:'+Math.max(0,vals[i]/max*100)+'%" title="'+e(x.date+': '+money(vals[i]))+'"></div></div>').join('')+'</div><div class="chart-labels">'+d.sales.map(x=>'<div><small>'+e(new Date(x.date+'T00:00:00Z').toLocaleDateString('en-IN',{weekday:'short',timeZone:'UTC'}))+'</small><b>'+e(money(x.revenue))+'</b></div>').join('')+'</div><div class="chart-foot">Values exclude cancelled orders.</div></div></section>';
}
function statusPanel(d){
  const share=d.orders?100*d.confirmed/d.orders:0;
  return '<section class="panel"><div class="panel-head"><div><h2>Order status</h2><p>All recorded orders</p></div></div><div class="status-layout"><div class="donut '+(d.orders?'':'empty')+'" style="--share:'+share+'%" role="img" aria-label="'+d.confirmed+' confirmed, '+d.cancelled+' cancelled"><div class="donut-center"><strong>'+amount(d.orders)+'</strong><span>Total orders</span></div></div><div class="legend"><span class="legend-item"><i class="legend-dot"></i>Confirmed <b>'+amount(d.confirmed)+'</b></span><span class="legend-item"><i class="legend-dot cancelled"></i>Cancelled <b>'+amount(d.cancelled)+'</b></span></div></div></section>';
}
function table(columns,rows){
  return '<div class="table-wrap"><table class="data-table"><thead><tr>'+columns.map(c=>'<th>'+e(c)+'</th>').join('')+'</tr></thead><tbody>'+rows+'</tbody></table></div>';
}
function empty(title,desc){return '<div class="empty"><strong>'+e(title)+'</strong>'+e(desc)+'</div>';}
function recentOrders(d){
  const rows=d.recent_orders.map(o=>'<tr><td><strong>#'+o.id+'</strong><small>'+e(date(o.created_at))+'</small></td><td>'+e(customerName(o.customer_id))+'</td><td>'+orderTag(o.status)+'</td><td class="right">'+e(money(o.total))+'</td><td>'+button('view-order','View',o.id)+'</td></tr>').join('');
  return '<section class="panel"><div class="panel-head"><div><h2>Recent orders</h2><p>Latest five orders</p></div><a href="#orders">All orders →</a></div>'+(rows?table(['Order','Customer','Status','Total',''],rows):empty('No orders yet','Create an order to see activity here.'))+'</section>';
}
function lowStock(d){
 return '<section class="panel"><div class="panel-head"><div><h2>Low-stock products</h2><p>Five units or fewer</p></div><a href="#inventory">Inventory →</a></div><div class="low-list">'+(d.low_stock.length?d.low_stock.map(p=>'<div class="low-item"><span><strong>'+e(p.name)+'</strong><small>'+e(p.sku)+'</small></span>'+tag(p.stock+' left',p.stock===0?'bad':'warn')+'</div>').join(''):empty('Stock looks good','No active product is below the threshold.'))+'</div></section>';
}
function render(){
  const d=state.data.dashboard;
  if(state.page==='dashboard'){
    $('#content').innerHTML=pageHeader(canWrite()?button('new-order','＋ New order',null,'primary'):'')+metrics(d)+'<div class="dashboard-grid">'+chartPanel(d)+statusPanel(d)+'</div><div class="tables-grid">'+recentOrders(d)+lowStock(d)+'</div>';return;
  }
  if(state.page==='analytics'){
    $('#content').innerHTML=pageHeader()+metrics(d)+'<div class="dashboard-grid">'+chartPanel(d)+statusPanel(d)+'</div>'+recentOrders(d);return;
  }
  let action='',filters=[['all','All statuses']];
  const page=state.page;
  if(page==='orders'){action=canWrite()?button('new-order','＋ New order',null,'primary'):'';filters.push(['CONFIRMED','Confirmed'],['CANCELLED','Cancelled']);}
  if(page==='products'){action=admin()?button('new-product','＋ Add product',null,'primary'):'';filters.push(['active','Active'],['inactive','Inactive']);}
  if(page==='inventory'){filters=[['all','All stock'],['low','Low stock'],['out','Out of stock'],['in','In stock']];}
  if(page==='customers'){action=canWrite()?button('new-customer','＋ Add customer',null,'primary'):'';filters.push(['active','Active'],['inactive','Inactive']);}
  if(page==='team'){action=admin()?button('new-user','＋ Add account',null,'primary'):'';filters=[['all','All roles'],['ADMIN','Administrator'],['OPERATOR','Operator'],['VIEWER','Viewer']];}
  $('#content').innerHTML=pageHeader(action)+(page==='team'?'<div class="notice"><strong>Administrator</strong>: all actions and accounts. <strong>Operator</strong>: orders, customers and stock adjustments. <strong>Viewer</strong>: read-only access.</div>':'')+
    '<section class="panel"><div class="table-tools"><label class="search"><span aria-hidden="true">⌕</span><input id="query" type="search" placeholder="Search '+e(titles[page].toLowerCase())+'…" aria-label="Search"></label><select class="filter" id="filter" aria-label="Filter">'+filters.map(x=>'<option value="'+x[0]+'">'+e(x[1])+'</option>').join('')+'</select></div><div id="table-content"></div></section>';
  $('#query').value=state.query;$('#filter').value=state.filter;
  $('#query').addEventListener('input',ev=>{state.query=ev.target.value;state.pageNum=1;renderRows();});
  $('#filter').addEventListener('change',ev=>{state.filter=ev.target.value;state.pageNum=1;renderRows();});
  renderRows();
}
function renderRows(){
  const page=state.page, q=state.query.trim().toLowerCase(), f=state.filter;
  let columns, rows, makeRow;
  if(page==='customers'){
    columns=['Customer','Email','Status','Created','Actions'];
    rows=state.data.customers.filter(c=>(f==='all'||(f==='active')===c.active)&&[c.name,c.email,c.id].some(x=>String(x).toLowerCase().includes(q)));
    makeRow=c=>'<tr><td><strong>'+e(c.name)+'</strong><small>#'+c.id+'</small></td><td>'+e(c.email)+'</td><td>'+activeTag(c.active)+'</td><td>'+e(date(c.created_at))+'</td><td>'+ (canWrite()?button('edit-customer','Edit',c.id):'—')+'</td></tr>';
  }else if(page==='products'){
    columns=['Product','SKU','Price','Stock','Status','Actions'];
    rows=state.data.products.filter(p=>(f==='all'||(f==='active')===p.active)&&[p.name,p.sku,p.id].some(x=>String(x).toLowerCase().includes(q)));
    makeRow=p=>'<tr><td><strong>'+e(p.name)+'</strong><small>#'+p.id+'</small></td><td>'+e(p.sku)+'</td><td>'+e(money(p.price))+'</td><td>'+amount(p.stock)+'</td><td>'+activeTag(p.active)+'</td><td class="table-actions">'+(admin()?button('edit-product','Edit',p.id):'')+(canWrite()?button('adjust-stock','Stock',p.id):'')+(!canWrite()?'—':'')+'</td></tr>';
  }else if(page==='inventory'){
    columns=['Product','SKU','On hand','Stock level','Catalogue','Actions'];
    rows=state.data.products.filter(p=>(f==='all'||f==='low'&&p.stock>0&&p.stock<=5||f==='out'&&p.stock===0||f==='in'&&p.stock>5)&&[p.name,p.sku,p.id].some(x=>String(x).toLowerCase().includes(q)));
    makeRow=p=>'<tr><td><strong>'+e(p.name)+'</strong></td><td>'+e(p.sku)+'</td><td>'+amount(p.stock)+'</td><td>'+stockTag(p.stock)+'</td><td>'+activeTag(p.active)+'</td><td>'+(canWrite()?button('adjust-stock','Adjust',p.id):'—')+'</td></tr>';
  }else if(page==='orders'){
    columns=['Order','Customer','Status','Total','Created','Actions'];
    rows=state.data.orders.slice().reverse().filter(o=>(f==='all'||o.status===f)&&[o.id,customerName(o.customer_id),o.status,o.postal_code].some(x=>String(x).toLowerCase().includes(q)));
    makeRow=o=>'<tr><td><strong>#'+o.id+'</strong><small>'+o.items.length+' line(s)</small></td><td>'+e(customerName(o.customer_id))+'</td><td>'+orderTag(o.status)+'</td><td>'+e(money(o.total))+'</td><td>'+e(date(o.created_at))+'</td><td class="table-actions">'+button('view-order','View',o.id)+(canWrite()&&o.status==='CONFIRMED'?button('cancel-order','Cancel',o.id,'danger-button small'):'')+'</td></tr>';
  }else{
    columns=['Account','Email','Role','Status','Created'];
    rows=state.data.users.filter(u=>(f==='all'||u.role===f)&&[u.name,u.email,u.role].some(x=>String(x).toLowerCase().includes(q)));
    makeRow=u=>'<tr><td><strong>'+e(u.name)+'</strong></td><td>'+e(u.email)+'</td><td>'+tag(u.role)+'</td><td>'+activeTag(u.active)+'</td><td>'+e(date(u.created_at))+'</td></tr>';
  }
  const pages=Math.max(1,Math.ceil(rows.length/pageSize));state.pageNum=Math.min(Math.max(1,state.pageNum),pages);
  const start=(state.pageNum-1)*pageSize;
  $('#table-content').innerHTML=(rows.length?table(columns,rows.slice(start,start+pageSize).map(makeRow).join('')):empty('No matching records','Try a different search or add a new record.'))+
    '<div class="table-foot"><span>'+e(rows.length?((start+1)+'–'+Math.min(start+pageSize,rows.length)+' of '+rows.length):'0 records')+'</span><div class="pager"><button class="secondary small" data-action="prev" '+(state.pageNum<=1?'disabled':'')+'>Previous</button><span>'+state.pageNum+' / '+pages+'</span><button class="secondary small" data-action="next" '+(state.pageNum>=pages?'disabled':'')+'>Next</button></div></div>';
}
function field(label,name,options=''){return '<label>'+e(label)+'<input name="'+name+'" '+options+'></label>';}
function value(x){return 'value="'+e(x)+'"';}
function form(content,submitLabel='Save'){
  return '<form id="modal-form">'+content+'<p class="form-error" id="modal-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" id="modal-cancel">Cancel</button><button type="submit" class="primary">'+e(submitLabel)+'</button></div></form>';
}
function openModal(title,description,html,onSubmit){
  const dialog=$('#dialog');
  $('#dialog-title').textContent=title;$('#dialog-description').textContent=description;
  $('#dialog-body').innerHTML=html;busy=false;
  if(!dialog.open)dialog.showModal();
  if(onSubmit){
    const f=$('#modal-form'), submit=$('button[type=submit]',f), error=$('#modal-error');
    $('#modal-cancel').addEventListener('click',()=>{if(!busy)dialog.close();});
    f.addEventListener('submit',async ev=>{
      ev.preventDefault();if(busy)return;busy=true;submit.disabled=true;error.hidden=true;
      const label=submit.textContent;submit.textContent='Saving…';
      try{
        await onSubmit(new FormData(f),f);
        dialog.close();await refresh();
      }catch(err){error.textContent=err.message;error.hidden=false;}
      finally{busy=false;submit.disabled=false;submit.textContent=label;}
    });
  }
}
$('#dialog-close').addEventListener('click',()=>{if(!busy)$('#dialog').close();});
$('#dialog').addEventListener('cancel',ev=>{if(busy)ev.preventDefault();});
// Clear closed forms, including any password input, from the DOM.
$('#dialog').addEventListener('close',()=>{if(!$('#dialog').open)$('#dialog-body').replaceChildren();});
function customerModal(c){
  const edit=!!c;
  openModal(edit?'Edit customer':'Add customer',edit?'Update the customer name or active status.':'Create a customer record for future orders.',
    form('<div class="field-grid"><div class="span-all">'+field('Full name','name','required maxlength="100" '+value(c?.name||''))+'</div><div class="span-all">'+field('Email address','email','type="email" required maxlength="254" '+value(c?.email||'')+(edit?' disabled':''))+'</div>'+(edit?'<label class="check-label span-all"><input type="checkbox" name="active" '+(c.active?'checked':'')+'> Active customer</label>':'')+'</div>',edit?'Save changes':'Create customer'),
    async v=>{
      const body={name:v.get('name')};if(edit){body.active=v.has('active');}else body.email=v.get('email');
      await api(edit?'/customers/'+c.id:'/customers',{method:edit?'PATCH':'POST',body});
      toast(edit?'Customer updated.':'Customer created.');
    });
}
function productModal(p){
  const edit=!!p;
  openModal(edit?'Edit product':'Add product',edit?'Update product details. Use Inventory to adjust stock.':'Create a new catalogue item.',
    form('<div class="field-grid">'+field('SKU','sku','required maxlength="40" '+value(p?.sku||'')+(edit?' disabled':''))+field('Product name','name','required maxlength="120" '+value(p?.name||''))+field('Price (INR)','price','type="number" required min="0.01" max="9999999999.99" step="0.01" '+value(p?.price||''))+
    (!edit?field('Initial stock','stock','type="number" required min="0" max="1000000000" step="1" value="0"'):'<label class="check-label"><input type="checkbox" name="active" '+(p.active?'checked':'')+'> Active product</label>')+'</div>',edit?'Save changes':'Create product'),
    async v=>{
      const body={name:v.get('name'),price:v.get('price')};
      if(edit)body.active=v.has('active');else{body.sku=v.get('sku');body.stock=Number(v.get('stock'));}
      await api(edit?'/products/'+p.id:'/products',{method:edit?'PATCH':'POST',body});toast(edit?'Product updated.':'Product created.');
    });
}
function stockModal(p){
  openModal('Adjust inventory',p.name+' · '+p.stock+' units currently available',
    form(field('Quantity adjustment','delta','type="number" required min="-1000000000" max="1000000000" step="1" placeholder="e.g. 5 or -3"')+'<p class="section-caption">Enter a positive number to add stock or a negative number to remove stock.</p>','Update stock'),
    async v=>{
      const delta=Number(v.get('delta'));if(delta===0)throw Error('Enter a non-zero adjustment.');
      await api('/products/'+p.id+'/stock',{method:'POST',body:{delta}});toast('Inventory updated.');
    });
}
function orderModal(){
  const customers=state.data.customers.filter(c=>c.active), products=state.data.products.filter(p=>p.active&&p.stock>0);
  if(!customers.length||!products.length){toast('Add an active customer and a product with stock before creating an order.',true);return;}
  const key='web-'+crypto.randomUUID();
  const options=products.map(p=>'<option value="'+p.id+'">'+e(p.name+' · '+p.stock+' available · '+money(p.price))+'</option>').join('');
  openModal('New order','Select a customer and order items. Inventory is reserved on confirmation.',
    form('<div class="field-grid"><label class="span-all">Customer<select name="customer_id" aria-label="Customer" required>'+customers.map(c=>'<option value="'+c.id+'">'+e(c.name+' · '+c.email)+'</option>').join('')+'</select></label>'+
    field('Delivery PIN code','postal_code','required inputmode="numeric" pattern="[1-9][0-9]{5}" maxlength="6" placeholder="201310"')+'</div><p class="section-caption">Order items</p><div id="order-lines"></div><button class="secondary small" id="add-line" type="button">＋ Add item</button><div class="order-estimate"><span>Estimated subtotal (excludes shipping)</span><strong id="estimate">₹0</strong></div><p class="section-caption">Final prices and shipping are calculated by the API. If a request times out, retry this same form to avoid duplicates.</p>','Confirm order'),
    async (v,f)=>{
      const items=[...f.querySelectorAll('.line-row')].map(row=>({product_id:Number($('select',row).value),quantity:Number($('input',row).value)}));
      if(new Set(items.map(x=>x.product_id)).size!==items.length)throw Error('Each product may appear only once.');
      const result=await api('/orders',{method:'POST',headers:{'Idempotency-Key':key},body:{customer_id:Number(v.get('customer_id')),postal_code:String(v.get('postal_code')),items}});
      toast('Order #'+result.data.id+(result.status===200?' retrieved (no duplicate).':' confirmed · '+money(result.data.total)));
    });
  const container=$('#order-lines');
  function estimate(){
    let total=0;container.querySelectorAll('.line-row').forEach(row=>{
      const p=products.find(x=>x.id===Number($('select',row).value));
      total+=Number(p?.price||0)*Number($('input',row).value||0);
    });$('#estimate').textContent=money(total);
    container.querySelectorAll('.line-row button').forEach(b=>b.disabled=container.children.length===1);
  }
  function addLine(){
    if(container.children.length>=Math.min(50,products.length))return;
    const row=document.createElement('div');row.className='line-row';
    row.innerHTML='<label>Product<select required aria-label="Product">'+options+'</select></label><label>Quantity<input required type="number" min="1" max="10000" step="1" value="1"></label><button type="button" class="secondary icon-btn" aria-label="Remove item">×</button>';
    const used=new Set([...container.querySelectorAll('select')].map(s=>Number(s.value)));
    const next=products.find(p=>!used.has(p.id));if(next)$('select',row).value=next.id;
    $('button',row).addEventListener('click',()=>{row.remove();estimate();});
    row.addEventListener('input',estimate);container.append(row);estimate();
  }
  $('#add-line').addEventListener('click',addLine);addLine();
}
function orderDetails(o){
  const detail=(name,val)=>'<div class="detail"><span>'+e(name)+'</span><strong>'+e(val)+'</strong></div>';
  const rows=o.items.map(x=>'<tr><td>'+e(productName(x.product_id))+'</td><td>'+x.quantity+'</td><td>'+e(money(x.unit_price))+'</td><td>'+e(money(Number(x.unit_price)*x.quantity))+'</td></tr>').join('');
  openModal('Order #'+o.id,'Order details and stored price snapshots.',
    '<div class="details-grid">'+detail('Customer',customerName(o.customer_id))+detail('Status',o.status)+detail('Delivery PIN',o.postal_code)+detail('Created',date(o.created_at))+detail('Subtotal',money(o.subtotal))+detail('Shipping',money(o.shipping_fee))+detail('Total',money(o.total))+(o.cancelled_at?detail('Cancelled',date(o.cancelled_at)):'')+'</div>'+table(['Product','Qty','Unit price','Line total'],rows)+(canWrite()&&o.status==='CONFIRMED'?'<div class="form-footer">'+button('cancel-order','Cancel order',o.id,'danger-button')+'</div>':''));
}
function cancelModal(o){
  openModal('Cancel order #'+o.id,'Cancellation restores reserved inventory exactly once.',
    form('<p>Cancel this order for '+e(customerName(o.customer_id))+'? This changes its status to cancelled and restores all ordered units.</p>','Confirm cancellation'),
    async()=>{await api('/orders/'+o.id+'/cancel',{method:'POST'});toast('Order cancelled; stock restored.');});
}
function userModal(){
  openModal('Add workspace account','Choose the appropriate permission level for the user.',
    form('<div class="field-grid">'+field('Full name','name','required maxlength="100"')+field('Email','email','required type="email" maxlength="254"')+
    '<label class="span-all">Password<input name="password" type="password" autocomplete="new-password" required minlength="12" maxlength="128"></label><label class="span-all">Role<select name="role" aria-label="Role"><option value="VIEWER">Viewer — read-only</option><option value="OPERATOR">Operator — orders, customers, stock</option><option value="ADMIN">Administrator — all permissions</option></select></label></div>','Create account'),
    async v=>{await api('/users',{method:'POST',body:Object.fromEntries(v)});toast('Workspace account created.');});
}
function handleAction(ev){
 const b=ev.target.closest('button[data-action]');if(!b||b.disabled)return;
 const id=Number(b.dataset.id), a=b.dataset.action, d=state.data;
 if(a==='refresh')refresh();else if(a==='prev'){state.pageNum--;renderRows();}else if(a==='next'){state.pageNum++;renderRows();}
 else if(a==='new-customer'&&canWrite())customerModal();
 else if(a==='edit-customer'&&canWrite())customerModal(d.customers.find(x=>x.id===id));
 else if(a==='new-product'&&admin())productModal();
 else if(a==='edit-product'&&admin())productModal(d.products.find(x=>x.id===id));
 else if(a==='adjust-stock'&&canWrite())stockModal(d.products.find(x=>x.id===id));
 else if(a==='new-order'&&canWrite())orderModal();
 else if(a==='view-order')orderDetails(d.orders.find(x=>x.id===id)||d.dashboard.recent_orders.find(x=>x.id===id));
 else if(a==='cancel-order'&&canWrite())cancelModal(d.orders.find(x=>x.id===id));
 else if(a==='new-user'&&admin())userModal();
}
$('#content').addEventListener('click',handleAction);
$('#dialog-body').addEventListener('click',handleAction);
(async()=>{
  if(state.token){
    try{const {data}=await api('/auth/me');showWorkspace(data);}
    catch{loginView();}
  }else loginView();
})();
