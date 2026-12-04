#!/usr/bin/env python3
"""SQLite RO → snapshot reconciliado → JSON hierárquico → cinco HTMLs offline."""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import secrets
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT.parent / 'data/warehouse/analytics.sqlite'
SYNTHETIC_ORIGIN_TIMESTAMP = '2026-12-03T00:00:00+00:00'
MODELS = [('01-executivo','Executivo','Informações em Primeiro Plano','executivo'),
          ('02-controle','Sala de controle','Todos os sinais. Uma operação.','controle'),
          ('03-financeiro','Perspectiva financeira','O movimento por trás dos números','financeiro'),
          ('04-hvac','Movimentação de Maquinário','Vendas, devoluções e componentes HVAC','hvac'),
          ('05-temporal','Observatório temporal','Cada período conta uma história','temporal')]

def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(',',':')), encoding='utf-8')

def rows(c, sql, params=()):
    return [dict(r) for r in c.execute(sql, params)]

def movements_by_day(records):
    totals = collections.Counter()
    for row in records:
        for field in ('vendido', 'devolvido'):
            totals[row['dia'], field] += row[field]
    return totals

def apportion_cents(cents, allocations, total_quantity):
    """Allocate line cents by recognized quantity; keep rounding cents deterministic."""
    allocated=sum(allocations.values())
    if total_quantity<=0 or allocated>total_quantity:
        raise ValueError('Alocação HVAC excede a quantidade da linha')
    buckets=dict(allocations)
    if allocated<total_quantity: buckets[None]=total_quantity-allocated
    absolute=abs(cents)
    shares={}
    remainders={}
    for key,quantity in buckets.items():
        shares[key],remainders[key]=divmod(absolute*quantity,total_quantity)
    leftover=absolute-sum(shares.values())
    order=sorted(buckets,key=lambda key:(-remainders[key],'' if key is None else str(key)))
    for key in order[:leftover]: shares[key]+=1
    sign=1 if cents>=0 else -1
    return {key:sign*value for key,value in shares.items() if key is not None}

def digest(p):
    with open(p,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def extract(db, start=None, end=None):
    # One consistent SQLite snapshot, never migrations or writes to the source.
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True) as c:
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        c.execute('BEGIN')
        status=rows(c,'SELECT * FROM vw_hvac_status')
        if len(status)!=1 or status[0]['atualizado']!=1:
            raise ValueError('Mart HVAC ausente ou obsoleto. Atualize-o no projeto da demonstração.')
        coverage=rows(c,'SELECT MIN("Emissão") inicio,MAX("Emissão") fim FROM vw_itens_venda')[0]
        if start is None and coverage['inicio']:
            start=coverage['inicio']
        end=end or coverage['fim']
        if not start or not end:
            raise ValueError('Warehouse sem dados para exportar.')
        start=dt.date.fromisoformat(start).isoformat()
        end=dt.date.fromisoformat(end).isoformat()
        if start>end:
            raise ValueError('Intervalo invertido')
        p=(start,end)
        # Keep totals at the source-row grain; equipment allocation is derived separately below.
        sales=rows(c,'''SELECT "Emissão" dia,
          SUM(CASE WHEN ValorCentavos>0 THEN ValorCentavos ELSE 0 END) vendido,
          SUM(CASE WHEN ValorCentavos<0 THEN -ValorCentavos ELSE 0 END) devolvido,
          SUM(ValorCentavos) liquido, COUNT(*) linhas,
          COUNT(CASE WHEN ValorCentavos=0 THEN 1 END) linhas_zero
          FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ? GROUP BY 1 ORDER BY 1''',p)
        seller_sales=rows(c,'''SELECT "Emissão" dia,Responsavel nome,
          SUM(CASE WHEN ValorCentavos>0 THEN ValorCentavos ELSE 0 END) vendido,
          SUM(CASE WHEN ValorCentavos<0 THEN -ValorCentavos ELSE 0 END) devolvido
          FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ? GROUP BY 1,2 ORDER BY 1,2''',p)
        seller_docs=rows(c,'''SELECT DISTINCT processamento_id,documento_id,responsavel
          FROM vw_hvac_itens WHERE emissao BETWEEN ? AND ?''',p)
        seller_sets=rows(c,'''SELECT processamento_id,documento_id,emissao dia,btu,
          conjuntos_vendidos vendido,conjuntos_devolvidos devolvido
          FROM vw_hvac_conjuntos_documento WHERE emissao BETWEEN ? AND ? AND status='reconhecido' ''',p)
        nfs=rows(c,'SELECT DISTINCT "Emissão" dia,NF FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ? AND ValorCentavos>0 ORDER BY 1,2',p)
        nfmap=collections.defaultdict(list)
        for r in nfs:
            # O hash é usado apenas na validação; a exportação troca-o por um token aleatório.
            if r['NF'] is not None:
                nfmap[r['dia']].append(hashlib.sha256(r['NF'].encode()).hexdigest())
        for r in sales: r['nfs']=nfmap[r['dia']]
        sets=rows(c,'''SELECT emissao dia, composicao_id id,nome,marca,tipo,btu,
          SUM(conjuntos_vendidos) vendido,SUM(conjuntos_devolvidos) devolvido,
          SUM(conjuntos_liquidos) liquido
          FROM vw_hvac_conjuntos_documento WHERE emissao BETWEEN ? AND ? AND status='reconhecido'
          GROUP BY 1,2,3,4,5,6 ORDER BY 1,2''',p)
        allocated=rows(c,'''SELECT i.emissao dia,i.processamento_id,i.release_id,i.arquivo_sha256,i.linha_origem,
          i.movimento,i.valor_centavos,i.quantidade_x10000 quantidade_total,
          a.composicao_id id,a.quantidade_x10000 quantidade_alocada,d.nome,d.marca,d.tipo,d.btu
          FROM vw_hvac_itens i JOIN bridge_hvac_alocacao a
            ON a.processamento_id=i.processamento_id AND a.release_id=i.release_id
            AND a.arquivo_sha256=i.arquivo_sha256 AND a.linha_origem=i.linha_origem
          JOIN dim_hvac_composicao d ON d.catalogo_id=a.catalogo_id AND d.composicao_id=a.composicao_id
          WHERE i.emissao BETWEEN ? AND ? ORDER BY i.release_id,i.arquivo_sha256,i.linha_origem,a.composicao_id''',p)
        parts=rows(c,'''SELECT emissao dia,produto_id id,descricao_erp nome,
          COALESCE(marca,'Não unívoca') marca,COALESCE(papel,'Não unívoco') papel,unidade,
          SUM(CASE WHEN status!='quantidade_invalida' THEN quantidade_vendida_x10000 ELSE 0 END) vendido,
          SUM(CASE WHEN status!='quantidade_invalida' THEN quantidade_devolvida_x10000 ELSE 0 END) devolvido,
          SUM(CASE WHEN status!='quantidade_invalida' THEN quantidade_fora_conjuntos_x10000 ELSE 0 END) fora,
          SUM(valor_centavos) valor,COUNT(*) linhas,
          SUM(CASE WHEN status='quantidade_invalida' THEN 1 ELSE 0 END) invalidas
          FROM vw_hvac_partes WHERE emissao BETWEEN ? AND ? GROUP BY 1,2,3,4,5,6 ORDER BY 1,2,6''',p)
        quality=rows(c,'''SELECT emissao dia,status,COUNT(*) linhas,SUM(valor_centavos) valor
          FROM vw_hvac_itens WHERE emissao BETWEEN ? AND ? GROUP BY 1,2 ORDER BY 1,2''',p)
        candidates=rows(c,'''SELECT emissao dia,status,COUNT(*) candidatos FROM vw_hvac_conjuntos_documento
          WHERE emissao BETWEEN ? AND ? GROUP BY 1,2 ORDER BY 1,2''',p)
        releases=rows(c,'''SELECT DISTINCT releaseId,coberturaInicio,coberturaFim,coberturaCompleta,
          statusQualidade,dataDeExecucao FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ? ORDER BY releaseId''',p)
        control=rows(c,'''SELECT COUNT(*) linhas,COUNT(DISTINCT CASE WHEN ValorCentavos>0 THEN NF END) nfs,SUM(ValorCentavos) liquido,
          SUM(CASE WHEN ValorCentavos>0 THEN ValorCentavos ELSE 0 END) vendido,
          SUM(CASE WHEN ValorCentavos<0 THEN -ValorCentavos ELSE 0 END) devolvido
          FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ?''',p)[0]
        control_sets=rows(c,'''SELECT SUM(conjuntos_vendidos) vendido,SUM(conjuntos_devolvidos) devolvido
          FROM vw_hvac_conjuntos_documento WHERE emissao BETWEEN ? AND ?''',p)[0]
        monthly=rows(c,'''SELECT substr("Emissão",1,7) mes,SUM(ValorCentavos) liquido,COUNT(*) linhas
          FROM vw_itens_venda WHERE "Emissão" BETWEEN ? AND ? GROUP BY 1''',p)
    # Preserve source spelling; missing and conflicting document attribution are explicit.
    missing='Sem identificação'
    ambiguous='Atribuição ambígua'
    def seller(name):
        return name if name and name.strip() else missing
    seller_sales=[{**r,'nome':seller(r['nome'])} for r in seller_sales]
    doc_names=collections.defaultdict(set)
    for r in seller_docs:
        doc_names[(r['processamento_id'],r['documento_id'])].add(seller(r['responsavel']))
    seller_machines=collections.defaultdict(lambda: {'vendido':0,'devolvido':0})
    for r in seller_sets:
        names=doc_names[(r['processamento_id'],r['documento_id'])]
        name=next(iter(names)) if len(names)==1 else ambiguous if names else missing
        key=(r['dia'],name,r['btu'])
        for field in ('vendido','devolvido'): seller_machines[key][field]+=r[field]
    seller_machines=[{'dia':day,'nome':name,'btu':btu,**counts}
                     for (day,name,btu),counts in seller_machines.items()]
    line_allocations=collections.defaultdict(list)
    for r in allocated:
        key=(r['processamento_id'],r['release_id'],r['arquivo_sha256'],r['linha_origem'])
        line_allocations[key].append(r)
    model_values={}
    for group in line_allocations.values():
        first=group[0]
        quantities=collections.Counter({r['id']:r['quantidade_alocada'] for r in group})
        shares=apportion_cents(first['valor_centavos'],quantities,first['quantidade_total'])
        for r in group:
            key=(r['dia'],r['id'])
            values=model_values.setdefault(key,{'valor_vendido':0,'valor_devolvido':0,'valor_liquido':0})
            amount=shares.get(r['id'],0)
            values['valor_liquido']+=amount
            if r['movimento']=='venda': values['valor_vendido']+=amount
            elif r['movimento']=='devolucao': values['valor_devolvido']+=-amount
    for r in sets:
        r.update(model_values.get((r['dia'],r['id']),{'valor_vendido':0,'valor_devolvido':0,'valor_liquido':0}))
    equipment_values={'vendido':sum(r['valor_vendido'] for r in sets),
                      'devolvido':sum(r['valor_devolvido'] for r in sets),
                      'liquido':sum(r['valor_liquido'] for r in sets)}
    if not sales: raise ValueError('Recorte sem dados.')
    for key in ['vendido','devolvido','liquido','linhas']:
        if sum(r[key] for r in sales)!=control[key]: raise ValueError('Conciliação falhou: '+key)
    if len({n for r in sales for n in r['nfs']})!=control['nfs']: raise ValueError('NFs divergentes')
    if sum(r['linhas'] for r in quality)!=control['linhas']: raise ValueError('Grão HVAC diverge')
    if sum(r['valor'] for r in quality)!=control['liquido']: raise ValueError('Centavos HVAC divergem')
    for key in ['vendido','devolvido']:
        if sum(r[key] for r in sets)!=(control_sets[key] or 0): raise ValueError('Conjuntos divergentes')
    if movements_by_day(seller_sales) != movements_by_day(sales):
        raise ValueError('Conciliação diária de valores por responsável falhou')
    if movements_by_day(seller_machines) != movements_by_day(sets):
        raise ValueError('Conciliação diária de máquinas por responsável falhou')
    if equipment_values['vendido']>control['vendido'] or equipment_values['devolvido']>control['devolvido']:
        raise ValueError('Valores atribuídos aos equipamentos excedem as linhas de origem')
    for m in monthly:
        chunk=[r for r in sales if r['dia'].startswith(m['mes'])]
        if sum(r['liquido'] for r in chunk)!=m['liquido']: raise ValueError('Mês divergente')
    data={'meta':{'schema_version':1,'gerado_em':dt.datetime.now(dt.timezone.utc).isoformat(),
          'periodo':{'inicio':start,'fim':end},'cobertura_observada':coverage,'hvac':status[0],
          'releases':releases,'conciliacao':{'status':'aprovada','vendas':control,'conjuntos':control_sets,
          'valores_equipamentos_centavos':equipment_values,'mensal':monthly},
          'unidades':{'dinheiro':'centavos BRL','componentes':'inteiros × 10000','conjuntos':'unidades inteiras'},
          'limites':['Catálogo HVAC parcial; não reconhecido não significa não HVAC.',
          'Qualidade da origem não certificada; conciliação não certifica completude.',
          'Razão de devoluções/vendas no período não é taxa de devolução de coorte.',
          'Valor por conjunto é rateado das linhas dos componentes; não há preço independente no ERP, estoque, reposição ou elasticidade.']},
          'vendas':{'dias':sales},
          'vendedores':{'valores':seller_sales,'maquinas':seller_machines},
          'hvac':{'conjuntos':sets,'componentes':parts,'qualidade':quality,'candidatos':candidates}}
    return data

def render(data, directory):
    template=(ROOT/'src/dashboard.html').read_text()
    js=(ROOT/'src/dashboard.js').read_text()
    css=(ROOT/'src/dashboard.css').read_text()
    vendor=(ROOT/'vendor/echarts.min.js').read_text()
    notices='\n\n'.join((ROOT/'vendor'/name).read_text(encoding='utf-8') for name in
                        ('NOTICE-echarts.txt', 'LICENSE-echarts.txt', 'LICENSE-d3.txt'))
    if '-->' in notices:
        raise ValueError('Aviso de terceiros incompatível com comentário HTML')
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    directory.mkdir(parents=True,exist_ok=True)
    for slug,title,subtitle,theme in MODELS:
        model_js=js
        model_css=css
        if theme=='hvac':
            extension=(ROOT/'src/hvac-logistics.js').read_text()
            model_js=extension+'\n'+js.replace('\n}\nfunction other(', '\nwindow.renderHVACLogistics();\n}\nfunction other(')
            model_css+='\n'+(ROOT/'src/hvac-logistics.css').read_text()
        html=template.replace('/*__CSS__*/',model_css).replace('/*__ECHARTS__*/',vendor).replace('/*__JS__*/',model_js)
        html='<!-- Avisos de componentes de terceiros:\n'+notices+'\n-->\n'+html
        html=html.replace('__DATA__',payload).replace('__THEME__',theme).replace('__TITLE__',title).replace('__SUBTITLE__',subtitle)
        (directory/(slug+'.html')).write_text(html,encoding='utf-8')

def verified_demo_data(db, start, end):
    """Compare a extração local com um warehouse reconstruído do cenário fictício."""
    from mapaestvd_etl.demo import CATALOG, generate_source
    from mapaestvd_etl.hvac import load_hvac
    from mapaestvd_etl.pipeline import load_all, verify_database

    expected_db = ROOT.parent / 'data/warehouse/analytics.sqlite'
    if db.absolute() != expected_db.absolute() or db.is_symlink() or db.resolve() != expected_db.absolute():
        raise ValueError('O painel aceita somente o warehouse local da demonstração')
    if not (ROOT.parent / 'data/.aldebaran-synthetic').is_file():
        raise ValueError('Marcador da demonstração ausente')
    actual = extract(db)
    with tempfile.TemporaryDirectory(prefix='aldebaran-referencia-') as directory:
        reference = Path(directory)
        shutil.copytree(ROOT.parent / 'sql', reference / 'sql')
        raw = reference / 'data/raw/MapaEstVd'
        raw.mkdir(parents=True)
        for quarter in range(1, 5):
            generate_source(raw / f'MapaEstVdQ{quarter}A2031.Xls', quarter)
        catalog = reference / 'data/catalogo-demo.md'
        catalog.write_text(CATALOG, encoding='utf-8')
        report = load_all(reference)
        if report['failed'] or not verify_database(reference)['ok']:
            raise ValueError('Falha ao reconstruir a referência sintética')
        load_hvac(reference, catalog)
        reference_db = reference / 'data/warehouse/analytics.sqlite'
        expected = extract(reference_db)
        expected_selected = extract(reference_db, start, end) if start or end else expected

    selected = extract(db, start, end) if start or end else actual

    # Horários são gerados em cada execução e não fazem parte dos dados comerciais.
    def comparable(data):
        data = json.loads(json.dumps(data))
        data['meta'].pop('gerado_em', None)
        data['meta']['hvac'].pop('processado_em', None)
        for release in data['meta']['releases']:
            release.pop('dataDeExecucao', None)
        return data

    if (comparable(actual) != comparable(expected)
            or comparable(selected) != comparable(expected_selected)):
        raise ValueError('Warehouse local diverge do cenário sintético esperado')
    # Não divulgar valores arbitrários do banco nos metadados excluídos da comparação.
    # Trata-se de uma data fictícia, não da hora real de processamento da origem.
    selected['meta']['hvac']['processado_em'] = SYNTHETIC_ORIGIN_TIMESTAMP
    for release in selected['meta']['releases']:
        release['dataDeExecucao'] = SYNTHETIC_ORIGIN_TIMESTAMP
    return selected

def anonymize_invoice_ids(data):
    """Troca IDs internos por identificadores aleatórios exclusivos desta exportação."""
    tokens={}
    used=set()
    for day in data['vendas']['dias']:
        for index, invoice_id in enumerate(day['nfs']):
            if invoice_id not in tokens:
                token=secrets.token_hex(16)
                while token in used:
                    token=secrets.token_hex(16)
                tokens[invoice_id]=token
                used.add(token)
            day['nfs'][index]=tokens[invoice_id]

def build(db=DEFAULT_DB, start=None, end=None, output=ROOT/'build'):
    if start is not None: start=dt.date.fromisoformat(start).isoformat()
    if end is not None: end=dt.date.fromisoformat(end).isoformat()
    if start is not None and end is not None and start>end: raise ValueError('Intervalo invertido')
    db=Path(db);output=Path(output)
    before=digest(db)
    data=verified_demo_data(db,start,end)
    anonymize_invoice_ids(data)
    data['meta']['fonte_sha256']=before
    release=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    data['meta']['snapshot_id']=release
    releases=output/'releases'; releases.mkdir(parents=True,exist_ok=True)
    # Never replace the current pointer until the entire release is ready.
    with tempfile.TemporaryDirectory(prefix='.staging-',dir=releases) as temp:
        stage=Path(temp)/release;stage.mkdir()
        write_json(stage/'data/snapshot.json',data)
        write_json(stage/'data/manifest.json',data['meta'])
        months=sorted({r['dia'][:7] for r in data['vendas']['dias']})
        for domain, tables in [('vendas',data['vendas']),('hvac',data['hvac'])]:
            for month in months:
                write_json(stage/f'data/{domain}/{month[:4]}/{month[5:]}.json',
                  {'schema_version':1,'snapshot_id':release,'mes':month,
                   'dados':{name:[r for r in records if r['dia'].startswith(month)] for name,records in tables.items()}})
        render(data,stage/'dashboards')
        with zipfile.ZipFile(stage/'cinco-dashboards.zip','w',zipfile.ZIP_DEFLATED) as z:
            for p in sorted((stage/'dashboards').glob('*.html')):z.write(p,p.name)
        write_json(stage/'checksums.json',{str(p.relative_to(stage)):digest(p) for p in stage.rglob('*') if p.is_file()})
        if digest(db)!=before: raise ValueError('Fonte mudou durante a exportação; nada publicado. Execute novamente.')
        os.replace(stage,releases/release)
    write_json(output/'.current.tmp',{'snapshot_id':release,'path':(Path('releases')/release).as_posix()})
    os.replace(output/'.current.tmp',output/'current.json')
    if output.resolve()==(ROOT/'build').resolve():
        deliveries=ROOT/'entregas';deliveries.mkdir(exist_ok=True)
        link=deliveries/'.atual.tmp';link.symlink_to(os.path.relpath(releases/release, deliveries),target_is_directory=True)
        os.replace(link,deliveries/'atual')
    return releases/release

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start');parser.add_argument('--end')
    parser.add_argument('--output',type=Path,default=ROOT/'build')
    a=parser.parse_args()
    print(build(DEFAULT_DB,a.start,a.end,a.output))
