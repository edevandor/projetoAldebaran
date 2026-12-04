const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
(async()=>{
const root=path.resolve(__dirname,'..'),release=process.argv[2]||path.resolve(root,'build',JSON.parse(fs.readFileSync(path.join(root,'build/current.json'))).path);
const artifacts=path.resolve(process.env.BROWSER_ARTIFACTS_DIR||path.join(root,'build','browser-artifacts'));
fs.mkdirSync(artifacts,{recursive:true});
const layoutBaseline=process.argv[3]&&path.resolve(process.argv[3]);
const launchOptions={headless:true,args:['--no-sandbox']};if(process.env.CHROME_BIN)launchOptions.executablePath=process.env.CHROME_BIN;
const browser=await chromium.launch(launchOptions);
let count=0; const report=[];
const chartShape=(page,index=0)=>page.evaluate(index=>{const id=['a','b','c','d'][index],o=echarts.getInstanceByDom(document.getElementById('chart-'+id)).getOption();return {title:document.getElementById('title-'+id).textContent,types:o.series.map(s=>s.type),names:o.series.map(s=>s.name),stacks:o.series.map(s=>s.stack??null),colors:o.series.map(s=>s.itemStyle?.color??null),series:o.series.map(s=>[...s.data]),categories:o.yAxis?.[0]?.data??null};},index);
const signedTooltipText=(page,index=0)=>page.evaluate(index=>{const id=['a','b','c','d'][index],o=echarts.getInstanceByDom(document.getElementById('chart-'+id)).getOption(),tooltip=Array.isArray(o.tooltip)?o.tooltip[0]:o.tooltip,formatter=tooltip.formatter;return formatter([{axisValueLabel:'Exemplo',seriesName:o.series[0].name,value:100},{axisValueLabel:'Exemplo',seriesName:o.series[1].name,value:-10}]);},index);
const overviewMachineChart=page=>page.evaluate(()=>{const o=echarts.getInstanceByDom(document.getElementById('chart-d')).getOption(),start=document.getElementById('start').value,end=document.getElementById('end').value,grain=document.getElementById('grain').value,rows=D.hvac.conjuntos.filter(r=>r.dia>=start&&r.dia<=end),bucket=d=>{if(grain==='month')return d.slice(0,7);if(grain==='week'){const date=new Date(d+'T00:00:00Z');date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);return date.toISOString().slice(0,10);}return d;},periods=o.xAxis[0].data;return {title:document.getElementById('title-d').textContent,types:o.series.map(s=>s.type),names:o.series.map(s=>s.name),stacks:o.series.map(s=>s.stack??null),colors:o.series.map(s=>s.itemStyle?.color??null),series:o.series.map(s=>[...s.data]),expected:['vendido','devolvido'].map((field,index)=>periods.map(period=>rows.filter(r=>bucket(r.dia)===period).reduce((sum,r)=>sum+r[field],0)*(index===1?-1:1)))};});
const sellerChart=page=>page.evaluate(()=>{const o=echarts.getInstanceByDom(document.getElementById('chart-a')).getOption();return {periods:o.xAxis[0].data,sold:o.series[0].data,returned:o.series[1].data};});
const expectedSellerChart=(page,start,end,grain)=>page.evaluate(({start,end,grain})=>{const seller=document.getElementById('seller').value,rows=D.vendedores.valores.filter(r=>r.dia>=start&&r.dia<=end&&(!seller||r.nome===seller)),periods=[],t0=Date.parse(start+'T00:00:00Z'),t1=Date.parse(end+'T00:00:00Z');for(let t=t0;t<=t1;t+=86400000){const d=new Date(t).toISOString().slice(0,10),date=new Date(d+'T00:00:00Z');if(grain==='week')date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);const key=grain==='week'?date.toISOString().slice(0,10):grain==='month'?d.slice(0,7):d;if(!periods.includes(key))periods.push(key);}const total=(period,field)=>rows.filter(r=>{const date=new Date(r.dia+'T00:00:00Z');if(grain==='week')date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);return (grain==='week'?date.toISOString().slice(0,10):grain==='month'?r.dia.slice(0,7):r.dia)===period;}).reduce((sum,r)=>sum+r[field],0)/100;return {periods,sold:periods.map(p=>total(p,'vendido')),returned:periods.map(p=>-total(p,'devolvido'))};},{start,end,grain});
const comparisonChart=page=>page.evaluate(()=>{const o=echarts.getInstanceByDom(document.getElementById('chart-b')).getOption(),start=document.getElementById('start').value,end=document.getElementById('end').value,v=D.vendedores.valores.filter(r=>r.dia>=start&&r.dia<=end),machines=D.vendedores.maquinas.filter(r=>r.dia>=start&&r.dia<=end),selected=document.getElementById('seller').value,names=[...new Set([...v,...machines].map(r=>r.nome))].sort((a,b)=>a===selected?-1:b===selected?1:a.localeCompare(b,'pt-BR'));return {title:document.getElementById('title-b').textContent,types:o.series.map(s=>s.type),seriesNames:o.series.map(s=>s.name),names:o.yAxis[0].data,expectedNames:names,stacks:o.series.map(s=>s.stack??null),colors:o.series.map(s=>s.itemStyle?.color??null),series:o.series.map(s=>[...s.data]),expected:[names.map(n=>v.filter(r=>r.nome===n).reduce((sum,r)=>sum+r.vendido,0)/100),names.map(n=>-v.filter(r=>r.nome===n).reduce((sum,r)=>sum+r.devolvido,0)/100)]};});
const chartA=page=>page.evaluate(()=>{const o=echarts.getInstanceByDom(document.getElementById('chart-a')).getOption();return {periods:[...o.xAxis[0].data],series:o.series.map(s=>[...s.data])};});
const expectedChartA=(page,start,end,grain,domain,fields,divisor=1)=>page.evaluate(({start,end,grain,domain,fields,divisor})=>{let rows=(domain==='sales'?D.vendas.dias:D.hvac.conjuntos).filter(r=>r.dia>=start&&r.dia<=end);if(domain==='machines'){const brand=document.getElementById('brand').value,btu=document.getElementById('btu').value;rows=rows.filter(r=>(!brand||r.marca===brand)&&(!btu||String(r.btu)===btu));}const periods=[],t0=Date.parse(start+'T00:00:00Z'),t1=Date.parse(end+'T00:00:00Z');for(let t=t0;t<=t1;t+=86400000){const d=new Date(t).toISOString().slice(0,10),date=new Date(d+'T00:00:00Z');if(grain==='week')date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);const key=grain==='week'?date.toISOString().slice(0,10):grain==='month'?d.slice(0,7):d;if(!periods.includes(key))periods.push(key);}const bucket=r=>{const date=new Date(r.dia+'T00:00:00Z');if(grain==='week')date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);return grain==='week'?date.toISOString().slice(0,10):grain==='month'?r.dia.slice(0,7):r.dia;};return {periods,series:fields.map(field=>periods.map(period=>rows.filter(r=>bucket(r)===period).reduce((sum,r)=>sum+r[field],0)*(field==='devolvido'?-1:1)/divisor))};},{start,end,grain,domain,fields,divisor});
for(const name of fs.readdirSync(path.join(release,'dashboards')).filter(f=>f.endsWith('.html'))){
const page=await browser.newPage({viewport:{width:1600,height:1100},offline:true});let errors=[],network=[];
page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
await page.goto('file://'+path.join(release,'dashboards',name));await page.waitForFunction(()=>window.__lastRender);await page.locator('[data-tab="geral"]').click();
assert.equal(await page.locator('[data-preset="Oct"]').count(),0);count++;
const dateDisplay=await page.evaluate(()=>{
 const {inicio,fim}=D.meta.periodo;
 const labels=echarts.getInstanceByDom(document.getElementById('chart-a')).getOption().xAxis[0].axisLabel.formatter;
 return {inicio,fim,years:[...document.querySelectorAll('[data-period-years]')].map(el=>el.textContent),
   first:labels(inicio.slice(0,7)),last:labels(fim.slice(0,7))};
});
const presetYear=page.getByRole('combobox',{name:'ANO'});
const snapshotYears=await page.evaluate(()=>[...new Set(D.vendas.dias.map(row=>row.dia.slice(0,4)))].sort());
assert.deepEqual(await presetYear.locator('option').allTextContents(),snapshotYears);
assert.equal(await presetYear.inputValue(),snapshotYears.at(-1));count+=2;
if(dateDisplay.inicio.slice(0,4)!==dateDisplay.fim.slice(0,4)){
 const expectedYears=dateDisplay.inicio.slice(0,4)+'–'+dateDisplay.fim.slice(0,4);
 assert.deepEqual(dateDisplay.years,[expectedYears,expectedYears,expectedYears]);
 const monthLabel=d=>d.slice(5,7)+'/'+d.slice(2,4);
 assert.equal(dateDisplay.first,monthLabel(dateDisplay.inicio));
 assert.equal(dateDisplay.last,monthLabel(dateDisplay.fim));
 await page.locator('[data-preset="Q4"]').click();
 assert.equal(await page.locator('#start').inputValue(),dateDisplay.fim.slice(0,4)+'-10-01');
 assert.equal(await page.locator('#end').inputValue(),dateDisplay.fim);
 if(dateDisplay.inicio==='2024-09-01' && snapshotYears.includes('2025')){
   await presetYear.selectOption('2024');
   assert.equal(await page.locator('#end').inputValue(),dateDisplay.fim);
   assert.equal(await page.locator('[data-preset="Q4"].selected').count(),0);
   assert.ok(await page.locator('[data-preset="Q1"]').isDisabled());
   assert.ok(await page.locator('[data-preset="Q2"]').isDisabled());
   await page.locator('[data-preset="Q3"]').click();
   assert.deepEqual(await page.evaluate(()=>[window.__lastRender.start,window.__lastRender.end]),
     ['2024-09-01','2024-09-30']);
   await presetYear.selectOption('2025');
   await page.locator('[data-preset="Q2"]').click();
   assert.deepEqual(await page.evaluate(()=>[window.__lastRender.start,window.__lastRender.end]),
     ['2025-04-01','2025-06-30']);
   await page.locator('[data-preset="all"]').click();
   assert.deepEqual(await page.evaluate(()=>[window.__lastRender.start,window.__lastRender.end]),
     [dateDisplay.inicio,dateDisplay.fim]);
   assert.equal(await presetYear.inputValue(),'2025');
   await presetYear.selectOption(snapshotYears.at(-1));
   count+=8;
 }
 await page.locator('[data-preset="all"]').click();
 count+=5;
}
assert.deepEqual(await page.evaluate(()=>({linhas:window.__lastRender.linhas,liquido:window.__lastRender.liquido,conjuntosVendidos:window.__lastRender.conjuntosVendidos,conjuntosDevolvidos:window.__lastRender.conjuntosDevolvidos})),await page.evaluate(()=>({linhas:D.vendas.dias.reduce((sum,r)=>sum+r.linhas,0),liquido:D.vendas.dias.reduce((sum,r)=>sum+r.liquido,0),conjuntosVendidos:D.hvac.conjuntos.reduce((sum,r)=>sum+r.vendido,0),conjuntosDevolvidos:D.hvac.conjuntos.reduce((sum,r)=>sum+r.devolvido,0)})));count+=4;
assert.equal(await page.evaluate(()=>D.vendas.dias.every(r=>r.devolvido>=0)&&D.hvac.conjuntos.every(r=>r.devolvido>=0)&&D.vendedores.valores.every(r=>r.devolvido>=0)&&D.vendedores.maquinas.every(r=>r.devolvido>=0)),true);count++;
const overviewEquipment=await overviewMachineChart(page);assert.equal(overviewEquipment.title,name==='01-executivo.html'?'Vendas e Devoluções de Máquinas':'Vendas e Devoluções');assert.deepEqual(overviewEquipment.types,['bar','bar']);assert.deepEqual(overviewEquipment.names,['Vendidos (+)','Devoluções (−)']);assert.deepEqual(overviewEquipment.stacks,['movimento','movimento']);assert.equal(overviewEquipment.colors[1],'#ff453a');assert.deepEqual(overviewEquipment.series,overviewEquipment.expected);assert.ok(overviewEquipment.series[1].some(value=>value<0));assert.ok((await signedTooltipText(page,3)).includes('Saldo líquido (soma): 90'));assert.equal(await page.locator('#kpis .kpi.negative .kpi-value').evaluate(e=>getComputedStyle(e).color),'rgb(255, 69, 58)');count+=8;
assert.deepEqual(await page.locator('#kpis .kpi-label').allTextContents(),['FATURAMENTO','VALOR VENDIDO','VALOR DEVOLVIDO','NFs DISTINTAS']);count++;
assert.equal(await page.locator('#title-b').innerText(),'Valor vendido atribuído por modelo');
if(name==='01-executivo.html') assert.equal(await page.locator('#title-c').innerText(),'Máquinas vendidas por marca');
const machineTab=await page.locator('[data-tab="hvac"]').innerText();assert.ok(machineTab.includes('Máquinas'));assert.ok(!machineTab.includes('HVAC'));assert.equal(await page.locator('[data-tab="geral"]').innerText().then(t=>t.replace(/\s+\d+$/,'').replace(/\s+/g,'').trim()),'◈VisãoGeral');count+=2;
assert.equal(await page.locator('#section-meta').count(),0);assert.ok(!(await page.locator('body').innerText()).includes('SNAPSHOT RECONCILIADO / NÃO É TEMPO REAL'));count++;
const overviewRange=await page.evaluate(()=>D.meta.periodo),overviewFields=['01-executivo.html','05-temporal.html'].includes(name)?['liquido']:['vendido','devolvido'];for(const grain of ['day','week','month']){await page.locator('#grain').selectOption(grain);const expected=await expectedChartA(page,overviewRange.inicio,overviewRange.fim,grain,'sales',overviewFields,100);if(name==='05-temporal.html'&&grain==='day')assert.deepEqual((await chartShape(page)).types,['heatmap']);else assert.deepEqual(await chartA(page),expected);assert.equal(await page.evaluate(()=>new Set(tableData.map(r=>r[0])).size),expected.periods.length);assert.ok((await page.locator('#hint-a').innerText()).includes('Agrupamento '+({day:'diário',week:'semanal',month:'mensal'}[grain])));count+=3;}await page.locator('#grain').selectOption('month');if(name==='05-temporal.html')assert.ok((await chartShape(page)).title.includes('Valor líquido por período'));
if(name==='01-executivo.html'){assert.equal(await page.locator('h1').innerText(),'Informações em Primeiro Plano.');count++;}
if(name==='01-executivo.html'){
 const initialBilling=await chartShape(page),initialNet=await page.evaluate(()=>D.vendas.dias.reduce((sum,r)=>sum+r.liquido,0));assert.equal(initialBilling.title,'Faturamento ao Longo do Tempo');assert.deepEqual(initialBilling.types,['bar']);assert.deepEqual(initialBilling.names,['']);assert.equal(Math.round(initialBilling.series[0].reduce((sum,value)=>sum+value,0)*100),initialNet);count+=4;
}
if(name==='01-executivo.html'){
 await page.locator('[data-tab="vendedores"]').click();
 assert.equal(await page.locator('#scope').innerText(),'Escopo: valores de todas as linhas · máquinas HVAC reconhecidas · todos os responsáveis · catálogo parcial');
 assert.deepEqual(await page.locator('#kpis .kpi-label').allTextContents(),['VALOR VENDIDO','VALOR DEVOLVIDO','MÁQUINAS VENDIDAS','MÁQUINAS DEVOLVIDAS']);
 assert.equal(await page.locator('#seller-filter small').innerText(),'Valores: todas as linhas de vw_itens_venda. Máquinas: HVAC reconhecido; os demais seguem na comparação.');
 assert.equal(await page.locator('#kpis .kpi-value').nth(3).evaluate(e=>getComputedStyle(e).color),await page.locator('#kpis .kpi-value').nth(1).evaluate(e=>getComputedStyle(e).color));
 count+=5;
 const sellerShape=await chartShape(page),sellerFull=await sellerChart(page),sellerComparison=await comparisonChart(page);
 assert.equal(sellerShape.title,'Vendas e Devoluções');assert.deepEqual(sellerShape.types,['bar','bar']);assert.deepEqual(sellerShape.names,['Vendas (+)','Devoluções (−)']);assert.deepEqual(sellerShape.stacks,['movimento','movimento']);assert.equal(sellerShape.colors[1],'#ff453a');assert.ok(sellerFull.returned.some(value=>value<0));assert.ok((await page.locator('#hint-a').innerText()).includes('líquido = vendas − devoluções'));assert.ok((await signedTooltipText(page)).includes('Saldo líquido (soma): R$ 90,00'));assert.equal(await page.locator('#kpis .kpi.negative .kpi-value').nth(0).evaluate(e=>getComputedStyle(e).color),'rgb(255, 69, 58)');
 assert.equal(sellerComparison.title,'Comparação Individual');assert.deepEqual(sellerComparison.types,['bar','bar']);assert.deepEqual(sellerComparison.seriesNames,['Vendas (+)','Devoluções (−)']);assert.deepEqual(sellerComparison.stacks,['movimento','movimento']);assert.equal(sellerComparison.colors[1],'#ff453a');assert.deepEqual(sellerComparison.names,sellerComparison.expectedNames);assert.deepEqual(sellerComparison.series,sellerComparison.expected);assert.ok(sellerComparison.series[1].some(value=>value<0));assert.ok((await signedTooltipText(page,1)).includes('Saldo líquido (soma): R$ 90,00'));
 const sellerTable=await page.evaluate(()=>({heads:tableHeads,returns:tableData.map(row=>row[3])}));assert.equal(sellerTable.heads[3],'Devoluções');assert.ok(sellerTable.returns.every(value=>!value.includes('-')));count+=8;
 await page.waitForTimeout(1150);assert.equal(await page.locator('#kpis .kpi-value').nth(3).innerText(),
   await page.evaluate(()=>num(D.vendedores.maquinas.reduce((total,row)=>total+row.devolvido,0))));
 assert.deepEqual(await page.locator('nav button').evaluateAll(es=>es.map(e=>e.dataset.tab)),['geral','hvac','vendedores','qualidade']);
 const choice=await page.locator('#seller option').evaluateAll(options=>options.find(option=>option.textContent.trim().toUpperCase()==='FULANO')?.value);
 assert.ok(choice);
 const reconciliation=await page.evaluate(()=>{
   const totals=rows=>['vendido','devolvido'].map(field=>rows.reduce((total,row)=>total+row[field],0));
   return {sales:totals(D.vendas.dias),sellerSales:totals(D.vendedores.valores),
     machines:totals(D.hvac.conjuntos),sellerMachines:totals(D.vendedores.maquinas)};
 });
 assert.deepEqual(reconciliation.sellerSales,reconciliation.sales);
 assert.deepEqual(reconciliation.sellerMachines,reconciliation.machines);
 count+=2;
 await page.locator('[data-preset="Q2"]').click();await page.locator('#grain').selectOption('week');
 await page.locator('#seller').selectOption(choice);await page.waitForTimeout(1200);
 const result=await page.evaluate(()=>({rows:tableData,heads:tableHeads,names:[...new Set(tableData.map(r=>r[1]))],expected:D.vendedores.valores.filter(r=>r.dia>='2031-04-01'&&r.dia<='2031-06-30'&&r.nome===document.querySelector('#seller').value).reduce((a,r)=>a+r.vendido,0)}));
 assert.ok(result.names.includes(choice));assert.equal(await page.locator('#kpis .kpi-value').first().innerText(),await page.evaluate(v=>new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL',maximumFractionDigits:0}).format(v/100),result.expected));
 const p=page.waitForEvent('download');await page.locator('#export').click();const dl=await p;const csv=fs.readFileSync(await dl.path(),'utf8');assert.ok(csv.includes(choice));assert.ok(csv.includes(result.heads[0]));assert.ok(csv.toUpperCase().includes('FULANO'));count+=7;
 for(const [grain,buckets] of [['week',14],['month',3],['day',91]]){await page.locator('#grain').selectOption(grain);const actual=await sellerChart(page);assert.deepEqual(actual,await expectedSellerChart(page,'2031-04-01','2031-06-30',grain));assert.equal(actual.periods.length,buckets);assert.ok((await page.locator('#hint-a').innerText()).includes('Agrupamento '+({day:'diário',week:'semanal',month:'mensal'}[grain])));count+=3;}
 for(const [grain,buckets] of [['day',31],['month',2],['week',5]]){await page.locator('#grain').selectOption(grain);await page.locator('#start').fill('2031-04-01');await page.locator('#end').fill('2031-05-01');await page.locator('#end').dispatchEvent('change');const actual=await sellerChart(page);assert.deepEqual(actual,await expectedSellerChart(page,'2031-04-01','2031-05-01',grain));assert.equal(actual.periods.length,buckets);count+=2;}
 await page.locator('#end').fill('2031-05-02');await page.locator('#end').dispatchEvent('change');const weekChart=await sellerChart(page);assert.deepEqual(weekChart,await expectedSellerChart(page,'2031-04-01','2031-05-02','week'));assert.equal(weekChart.periods.length,5);assert.deepEqual([weekChart.periods[0],weekChart.periods.at(-1)],['2031-03-31','2031-04-28']);count+=3;
 await page.locator('[data-tab="geral"]').click();await page.locator('[data-preset="Q2"]').click();
 assert.equal(await page.locator('#title-a').innerText(),'Faturamento ao Longo do Tempo');await page.locator('#grain').selectOption('week');const q2Overview=await chartA(page);assert.deepEqual(q2Overview,await expectedChartA(page,'2031-04-01','2031-06-30','week','sales',['liquido'],100));assert.equal(q2Overview.periods.length,14);assert.deepEqual([q2Overview.periods[0],q2Overview.periods.at(-1)],['2031-03-31','2031-06-30']);assert.ok((await page.locator('#hint-a').innerText()).includes('Agrupamento semanal'));
 const q2BillingShape=await chartShape(page),q2Liquid=await page.evaluate(()=>D.vendas.dias.filter(r=>r.dia>='2031-04-01'&&r.dia<='2031-06-30').reduce((sum,r)=>sum+r.liquido,0)/100);assert.deepEqual(q2BillingShape.types,['bar']);assert.equal(q2BillingShape.series.length,1);assert.ok(Math.abs(q2BillingShape.series[0].reduce((sum,value)=>sum+value,0)-q2Liquid)<0.01);const billingTable=await page.evaluate(()=>{const grain=document.getElementById('grain').value,bucket=d=>{if(grain==='month')return d.slice(0,7);if(grain==='week'){const date=new Date(d+'T00:00:00Z');date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);return date.toISOString().slice(0,10);}return d;},brl=new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'});return {heads:tableHeads.slice(0,4),rows:tableData.map(row=>row.slice(0,4)),expected:tableData.map(([period])=>{const rows=D.vendas.dias.filter(r=>r.dia>='2031-04-01'&&r.dia<='2031-06-30'&&bucket(r.dia)===period),total=key=>rows.reduce((sum,r)=>sum+r[key],0);return [period,brl.format(total('vendido')/100),brl.format(total('devolvido')/100),brl.format(total('liquido')/100)];})};});assert.deepEqual(billingTable.heads,['Período','Vendido','Devolvido','Líquido']);assert.deepEqual(billingTable.rows,billingTable.expected);assert.ok(billingTable.rows.every(row=>!row[2].includes('-')));count+=10;
 for(const [grain,buckets] of [['day',91],['week',14],['month',3]]){await page.locator('#grain').selectOption(grain);assert.deepEqual(await chartA(page),await expectedChartA(page,'2031-04-01','2031-06-30',grain,'sales',['liquido'],100));assert.equal(await page.evaluate(()=>new Set(tableData.map(r=>r[0])).size),buckets);assert.equal(await page.evaluate(()=>echarts.getInstanceByDom(document.getElementById('chart-d')).getOption().xAxis[0].data.length),buckets);count+=3;}
 for(const [grain,buckets] of [['day',31],['month',2],['week',5]]){await page.locator('#grain').selectOption(grain);await page.locator('#start').fill('2031-04-01');await page.locator('#end').fill('2031-05-01');await page.locator('#end').dispatchEvent('change');const actual=await chartA(page);assert.deepEqual(actual,await expectedChartA(page,'2031-04-01','2031-05-01',grain,'sales',['liquido'],100));assert.equal(actual.periods.length,buckets);assert.equal(await page.evaluate(()=>new Set(tableData.map(r=>r[0])).size),buckets);count+=3;}
 await page.locator('#grain').selectOption('week');await page.locator('#end').fill('2031-05-02');await page.locator('#end').dispatchEvent('change');const overview32=await chartA(page);assert.deepEqual(overview32,await expectedChartA(page,'2031-04-01','2031-05-02','week','sales',['liquido'],100));assert.equal(overview32.periods.length,5);assert.deepEqual([overview32.periods[0],overview32.periods.at(-1)],['2031-03-31','2031-04-28']);count+=4;
 await page.locator('[data-preset="all"]').click();await page.locator('#grain').selectOption('day');await page.locator('#scrub').evaluate(el=>{el.value=months.indexOf('2031-05');el.dispatchEvent(new Event('input',{bubbles:true}));});assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-05-01');let mayOverview=await chartA(page);assert.deepEqual(mayOverview,await expectedChartA(page,'2031-05-01','2031-05-31','day','sales',['liquido'],100));assert.equal(mayOverview.periods.length,31);await page.locator('#next').click();assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-06-01');assert.equal(await page.evaluate(()=>window.__lastRender.end),'2031-06-30');const juneOverview=await chartA(page);assert.deepEqual(juneOverview,await expectedChartA(page,'2031-06-01','2031-06-30','day','sales',['liquido'],100));assert.equal(juneOverview.periods.length,30);await page.locator('#prev').click();assert.deepEqual(await chartA(page),mayOverview);count+=8;
 await page.locator('[data-preset="all"]').click();await page.locator('#grain').selectOption('month');
}
const coverageText=()=>page.evaluate(()=>{const q=D.hvac.qualidade.filter(r=>r.dia>=window.__lastRender.start&&r.dia<=window.__lastRender.end),all=q.reduce((s,r)=>s+r.linhas,0),mapped=q.filter(r=>r.status!=='nao_mapeado_catalogo').reduce((s,r)=>s+r.linhas,0);return 'Catálogo parcial: '+(all?(mapped/all*100).toFixed(1)+'% das linhas mapeadas (não representa cobertura de aparelhos).':'sem linhas na seleção.')+' Valor por máquina é rateado das linhas alocadas.'});
const initialFootnote=await coverageText();assert.equal(await page.locator('#footnote').innerText(),initialFootnote);count++;
await page.locator('#motion').click();
const displayed=await page.locator('#kpis .kpi-value').allTextContents(),expected=await page.evaluate(()=>{const brl=new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL',maximumFractionDigits:0}),n=new Intl.NumberFormat('pt-BR');return [brl.format(window.__lastRender.liquido/100),brl.format(window.__lastRender.vendido/100),brl.format(window.__lastRender.devolvido/100),n.format(window.__lastRender.nfs)];});assert.deepEqual(displayed,expected);count++;
assert.deepEqual(await page.locator('#kpis .kpi-note').evaluateAll(es=>es.map(e=>[e.hidden,e.innerText.trim()])),[[true,''],[true,''],[true,''],[false,'Somente notas com valor de venda positivo']]);count++;
assert.equal(await page.locator('#kpis .kpi:nth-child(2) .kpi-value').evaluate(e=>getComputedStyle(e).color),'rgb(216, 250, 99)');count++;
assert.equal(await page.locator('[data-tab="partes"]').count(),0);count++;
// Cada painel precisa manter filtros, valores e exportação consistentes nas quatro áreas.
for(const area of ['geral','hvac','vendedores','qualidade']){
 if(!(await page.locator(`[data-tab="${area}"]`).isVisible())) continue;
 await page.locator(`[data-tab="${area}"]`).click();
 const state=await page.evaluate(()=>{
   const range=r=>r.dia>=$('start').value&&r.dia<=$('end').value;
   const total=(rows,key)=>rows.filter(range).reduce((sum,r)=>sum+(r[key]||0),0);
   return {area:window.__lastRender.tab, sales:total(D.vendas.dias,'liquido'),
     salesShown:window.__lastRender.liquido, machines:total(D.hvac.conjuntos,'devolvido'),
     machinesShown:window.__lastRender.conjuntosDevolvidos,heads:tableHeads,rows:tableData};
 });
 assert.equal(state.area,area);assert.equal(state.salesShown,state.sales);
 assert.equal(state.machinesShown,state.machines);assert.ok(state.heads.length>0);
 const downloadPromise=page.waitForEvent('download');await page.locator('#export').click();
 const csv=fs.readFileSync(await (await downloadPromise).path(),'utf8');
 assert.ok(csv.includes(state.heads[0]));assert.equal(csv.split('\r\n').length,state.rows.length+1);
 count+=6;
}
await page.locator('[data-tab="geral"]').click();await page.locator('#grain').selectOption('day');
const zeroDay=await page.evaluate(()=>{const start=Date.parse($('start').value+'T00:00:00Z'),end=Date.parse($('end').value+'T00:00:00Z'),days=new Set(D.vendas.dias.map(r=>r.dia));for(let t=start;t<=end;t+=86400000){const d=new Date(t).toISOString().slice(0,10);if(!days.has(d))return d;}return null;});
assert.ok(zeroDay);
if(name==='05-temporal.html'){
 const item=await page.evaluate(day=>echarts.getInstanceByDom($('chart-a')).getOption().series[0].data.find(row=>row[0]===day),zeroDay);
 assert.equal(item[1],0);
}else{
 const chart=await chartA(page),index=chart.periods.indexOf(zeroDay);assert.ok(index>=0);assert.ok(chart.series.every(series=>series[index]===0));
}
count+=2;
await page.locator('#method').click();
assert.ok((await page.locator('#dictionary').innerText()).includes('Dias sem linhas'));
assert.ok((await page.locator('#provenance').innerText()).includes('Data sintética do processamento HVAC: 2026-12-03'));
await page.locator('#close-dialog').click();
assert.equal(await page.evaluate(()=>D.meta.hvac.processado_em),'2026-12-03T00:00:00+00:00');
assert.equal(await page.evaluate(()=>D.meta.releases.every(r=>r.dataDeExecucao==='2026-12-03T00:00:00+00:00')),true);
count+=4;
for(const tab of ['geral','hvac','qualidade']){
 await page.locator(`[data-tab="${tab}"]`).click();
 await page.waitForTimeout(150);
 assert.equal(await page.evaluate(()=>window.__lastRender.tab),tab);
 if(tab==='hvac'){assert.deepEqual(await page.locator('#kpis .kpi-label').allTextContents(),['SALDO COMERCIAL','MÁQUINAS VENDIDAS','MÁQUINAS DEVOLVIDAS','MODELOS VENDIDOS']);assert.equal(await page.locator('#scope').innerText(),'Escopo: máquinas reconhecidas · todos os responsáveis · filtros de marca/BTU ativos');const returned=await page.evaluate(()=>D.hvac.conjuntos.reduce((total,row)=>total+row.devolvido,0));assert.equal(await page.evaluate(()=>window.__lastRender.conjuntosDevolvidos),returned);assert.equal(await page.locator('#kpis .kpi-value').nth(2).innerText(),await page.evaluate(num=>new Intl.NumberFormat('pt-BR').format(num),returned));assert.equal(await page.locator('#kpis .machine-sales .kpi-value').evaluate(e=>getComputedStyle(e).color),'rgb(216, 250, 99)');assert.equal(await page.locator('#section-title').innerText(),name==='04-hvac.html'?'Vendas e Devoluções':'Inteligência Sobre o Maquinário');assert.equal(await page.locator('#title-b').innerText(),'Capacidades mais Vendidas');count+=7;}
 assert.equal(await page.locator('canvas').count(),4);
 assert.ok(await page.locator('#tbody tr').count()>0);count+=3;
}
await page.locator('[data-tab="hvac"]').click();await page.locator('#grain').selectOption('week');assert.equal(await page.locator('#title-a').innerText(),'Vendas e Devoluções');const allPeriod=await page.evaluate(()=>D.meta.periodo),allMachines=await chartA(page);assert.deepEqual(allMachines,await expectedChartA(page,allPeriod.inicio,allPeriod.fim,'week','machines',['vendido','devolvido']));const allMachineShape=await chartShape(page);assert.deepEqual(allMachineShape.types,['bar','bar']);assert.deepEqual(allMachineShape.names,['Vendidos (+)','Devoluções (−)']);assert.deepEqual(allMachineShape.stacks,['movimento','movimento']);assert.equal(allMachineShape.colors[1],'#ff453a');assert.ok(allMachines.series[1].some(value=>value<0));assert.ok((await page.locator('#hint-a').innerText()).includes('Cada barra preserva seu movimento'));assert.ok((await signedTooltipText(page)).includes('Saldo líquido (soma): 90'));assert.equal(await page.locator('#kpis .kpi.negative .kpi-value').evaluate(e=>getComputedStyle(e).color),'rgb(255, 69, 58)');count+=10;
await page.locator('#brand').selectOption('MARCA EXEMPLO');assert.equal(await page.evaluate(()=>window.__lastRender.conjuntosVendidos),await page.evaluate(()=>D.hvac.conjuntos.filter(r=>r.marca==='MARCA EXEMPLO').reduce((s,r)=>s+r.vendido,0)));count++;
await page.locator('#btu').selectOption('12000');assert.equal(await page.evaluate(()=>window.__lastRender.conjuntosVendidos),await page.evaluate(()=>D.hvac.conjuntos.filter(r=>r.marca==='MARCA EXEMPLO'&&r.btu===12000).reduce((s,r)=>s+r.vendido,0)));count++;
await page.locator('#reset-hvac').click();await page.locator('[data-preset="Q2"]').click();assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-04-01');assert.equal(await page.evaluate(()=>window.__lastRender.liquido),await page.evaluate(()=>D.vendas.dias.filter(r=>r.dia>='2031-04-01'&&r.dia<='2031-06-30').reduce((s,r)=>s+r.liquido,0)));assert.equal(await page.locator('#footnote').innerText(),await coverageText());count+=3;
for(const grain of ['day','week','month']){await page.locator('#grain').selectOption(grain);assert.equal(errors.length,0);count++;}
await page.locator('#start').fill('2031-04-05');await page.locator('#end').fill('2031-04-11');await page.locator('#end').dispatchEvent('change');assert.equal(await page.evaluate(()=>window.__lastRender.nfs),await page.evaluate(()=>new Set(D.vendas.dias.filter(r=>r.dia>='2031-04-05'&&r.dia<='2031-04-11').flatMap(r=>r.nfs)).size));count++;
await page.locator('#start').fill('2031-07-01');await page.locator('#start').dispatchEvent('change');assert.ok((await page.locator('#filter-error').textContent()).length>0);count++;
await page.locator('[data-preset="all"]').click();assert.equal(await page.locator('#footnote').innerText(),initialFootnote);await page.locator('#scrub').evaluate(el=>{el.value='0';el.dispatchEvent(new Event('input',{bubbles:true}));});await page.locator('#play').click();await page.waitForTimeout(2800);assert.equal(await page.evaluate(()=>window.__lastRender.start),await page.evaluate(()=>months[1]+'-01'));await page.locator('#play').click();count++;
if(name==='01-executivo.html'){await page.locator('[data-tab="vendedores"]').click();await page.locator('#grain').selectOption('day');await page.locator('#scrub').evaluate(el=>{el.value=months.indexOf('2031-05');el.dispatchEvent(new Event('input',{bubbles:true}));});assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-05-01');assert.equal((await sellerChart(page)).periods.length,31);assert.ok((await page.locator('#hint-a').innerText()).includes('Agrupamento diário'));await page.locator('#next').click();assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-06-01');assert.equal(await page.evaluate(()=>window.__lastRender.end),'2031-06-30');assert.equal((await sellerChart(page)).periods.length,30);count+=6;}
await page.locator('[data-tab="hvac"]').click();await page.locator('#reset-hvac').click();await page.locator('[data-preset="Q2"]').click();await page.locator('#grain').selectOption('week');assert.equal(await page.locator('#title-a').innerText(),'Vendas e Devoluções');const q2Machines=await chartA(page);assert.deepEqual(q2Machines,await expectedChartA(page,'2031-04-01','2031-06-30','week','machines',['vendido','devolvido']));assert.equal(q2Machines.periods.length,14);assert.deepEqual([q2Machines.periods[0],q2Machines.periods.at(-1)],['2031-03-31','2031-06-30']);assert.ok((await page.locator('#hint-a').innerText()).includes('Agrupamento semanal'));const q2MachineShape=await chartShape(page);assert.deepEqual(q2MachineShape.types,['bar','bar']);assert.deepEqual(q2MachineShape.stacks,['movimento','movimento']);assert.ok(q2Machines.series[1].every(value=>value<=0));count+=8;
for(const grain of ['day','month','week']){await page.locator('#grain').selectOption(grain);assert.deepEqual(await chartA(page),await expectedChartA(page,'2031-04-01','2031-06-30',grain,'machines',['vendido','devolvido']));count++;}
await page.locator('#grain').selectOption('day');await page.locator('#start').fill('2031-04-01');await page.locator('#end').fill('2031-05-01');await page.locator('#end').dispatchEvent('change');const machines31=await chartA(page);assert.deepEqual(machines31,await expectedChartA(page,'2031-04-01','2031-05-01','day','machines',['vendido','devolvido']));assert.equal(machines31.periods.length,31);count+=3;
await page.locator('#grain').selectOption('week');await page.locator('#end').fill('2031-05-02');await page.locator('#end').dispatchEvent('change');const machines32=await chartA(page);assert.deepEqual(machines32,await expectedChartA(page,'2031-04-01','2031-05-02','week','machines',['vendido','devolvido']));assert.equal(machines32.periods.length,5);assert.deepEqual([machines32.periods[0],machines32.periods.at(-1)],['2031-03-31','2031-04-28']);count+=4;
await page.locator('[data-preset="all"]').click();await page.locator('#grain').selectOption('day');await page.locator('#scrub').evaluate(el=>{el.value=months.indexOf('2031-05');el.dispatchEvent(new Event('input',{bubbles:true}));});assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-05-01');const mayMachines=await chartA(page);assert.deepEqual(mayMachines,await expectedChartA(page,'2031-05-01','2031-05-31','day','machines',['vendido','devolvido']));assert.equal(mayMachines.periods.length,31);await page.locator('#next').click();assert.equal(await page.evaluate(()=>window.__lastRender.start),'2031-06-01');assert.equal(await page.evaluate(()=>window.__lastRender.end),'2031-06-30');const juneMachines=await chartA(page);assert.deepEqual(juneMachines,await expectedChartA(page,'2031-06-01','2031-06-30','day','machines',['vendido','devolvido']));assert.equal(juneMachines.periods.length,30);count+=7;
await page.locator('#method').click();assert.equal(await page.locator('#dictionary').evaluate(e=>e.open),true);const methodology=await page.locator('#dictionary').innerText();for(const detail of ['rateada proporcionalmente','Não é cobertura de aparelhos','não certifica a origem','Janela anterior de igual duração','documentos com linha de valor positivo','Notas que registram somente devoluções não entram'])assert.ok(methodology.includes(detail));await page.locator('#close-dialog').click();count++;
await page.locator('[data-tab="geral"]').click();await page.locator('[data-preset="all"]').click();
const downloadPromise=page.waitForEvent('download');await page.locator('#export').click();const download=await downloadPromise;assert.ok(download.suggestedFilename().endsWith('.csv'));count++;
assert.equal(network.length,0);assert.deepEqual(errors,[]);count+=2;
await page.screenshot({path:path.join(artifacts,name.replace('.html','.png')),fullPage:true});
await page.setViewportSize({width:1280,height:900});await page.waitForTimeout(100);
assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=1280));count++;
if(layoutBaseline){
 const original=await browser.newPage({offline:true,reducedMotion:'reduce'});
 await original.goto('file://'+path.join(layoutBaseline,'dashboards',name));
 await original.waitForFunction(()=>window.__lastRender);
 await original.locator('[data-tab="geral"]').click();
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.locator('#grain').selectOption('month');
 const geometry=target=>target.evaluate(()=>{
   const positions=['.rail','.top','.hero','.timebar','#start','#end','#grain','[data-preset="all"]',
     '.timeline','.contextline','.kpis','.chart-grid','.detail','footer'];
   const box=selector=>document.querySelector(selector).getBoundingClientRect();
   return [...positions.map(selector=>{const {x,y,width,height}=box(selector);return [x,y,width,height];}),
     ...[1,2,3,4].map(quarter=>{const {y,width,height}=box(`[data-preset="Q${quarter}"]`);return [y,width,height];})];
 });
 for(const width of [1100,1280,1600]){
   const viewport={width,height:1100};
   await Promise.all([page.setViewportSize(viewport),original.setViewportSize(viewport)]);
   assert.deepEqual(await geometry(page),await geometry(original),name+' a '+width+'px');
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   count+=2;
 }
 await original.close();
}
report.push({name,errors,network,checks:'passed'});await page.close();
}
await browser.close();fs.writeFileSync(path.join(artifacts,'browser-validation.json'),JSON.stringify({assertions:count,report},null,2));console.log(JSON.stringify({assertions:count,report},null,2));
})().catch(e=>{console.error(e);process.exit(1)});
