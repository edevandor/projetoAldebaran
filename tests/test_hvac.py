from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from mapaestvd_etl.db import connect_db
from mapaestvd_etl.hvac import (parse_catalog, recognize_document, load_catalog, load_hvac, refresh_recognition,
                               verify_hvac, export_catalog, initialize_hvac_database)
from mapaestvd_etl.pipeline import load_all
from conftest import make_xls

PROJECT=Path(__file__).resolve().parents[1]

CATALOG='''# Catálogo sintético
## Composições registradas
### Modelo A | Marca A | Hi Wall | 12000

- ID Condensadora: `101`.
  - SKU: `EXT-A`.
- ID Evaporadora: `102`.
  - Modelo: `MODELO / INT-A`.
  - SKU: `INT-A`.
- ID Painel: `NA`.

### Modelo B | Marca A | Cassete | 18000

- ID Condensadora: `201`.
  - SKU: `EXT-B`.
- ID Evaporadora: `202`.
  - SKU: `INT-B`.
- ID Painel: `301`.
  - SKU: `PANEL`.

### Modelo C | Marca A | Cassete | 24000

- ID Condensadora: `211`.
- ID Evaporadora: `212`.
- ID Painel: `301`.

### Integrado | Marca B | Cassete | 36000

- ID único do conjunto (condensadora + evaporadora): `401`.
- ID Painel: `402`.

### Multi | Marca B | Multi-Split | 48000

- ID Condensadora: `501`.
- ID Evaporadora (12000 BTU, quantidade 2): `502`.
- ID Evaporadora (24000 BTU, quantidade 1): `503`.
- ID Painel: `NA`.

### Purificador | Marca B | Purificador | N/A

- ID único do aparelho completo: `601`.
- ID Painel: `NA`.

## Produtos completos pendentes de ID ERP
### Pendente | Marca B | Hi Wall | 30000

- SKU sem ID ERP localizado: `SEM-ID`.
'''


def row(pid,qty=1,unit='UN',value=100):
    return {'ID':pid,'QtdX10000':qty*10000,'Un.':unit,'ValorCentavos':value}


def test_parser_preserves_roles_quantities_integrated_ids_and_pending():
    parsed=parse_catalog(CATALOG)
    assert len(parsed['composicoes'])==6
    assert len(parsed['registros'])==7
    evaporator=parsed['composicoes'][0]['componentes'][1]
    assert (evaporator['modelo_original'],evaporator['sku_original'])==('MODELO / INT-A','INT-A')
    integrated=next(c for c in parsed['composicoes'] if c['nome']=='Integrado')
    assert json.loads(integrated['componentes'][0]['papeis_inclusos_json'])==['condensadora','evaporadora']
    assert len(integrated['componentes'])==2  # Não inventa IDs físicos para o conjunto integrado.
    multi=next(c for c in parsed['composicoes'] if c['nome']=='Multi')
    assert [c['quantidade_requerida'] for c in multi['componentes']]==[1,2,1]
    assert multi['componentes'][1]['btu_componente']==12000
    assert multi['componentes'][1]['quantidade_base']=='explicita'
    assert multi['componentes'][0]['quantidade_base']=='convencao_unitaria_revisavel'
    complete=next(c for c in parsed['composicoes'] if c['nome']=='Purificador')
    assert complete['btu'] is None and complete['btu_status']=='nao_aplicavel'
    assert parsed['registros'][-1]['status']=='pendente_id'
    first_block=CATALOG.split('## Composições registradas')[1].split('### Modelo B')[0]
    duplicate=parse_catalog(CATALOG+'\n## Composições registradas'+first_block)
    assert len(duplicate['composicoes'])==6


def test_parser_unknown_role_or_malformed_component_fails():
    with pytest.raises(ValueError,match='Papel desconhecido'):
        parse_catalog(CATALOG.replace('ID Condensadora','ID Motor',1))
    with pytest.raises(ValueError,match='Linha de componente inválida'):
        parse_catalog(CATALOG.replace('`101`.','`101` sem ponto',1))


def test_multi_quantity_and_leftover_parts():
    candidates,demands=recognize_document([row('A',3),row('B',5),row('C',2)],{'X':{'A':1,'B':2,'C':1}})
    assert candidates['X']['quantidade_reconhecida']==2
    assert demands['B']['X']==40000
    assert demands['A']['X']==20000


def test_shared_panel_not_double_counted_and_sufficient_stock_resolves():
    requirements={'X':{'A':1,'B':1,'P':1},'Y':{'C':1,'D':1,'P':1}}
    rows=[row(p) for p in ('A','B','C','D','P')]
    candidates,demands=recognize_document(rows,requirements)
    assert {c['status'] for c in candidates.values()}=={'ambiguo'}
    assert not demands
    candidates,_=recognize_document(rows+[row('P')],requirements)
    assert sum(c['quantidade_reconhecida'] for c in candidates.values())==2


def test_incomplete_alternative_does_not_prevent_complete_set():
    candidates,_=recognize_document([row('A'),row('B')],{'X':{'A':1,'B':1},'Y':{'A':1,'C':1}})
    assert candidates['X']['quantidade_reconhecida']==1
    assert candidates['Y']['status']=='incompleto'
    assert json.loads(candidates['Y']['faltantes_json'])=={'C':1}


@pytest.mark.parametrize('bad',[row('B',.5),row('B',1,'KG'),row('B',-1),row('B',0),row('B',1,value=0)])
def test_invalid_quantities_do_not_manufacture_complete_sets(bad):
    candidates,_=recognize_document([row('A'),bad],{'X':{'A':1,'B':1}})
    assert candidates['X']['status']=='quantidade_invalida'
    assert candidates['X']['quantidade_reconhecida']==0


def test_returns_positive_or_negative_quantities_use_value_sign():
    for qty in (-2,2):
        candidates,_=recognize_document([row('A',qty,value=-100),row('B',qty,value=-100)],{'X':{'A':1,'B':1}})
        assert candidates['X']['quantidade_reconhecida']==2


def setup_db(tmp_path):
    root=tmp_path/'project'
    shutil.copytree(PROJECT/'sql',root/'sql')
    raw=root/'data'/'raw'/'MapaEstVd';raw.mkdir(parents=True)
    make_xls(raw/'MapaEstVdQ1A2026.Xls')
    assert load_all(root)['published']==1
    initialize_hvac_database(root/'data'/'warehouse'/'analytics.sqlite',root)
    db=connect_db(root/'data'/'warehouse'/'analytics.sqlite')
    # Preserva linhagem sintética real criada pelo pipeline.
    original=dict(db.execute('SELECT * FROM fato_item_documento').fetchone())
    db.execute('DELETE FROM fato_item_documento')
    fixtures=[('N1','101',3,300),('N1','102',2,200),('N1','999',4,400),
              ('N2','101',-1,-100),('N2','102',-1,-100),
              ('N3','201',1,100),('N3','202',1,100),('N3','211',1,100),('N3','212',1,100),('N3','301',1,100),
              ('N4','401',1,100),('N4','402',1,100),('N5','601',1,100)]
    for n,(nf,pid,qty,value) in enumerate(fixtures,1):
        data=original|dict(NF=nf,ID=pid,QtdX10000=qty*10000,QtdTexto=str(qty),ValorCentavos=value,ValorTexto=str(value/100),linhaOrigem=n,Unidade='UN')
        db.execute(f'INSERT INTO fato_item_documento({",".join(data)}) VALUES({",".join("?" for _ in data)})',tuple(data.values()))
    source=root/'composicaoProdutosHVAC.md';source.write_text(CATALOG)
    return root,db,source


def test_database_end_to_end_idempotency_lineage_money_csv_and_freshness(tmp_path):
    root,db,source=setup_db(tmp_path)
    try:
        first=load_catalog(db,source);second=load_catalog(db,source)
        assert first['catalogo_id']==second['catalogo_id'] and second['idempotente']
        assert first['pendencias']==1
        shared=db.execute("SELECT * FROM dim_hvac_produto WHERE produto_id='301'").fetchone()
        assert shared['btu_componente'] is None
        assert json.loads(shared['btus_composicoes_json'])==[18000,24000]
        processed=refresh_recognition(db)
        assert not processed['idempotente']
        assert refresh_recognition(db)['idempotente']
        report=verify_hvac(db)
        assert report['ok'] and report['linhas']==13
        assert report['conjuntos']['reconhecido']=={'vendidos':4,'devolvidos':1}
        unknown=db.execute("SELECT * FROM vw_hvac_itens WHERE produto_id='999'").fetchone()
        assert unknown['status']=='nao_mapeado_catalogo' and unknown['marca'] is None
        partial=db.execute("SELECT * FROM vw_hvac_itens WHERE nf='N1' AND produto_id='101'").fetchone()
        assert partial['quantidade_fora_conjuntos_x10000']==10000
        assert partial['quantidade_em_conjuntos_x10000']==20000
        assert db.execute('SELECT SUM(valor_centavos) FROM vw_hvac_itens').fetchone()[0]==db.execute('SELECT SUM(ValorCentavos) FROM vw_itens_venda').fetchone()[0]
        assert db.execute("SELECT SUM(conjuntos_vendidos) FROM vw_hvac_conjuntos_documento WHERE nf='N3'").fetchone()[0]==0
        outputs=export_catalog(db,root/'data'/'warehouse'/'hvac')
        assert len(outputs)==5 and all(Path(p).is_file() for p in outputs)
        text=Path(outputs[0]).read_text(encoding='utf-8-sig')
        assert 'ids_condensadora' in text and 'componentes_json' in text
        assert db.execute("SELECT modelo_original FROM bridge_hvac_componente WHERE produto_id='102'").fetchone()[0]=='MODELO / INT-A'
        assert 'modelo_original' not in Path(outputs[1]).read_text(encoding='utf-8-sig').splitlines()[0]
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        # Snapshot anterior não pode continuar parecendo atual após mudar o catálogo.
        source.write_text(CATALOG.replace('Modelo A','Modelo A revisto'))
        load_catalog(db,source)
        assert not verify_hvac(db)['ok']
        assert db.execute('SELECT COUNT(*) FROM vw_hvac_itens').fetchone()[0]==0
        refresh_recognition(db)
        assert verify_hvac(db)['ok']
        # Mudança de releases despublica as views derivadas sem apagar o histórico.
        db.execute('DELETE FROM ctl_particao_ativa')
        assert not verify_hvac(db)['ok']
        assert db.execute('SELECT COUNT(*) FROM vw_hvac_conjuntos_documento').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM fato_hvac_item_classificado').fetchone()[0]==26
        refresh_recognition(db)
        assert verify_hvac(db)['ok'] and verify_hvac(db)['linhas']==0
    finally:db.close()


def test_bad_catalog_does_not_replace_good_catalog(tmp_path):
    root,db,source=setup_db(tmp_path)
    try:
        good=load_catalog(db,source)
        source.write_text(CATALOG.replace('ID Condensadora','ID Desconhecido',1))
        with pytest.raises(ValueError):load_catalog(db,source)
        assert db.execute('SELECT catalogo_id FROM ctl_hvac_catalogo_ativo').fetchone()[0]==good['catalogo_id']
    finally:db.close()


def test_mixed_units_for_same_product_are_not_summed():
    candidates,_=recognize_document([row('A'),row('B',1,'AP'),row('B',1,'UN')],{'X':{'A':1,'B':1}})
    assert candidates['X']['status']=='quantidade_invalida'
    assert candidates['X']['quantidade_reconhecida']==0


def test_independent_sets_survive_other_ambiguous_group():
    candidates,_=recognize_document([row(p) for p in ('A','B','C','D')],
        {'X':{'A':1,'B':1},'Y':{'A':1,'B':1},'Z':{'C':1,'D':1}})
    assert candidates['X']['status']==candidates['Y']['status']=='ambiguo'
    assert candidates['Z']['quantidade_reconhecida']==1


def test_canonical_composition_id_ignores_sku_but_not_variant_ids():
    original=parse_catalog(CATALOG)['composicoes'][0]
    changed=parse_catalog(CATALOG.replace('EXT-A','EXT-A-CORRIGIDO'))['composicoes'][0]
    variant=parse_catalog(CATALOG.replace('`101`','`1001`'))['composicoes'][0]
    assert original['composicao_id']==changed['composicao_id']
    assert original['composicao_id']!=variant['composicao_id']


def test_sale_return_and_homonymous_documents_are_not_mixed(tmp_path):
    root,db,source=setup_db(tmp_path)
    try:
        load_catalog(db,source)
        db.execute("UPDATE fato_item_documento SET NF='N1',ValorCentavos=-100,QtdX10000=-20000 WHERE NF='N1' AND ID='102'")
        # N1 tem condensadora vendida e evaporadora devolvida: nenhum conjunto.
        refresh_recognition(db)
        assert db.execute("SELECT SUM(quantidade_reconhecida) FROM vw_hvac_conjuntos_documento WHERE nf='N1'").fetchone()[0]==0
        db.execute("UPDATE fato_item_documento SET ValorCentavos=100,QtdX10000=20000,Emissao='2026-01-16' WHERE NF='N1' AND ID='102'")
        refresh_recognition(db)
        # A mesma NF em datas diferentes também não pode formar um conjunto.
        assert db.execute("SELECT SUM(quantidade_reconhecida) FROM vw_hvac_conjuntos_documento WHERE nf='N1'").fetchone()[0]==0
    finally:db.close()


def test_catalog_replacement_failure_preserves_active_mart_and_can_resume(tmp_path,monkeypatch):
    import mapaestvd_etl.hvac as hvac
    root,db,source=setup_db(tmp_path)
    try:
        previous=load_hvac(root)
        source.write_text(CATALOG.replace('Modelo A','Modelo A nova versão'))
        verify_original=hvac._verify_run
        def fail(*args):raise RuntimeError('Falha injetada antes de publicar')
        monkeypatch.setattr(hvac,'_verify_run',fail)
        with pytest.raises(RuntimeError,match='Falha injetada'):load_hvac(root)
        monkeypatch.setattr(hvac,'_verify_run',verify_original)
        assert db.execute('SELECT COUNT(*) FROM ctl_hvac_processamento').fetchone()[0]==1
        assert verify_hvac(db)['processamento_id']==previous['reconhecimento']['processamento_id']
        assert verify_hvac(db)['catalogo_id']==previous['catalogo']['catalogo_id']
        assert db.execute('SELECT COUNT(*) FROM vw_hvac_itens').fetchone()[0]==13
        result=load_hvac(root)
        assert result['catalogo']['idempotente'] and verify_hvac(db)['ok']
        assert verify_hvac(db)['catalogo_id']!=previous['catalogo']['catalogo_id']
    finally:db.close()


def test_individual_components_are_not_invented_as_a_closed_multisplit():
    extra='''
## Cadastro de componentes — itens não agrupados em conjuntos fechados
### Multi-Split Marca Exemplo
#### Regra de reconhecimento variável
- Critério: 1 condensadora + 1..N evaporadoras.
- Mínimo de evaporadoras por condensadora: `1`.
- Escopo da associação: `mesmo_documento_e_movimento`.
#### Condensadoras
- `701` — UNID. CONDENSADORA — 27000 BTU.
  - SKU: `EXT-701`.
#### Evaporadoras e painéis — Linha fictícia
- `702` — UNIDADE EVAPORADORA LINHA X — 12000 BTU.
  - SKU: `INT-702`.
  - Painel `703` — PAINEL LINHA X.
    - SKU: `PANEL-703`.
'''
    parsed=parse_catalog(CATALOG+extra)
    assert len(parsed['composicoes'])==7
    variable, = [composition for composition in parsed['composicoes']
                 if composition['forma_comercializacao']=='composicao_variavel']
    assert variable['componentes']==[]
    assert len(parsed['individuais'])==3
    assert parsed['individuais'][-1]['papel']=='painel'
    assert parsed['individuais'][-1]['btu_componente'] is None
    assert parsed['individuais'][-1]['sku_original']=='PANEL-703'
