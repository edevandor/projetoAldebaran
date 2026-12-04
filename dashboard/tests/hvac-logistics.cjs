/* Offline acceptance of the HVAC-specific extension, without snapshot constants. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
(async()=>{
  const root=path.resolve(__dirname,'..');
  const release=process.argv[2]||path.resolve(root,'build',JSON.parse(fs.readFileSync(path.join(root,'build/current.json'))).path);
  const artifacts=path.resolve(process.env.BROWSER_ARTIFACTS_DIR||path.join(root,'build','browser-artifacts'));
  fs.mkdirSync(artifacts,{recursive:true});
  const launchOptions={headless:true,args:['--no-sandbox']};if(process.env.CHROME_BIN)launchOptions.executablePath=process.env.CHROME_BIN;
  const browser=await chromium.launch(launchOptions);
  try {
    const page=await browser.newPage({viewport:{width:1280,height:1000},offline:true,reducedMotion:'reduce'});
    const errors=[],network=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
    await page.goto('file://'+path.join(release,'dashboards/04-hvac.html'));
    await page.waitForSelector('#logistics-controls');
    assert.equal(await page.locator('.model-tag').innerText(),'Movimentação de Maquinário');
    assert.equal(await page.locator('h1').innerText(),'Vendas, devoluções e componentes HVAC.');
    assert.ok((await page.locator('#kpis .kpi-note').first().innerText()).includes('comercial'));
    assert.equal(await page.evaluate(()=>tableData[0][3]),await page.evaluate(()=>num(Math.max(...group(D.hvac.conjuntos,'id','vendido').map(r=>r.value)))));
    assert.equal(await page.locator('#section-title').innerText(),'Vendas e Devoluções');
    assert.equal(await page.locator('#title-c').innerText(),'Mix de HVAC');
    assert.equal(await page.locator('#title-d').innerText(),'Modelos Mais Vendidos');
    assert.equal(await page.locator('#table-title').innerText(),'Modelos Vendidos');
    assert.equal(await page.locator('#model-sort').inputValue(),'desc');
    const descFirst=await page.evaluate(()=>tableData[0][3]);
    assert.equal(descFirst,await page.evaluate(()=>num(Math.max(...group(D.hvac.conjuntos,'id','vendido').map(r=>r.value)))));
    await page.locator('#model-sort').selectOption('asc');
    assert.equal(await page.evaluate(()=>tableData[0][3]),await page.evaluate(()=>num(Math.min(...group(D.hvac.conjuntos,'id','vendido').map(r=>r.value)))));
    await page.locator('#model-sort').selectOption('desc');
    await page.locator('#logistics-view').selectOption('components');
    assert.equal(await page.locator('#scoped').isVisible(),false);
    assert.equal(await page.locator('.chart-grid').isVisible(),false);
    assert.equal(await page.evaluate(()=>tableHeads[0]),'ID ERP');
    // Compare every displayed aggregate independently to the integer snapshot quantities.
    assert.equal(await page.evaluate(()=>{
      const expected=new Map();
      for(const r of D.hvac.componentes){const k=JSON.stringify([r.id,r.nome,r.marca,r.papel,r.unidade]);if(!expected.has(k))expected.set(k,{sold:0,returned:0,out:0,invalid:0});const v=expected.get(k);v.sold+=r.vendido;v.returned+=r.devolvido;v.out+=r.fora;v.invalid+=r.invalidas;}
      const fmt=new Intl.NumberFormat('pt-BR',{maximumFractionDigits:4});
      return tableData.length===expected.size&&tableData.every(r=>{const e=expected.get(JSON.stringify(r.slice(0,5)));return e&&r[5]===fmt.format(e.sold/10000)&&r[6]===fmt.format(e.returned/10000)&&r[7]===fmt.format(e.out/10000)&&r[8]===num(e.invalid);});
    }),true);
    await page.locator('#component-movement').selectOption('returns');
    assert.equal(await page.evaluate(()=>tableData.every(r=>Number(r[6].replaceAll('.','').replace(',','.'))>0)),true);
    // Devolução de aparelho completo não cria uma devolução de componente.
    assert.ok(await page.evaluate(()=>D.hvac.conjuntos.reduce((s,r)=>s+r.devolvido,0))>0);
    assert.equal(await page.evaluate(()=>tableData.length),0);
    await page.evaluate(()=>D.hvac.componentes.push({dia:$('start').value,id:'TEST-RETURN',nome:'Componente fictício devolvido',marca:'Teste',papel:'painel',unidade:'UN',vendido:0,devolvido:10000,fora:10000,invalidas:0,linhas:1}));
    await page.locator('#component-movement').selectOption('all');
    await page.locator('#component-movement').selectOption('returns');
    assert.equal(await page.evaluate(()=>tableData.length),1);
    const downloadPromise=page.waitForEvent('download');await page.locator('#export').click();
    const download=await downloadPromise,csv=fs.readFileSync(await download.path(),'utf8');
    assert.ok(csv.includes('Qtd. devolvida'));assert.ok(csv.includes(await page.evaluate(()=>tableData[0][1])));
    await page.locator('#component-reset').click();
    await page.locator('#component-search').fill('NO-SUCH-PRODUCT-987');
    assert.equal(await page.evaluate(()=>tableData.length),0);
    assert.ok((await page.locator('#tbody').innerText()).includes('Sem dados'));
    await page.locator('#component-reset').click();
    // Synthetic edge cases exercise fractional scaling and separation by unit.
    await page.evaluate(()=>{
      for(const [unidade,vendido,devolvido,fora,invalidas] of [['UN',12500,2500,5000,0],['CX',20000,0,0,1]])D.hvac.componentes.push({dia:$('start').value,id:'TEST-FRACTION',nome:'Teste fracionado',marca:'Teste',papel:'painel',unidade,vendido,devolvido,fora,invalidas,linhas:1});
    });
    await page.locator('#component-search').fill('TEST-FRACTION');
    assert.deepEqual(await page.evaluate(()=>tableData.map(r=>[r[4],r[5],r[6],r[7]]).sort()),[['CX','2','0','0'],['UN','1,25','0,25','0,5']]);
    await page.locator('#start').fill('2031-02-01');await page.locator('#start').dispatchEvent('change');
    assert.equal(await page.evaluate(()=>tableData.length),0);
    await page.locator('[data-tab="geral"]').click();assert.equal(await page.locator('.chart-grid').isVisible(),true);
    assert.equal(await page.locator('#title-a').innerText(),'Faturamento ao Longo do Tempo');
    const signedSales=await page.evaluate(()=>{const o=echarts.getInstanceByDom($('chart-a')).getOption();return {names:o.series.map(s=>s.name),stacks:o.series.map(s=>s.stack),colors:o.series.map(s=>s.itemStyle[0]?.color??s.itemStyle.color),data:o.series.map(s=>s.data),onZero:o.xAxis[0].axisLine.onZero,domain:[o.yAxis[0].min,o.yAxis[0].max],hint:$('hint-a').innerText};});
    assert.deepEqual(signedSales.names,['Vendas (+)','Devoluções (−)']);
    assert.deepEqual(signedSales.stacks,['movimento','movimento']);assert.equal(signedSales.colors[1],'#ff453a');assert.equal(signedSales.onZero,true);
    assert.ok(signedSales.data[0].some(v=>v>0));assert.ok(signedSales.data[1].some(v=>v<0));
    assert.ok(signedSales.hint.includes('Cada barra preserva seu movimento'));
    await page.screenshot({path:path.join(artifacts,'hvac-logistics-trend.png'),fullPage:true});
    await page.locator('[data-tab="hvac"]').click();
    assert.equal(await page.locator('#title-a').innerText(),'Vendas e Devoluções');
    const signedMachines=await page.evaluate(()=>{const o=echarts.getInstanceByDom($('chart-a')).getOption();return {names:o.series.map(s=>s.name),data:o.series.map(s=>s.data),hint:$('hint-a').innerText};});
    assert.deepEqual(signedMachines.names,['Vendidos (+)','Devoluções (−)']);
    assert.ok(signedMachines.data[0].some(v=>v>0));assert.ok(signedMachines.data[1].some(v=>v<0));
    await page.locator('[data-tab="qualidade"]').click();
    // Exercita cores de diagnósticos mesmo quando o cenário base não os contém.
    await page.evaluate(()=>{D.hvac.qualidade.push({dia:$('start').value,status:'nao_mapeado_catalogo',linhas:1,valor:0});render();});
    assert.equal(await page.locator('#kpis .kpi-label').nth(1).evaluate(e=>getComputedStyle(e.nextElementSibling).color),'rgb(255, 69, 58)');
    const unmappedColor=await page.evaluate(()=>{const o=echarts.getInstanceByDom($('chart-a')).getOption();const series=o.series.find(s=>s.name==='nao mapeado catalogo');return series?.itemStyle.color;});
    assert.equal(unmappedColor,'#ff453a');
    const diagnosticColors=await page.evaluate(()=>{const o=echarts.getInstanceByDom($('chart-b')).getOption(),categories=o.yAxis[0].data;return categories.map((name,i)=>({name,color:o.series[0].data[i].itemStyle.color})).filter(r=>['nao mapeado catalogo','quantidade invalida'].includes(r.name)).map(r=>r.color);});
    assert.ok(diagnosticColors.length>0&&diagnosticColors.every(c=>c==='#ff453a'));
    const unmappedDonut=await page.evaluate(()=>echarts.getInstanceByDom($('chart-c')).getOption().series[0].data.find(r=>r.name==='Não mapeadas')?.itemStyle.color);
    assert.equal(unmappedDonut,'#ff453a');
    await page.locator('[data-tab="hvac"]').click();
    const machineReturnsColor=await page.evaluate(()=>echarts.getInstanceByDom($('chart-a')).getOption().series[1].itemStyle[0]?.color??echarts.getInstanceByDom($('chart-a')).getOption().series[1].itemStyle.color);
    assert.equal(machineReturnsColor,'#ff453a');
    await page.locator('#logistics-view').selectOption('components');
    await page.locator('[data-tab="hvac"]').click();
    await page.locator('#logistics-view').selectOption('models');assert.equal(await page.locator('.chart-grid').isVisible(),true);
    assert.equal(await page.evaluate(()=>charts.every(c=>c.getWidth()>0)),true);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:path.join(artifacts,'hvac-logistics-models.png'),fullPage:true});
    await page.locator('#logistics-view').selectOption('components');await page.locator('#component-reset').click();
    await page.screenshot({path:path.join(artifacts,'hvac-logistics-components.png'),fullPage:true});
    assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
    for(const name of ['01-executivo','02-controle','03-financeiro','05-temporal']){
      await page.goto('file://'+path.join(release,'dashboards',name+'.html'));
      await page.locator('[data-tab="hvac"]').click();
      assert.equal(await page.locator('#logistics-controls').count(),0);
      assert.equal(await page.evaluate(()=>typeof window.renderHVACLogistics),'undefined');
      assert.equal(await page.evaluate(()=>tableData.length>0),true);
      if(name==='01-executivo'){
        await page.locator('[data-tab="geral"]').click();
        assert.equal(await page.locator('#title-b').innerText(),'Valor vendido atribuído por modelo');
        assert.equal(await page.locator('#title-d').innerText(),'Vendas e Devoluções de Máquinas');
        assert.deepEqual(await page.evaluate(()=>echarts.getInstanceByDom($('chart-d')).getOption().series.map(s=>s.name)),['Vendidos (+)','Devoluções (−)']);
      }
    }
    assert.deepEqual(errors,[]);console.log('HVAC logistics: offline, aggregation, units, fractions, filters, sorting, CSV and theme isolation passed.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
