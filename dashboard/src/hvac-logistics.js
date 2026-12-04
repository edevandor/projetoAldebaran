/* Loaded only in the HVAC export. Uses the shared table/CSV and date selection. */
window.renderHVACLogistics = function () {
  if (!document.getElementById('logistics-controls')) {
    const controls = document.createElement('section');
    controls.id = 'logistics-controls';
    controls.className = 'scope-filters logistics-controls';
    controls.setAttribute('aria-label', 'Consulta comercial para logística');
    controls.innerHTML = `
      <label>CONSULTAR<select id="logistics-view"><option value="models">Máquinas reconhecidas</option><option value="components">Componentes / produtos</option></select></label>
      <label id="model-sort-label">ORDEM DOS MAIS VENDIDOS<select id="model-sort"><option value="desc">Maior → Menor</option><option value="asc">Menor → Maior</option></select></label>
      <div id="component-filters">
        <label>BUSCAR<input id="component-search" type="search" placeholder="ID ERP ou descrição"></label>
        <label>MARCA<select id="component-brand"><option value="">Todas</option></select></label>
        <label>PAPEL<select id="component-role"><option value="">Todos</option></select></label>
        <label>UNIDADE<select id="component-unit"><option value="">Todas (separadas na tabela)</option></select></label>
        <label>REGISTROS<select id="component-movement"><option value="all">Todos</option><option value="returns">Com devoluções registradas</option><option value="invalid">Com quantidade inválida</option></select></label>
        <button id="component-reset">Limpar filtros de produtos</button>
      </div>`;
    document.querySelector('.section-heading').before(controls);
    for (const [id, key] of [['component-brand','marca'],['component-role','papel'],['component-unit','unidade']]) {
      for (const value of values(D.hvac.componentes,key)) {
        $(id).add(new Option(value ?? 'Não informado', JSON.stringify(value)));
      }
    }
    controls.querySelectorAll('select').forEach(el => el.addEventListener('change',render));
    $('component-search').addEventListener('input',render);
    $('component-reset').onclick = () => {
      for (const id of ['component-search','component-brand','component-role','component-unit']) $(id).value='';
      $('component-movement').value='all'; render();
    };
    const freshness=document.createElement('p');
    freshness.className='logistics-freshness';
    freshness.textContent=`Dados comerciais observados até ${fmtDay(D.meta.cobertura_observada.fim)} · Exportado em ${new Date(D.meta.gerado_em).toLocaleString('pt-BR')} · Retrato estático; catálogo parcial. Vendas não confirmam expedição ou entrega.`;
    controls.before(freshness);
    $('subtitle').textContent='Histórico comercial para apoiar a análise de modelos, componentes e devoluções.';
  }
  const active=tab==='hvac', components=active && $('logistics-view').value==='components';
  $('logistics-controls').hidden=!active;
  $('component-filters').hidden=!components;
  $('model-sort-label').hidden=components;
  document.body.classList.toggle('component-view',components);
  if (!active) return;
  if (!components) {
    charts.forEach(chart=>chart.resize());
    $('section-title').textContent='Vendas e Devoluções';
    document.querySelector('#kpis .kpi-note').textContent='Quantidade comercial líquida · não confirma estoque ou expedição';
    const sets=slice(D.hvac.conjuntos).filter(r=>(!$('brand').value||r.marca===$('brand').value)&&(!$('btu').value||String(r.btu)===$('btu').value));
    const models=new Map();
    for (const row of sets) {
      if (!models.has(row.id)) models.set(row.id,{...row,vendido:0,devolvido:0,liquido:0,valor_vendido:0,valor_devolvido:0,valor_liquido:0});
      for (const key of ['vendido','devolvido','liquido','valor_vendido','valor_devolvido','valor_liquido']) models.get(row.id)[key]+=row[key];
    }
    const direction=$('model-sort').value==='asc'?1:-1;
    const rows=[...models.values()].sort((a,b)=>direction*(a.vendido-b.vendido)||String(a.id).localeCompare(String(b.id),'pt-BR',{numeric:true}));
    table('Modelos Vendidos',
      ['Marca / modelo','Tipo','BTU','Máquinas vendidas','Devolvidas','Líquidas','Valor vendido atribuído','Valor devolvido atribuído','Valor líquido atribuído'],
      rows.map(r=>[r.marca+' / '+r.nome,r.tipo,r.btu?num(r.btu):'Não informado',num(r.vendido),num(r.devolvido),num(r.liquido),BRL2.format(r.valor_vendido/100),BRL2.format(r.valor_devolvido/100),BRL2.format(r.valor_liquido/100)]));
    const modelGroups=group(sets,r=>r.marca+' / '+r.nome+(r.btu?' / '+num(r.btu)+' BTU':''),'vendido').sort((a,b)=>direction*(a.value-b.value));
    bar(3,'Modelos Mais Vendidos',modelGroups.slice(0,8));
    return;
  }
  $('scoped').hidden=true;
  $('section-title').textContent='Componentes / produtos · registros comerciais';
  $('scope').textContent='Escopo: componentes do catálogo com papel condensadora, evaporadora, painel ou controle · não inclui aparelhos completos nem produtos sem papel identificado · filtros de máquinas não se aplicam';
  const search=$('component-search').value.trim().toLocaleLowerCase('pt-BR');
  const matching=slice(D.hvac.componentes).filter(r=>(!search||`${r.id} ${r.nome}`.toLocaleLowerCase('pt-BR').includes(search)) &&
    [['component-brand','marca'],['component-role','papel'],['component-unit','unidade']].every(([id,key])=>!$(id).value||JSON.stringify(r[key])===$(id).value));
  const grouped=new Map();
  for (const row of matching) {
    const key=JSON.stringify([row.id,row.nome,row.marca,row.papel,row.unidade]);
    if (!grouped.has(key)) grouped.set(key,{...row,vendido:0,devolvido:0,fora:0,invalidas:0,linhas:0});
    for (const field of ['vendido','devolvido','fora','invalidas','linhas']) grouped.get(key)[field]+=row[field];
  }
  const movement=$('component-movement').value;
  const rows=[...grouped.values()].filter(r=>movement==='all'||(movement==='returns'?r.devolvido>0:r.invalidas>0))
    .sort((a,b)=>String(a.nome).localeCompare(String(b.nome),'pt-BR')||String(a.id).localeCompare(String(b.id),'pt-BR',{numeric:true}));
  // Counts below describe records, never a sum of quantities with different units.
  kpis([{label:'PRODUTOS NA CONSULTA',value:new Set(rows.map(r=>r.id)).size,format:num,note:'IDs ERP distintos'},
    {label:'LINHAS DE ORIGEM',value:sum(rows,'linhas'),format:num,note:'Dentro do período e dos filtros'},
    {label:'LINHAS COM QTD. INVÁLIDA',value:sum(rows,'invalidas'),format:num,note:'Quantidades excluídas das somas',negative:true},
    {label:'UNIDADES DISTINTAS',value:new Set(rows.map(r=>r.unidade)).size,format:num,note:'Quantidades não são somadas entre unidades'}]);
  const qty=new Intl.NumberFormat('pt-BR',{maximumFractionDigits:4});
  table('Produtos por ID, descrição, marca, papel e unidade · ordem alfabética',
    ['ID ERP','Descrição','Marca','Papel','Unidade','Qtd. vendida','Qtd. devolvida','Qtd. fora de conjuntos','Linhas inválidas'],
    rows.map(r=>[r.id,r.nome,r.marca??'Não informada',r.papel??'Não informado',r.unidade??'Não informada',qty.format(r.vendido/10000),qty.format(r.devolvido/10000),qty.format(r.fora/10000),num(r.invalidas)]));
  $('footnote').textContent='Quantidades comerciais por unidade; valores inválidos excluídos. Fora de conjuntos não comprova venda avulsa, peça faltante ou compatibilidade. Devolução não confirma recebimento nem estoque utilizável. O CSV exporta esta consulta.';
};
