import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('pipeline',ROOT/'pipelines/build.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name);self.db=self.path/'synthetic.sqlite'
        with sqlite3.connect(self.db) as c:
            c.executescript('''
            CREATE TABLE vw_hvac_status(atualizado INTEGER,catalogo_id TEXT,regras_version TEXT,processado_em TEXT);
            INSERT INTO vw_hvac_status VALUES(1,'synthetic','test','2026-11-04');
            CREATE TABLE vw_itens_venda("Emissão" TEXT,NF TEXT,ValorCentavos INTEGER,Responsavel TEXT,Artigo TEXT,releaseId INTEGER,
              coberturaInicio TEXT,coberturaFim TEXT,coberturaCompleta INTEGER,statusQualidade TEXT,dataDeExecucao TEXT);
            INSERT INTO vw_itens_venda VALUES
              ('2026-01-02','SAME',1001,'VENDEDORA A','SYNTH',1,'2026-01-02','2026-02-28',0,'nao_certificada','test'),
              ('2026-01-03','SAME',-101,'VENDEDORA B','SYNTH',1,'2026-01-02','2026-02-28',0,'nao_certificada','test'),
              ('2026-02-04','B',0,'VENDEDORA A','SYNTH',1,'2026-01-02','2026-02-28',0,'nao_certificada','test'),
              ('2026-02-05','RETURN',-50,'VENDEDORA B','SYNTH',1,'2026-01-02','2026-02-28',0,'nao_certificada','test');
            CREATE TABLE vw_hvac_itens(processamento_id INTEGER,release_id INTEGER,arquivo_sha256 TEXT,linha_origem INTEGER,
              quantidade_x10000 INTEGER,movimento TEXT,catalogo_id TEXT,emissao TEXT,status TEXT,valor_centavos INTEGER,responsavel TEXT,documento_id TEXT);
            INSERT INTO vw_hvac_itens VALUES
              (1,1,'h1',1,10000,'venda','synthetic','2026-01-02','em_conjunto',1001,'VENDEDORA A','d1'),
              (1,1,'h2',2,10000,'devolucao','synthetic','2026-01-03','nao_mapeado_catalogo',-101,'VENDEDORA B','d2'),
              (1,1,'h3',3,90000,'indeterminado','synthetic','2026-02-04','quantidade_invalida',0,'VENDEDORA A','d3'),
              (1,1,'h4',4,10000,'devolucao','synthetic','2026-02-05','nao_mapeado_catalogo',-50,'VENDEDORA B','d4');
            CREATE TABLE bridge_hvac_alocacao(processamento_id INTEGER,release_id INTEGER,arquivo_sha256 TEXT,linha_origem INTEGER,catalogo_id TEXT,composicao_id TEXT,quantidade_x10000 INTEGER);
            INSERT INTO bridge_hvac_alocacao VALUES (1,1,'h1',1,'synthetic','C',10000),(1,1,'h2',2,'synthetic','C',10000);
            CREATE TABLE dim_hvac_composicao(catalogo_id TEXT,composicao_id TEXT,nome TEXT,marca TEXT,tipo TEXT,btu INTEGER);
            INSERT INTO dim_hvac_composicao VALUES ('synthetic','C','SYNTH','SYNTH','Split',12000);
            CREATE TABLE vw_hvac_conjuntos_documento(emissao TEXT,composicao_id TEXT,nome TEXT,marca TEXT,tipo TEXT,btu INTEGER,conjuntos_vendidos INTEGER,conjuntos_devolvidos INTEGER,conjuntos_liquidos INTEGER,status TEXT,processamento_id INTEGER,documento_id TEXT);
            INSERT INTO vw_hvac_conjuntos_documento VALUES('2026-01-02','C','SYNTH','SYNTH','Split',12000,1,0,1,'reconhecido',1,'d1'),('2026-01-03','C','SYNTH','SYNTH','Split',12000,0,1,-1,'reconhecido',1,'d2');
            CREATE TABLE vw_hvac_partes(emissao TEXT,produto_id TEXT,descricao_erp TEXT,marca TEXT,papel TEXT,unidade TEXT,status TEXT,quantidade_vendida_x10000 INTEGER,quantidade_devolvida_x10000 INTEGER,quantidade_fora_conjuntos_x10000 INTEGER,valor_centavos INTEGER);
            INSERT INTO vw_hvac_partes VALUES('2026-02-04','X','SYNTH','SYNTH','painel','MQ','quantidade_invalida',90000,0,90000,0);
            ''')
    def test_precision_distinct_and_invalid_units(self):
        before=m.digest(self.db);d=m.extract(self.db,'2026-01-02','2026-10-31')
        self.assertEqual(d['meta']['schema_version'],1)
        self.assertEqual(d['meta']['conciliacao']['vendas']['liquido'],850)
        self.assertEqual(d['meta']['conciliacao']['vendas']['nfs'],1)
        self.assertEqual(d['hvac']['componentes'][0]['vendido'],0)
        self.assertEqual(d['hvac']['componentes'][0]['invalidas'],1)
        with sqlite3.connect(self.db) as c:
            self.assertIn('Responsavel',{r[1] for r in c.execute('PRAGMA table_info(vw_itens_venda)')})
            self.assertIn('responsavel',{r[1] for r in c.execute('PRAGMA table_info(vw_hvac_itens)')})
        self.assertEqual([(r['nome'],r['vendido'],r['devolvido']) for r in d['vendedores']['valores']],
                         [('VENDEDORA A',1001,0),('VENDEDORA B',0,101),('VENDEDORA A',0,0),('VENDEDORA B',0,50)])
        self.assertEqual([(r['nome'],r['btu'],r['vendido'],r['devolvido']) for r in d['vendedores']['maquinas']],
                         [('VENDEDORA A',12000,1,0),('VENDEDORA B',12000,0,1)])
        self.assertEqual(m.digest(self.db),before)
    def test_all_sellers_and_ambiguous_documents(self):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE vw_itens_venda SET Responsavel='  Fulano  ' WHERE ValorCentavos=-101")
            c.execute("UPDATE vw_itens_venda SET Responsavel=NULL WHERE NF='RETURN'")
            c.execute("UPDATE vw_hvac_itens SET responsavel='  Fulano  ' WHERE documento_id='d2'")
            c.execute("UPDATE vw_hvac_conjuntos_documento SET btu=NULL WHERE documento_id='d2'")
            c.execute("INSERT INTO vw_hvac_itens SELECT processamento_id,release_id,arquivo_sha256,linha_origem,quantidade_x10000,movimento,catalogo_id,emissao,status,valor_centavos,'OUTRA',documento_id FROM vw_hvac_itens WHERE documento_id='d1'")
            # Keep the existing source-row reconciliation valid for this synthetic extra row.
            c.execute("INSERT INTO vw_itens_venda SELECT * FROM vw_itens_venda WHERE NF='SAME' AND ValorCentavos>0")
        d=m.extract(self.db,'2026-01-02','2026-10-31')
        self.assertTrue(any(r['nome']=='  Fulano  ' and r['devolvido']==101 for r in d['vendedores']['valores']))
        self.assertTrue(any(r['nome']=='Sem identificação' for r in d['vendedores']['valores']))
        self.assertTrue(any(r['nome']=='Atribuição ambígua' and r['vendido']==1 for r in d['vendedores']['maquinas']))
        self.assertTrue(any(r['nome']=='  Fulano  ' and r['btu'] is None and r['devolvido']==1 for r in d['vendedores']['maquinas']))
        self.assertEqual(d['meta']['conciliacao']['vendas']['liquido'],1851)
    def test_stale_refuses_publication_and_keeps_last(self):
        output=self.path/'output';output.mkdir();(output/'current.json').write_text('{"last":"valid"}')
        with sqlite3.connect(self.db) as c:c.execute('UPDATE vw_hvac_status SET atualizado=0')
        with patch.object(m, 'verified_demo_data', side_effect=m.extract):
            with self.assertRaisesRegex(ValueError,'obsoleto'):m.build(self.db,output=output)
        self.assertEqual(json.loads((output/'current.json').read_text()),{'last':'valid'})
    def test_fanout_fails(self):
        with sqlite3.connect(self.db) as c:c.execute("INSERT INTO vw_hvac_itens SELECT * FROM vw_hvac_itens LIMIT 1")
        with self.assertRaisesRegex(ValueError,'Grão HVAC diverge'):m.extract(self.db,'2026-01-02','2026-10-31')
    def test_money_divergence_fails(self):
        with sqlite3.connect(self.db) as c:c.execute('UPDATE vw_hvac_itens SET valor_centavos=10')
        with self.assertRaisesRegex(ValueError,'Centavos HVAC divergem'):m.extract(self.db,'2026-01-02','2026-10-31')
    def test_empty_refuses(self):
        with self.assertRaisesRegex(ValueError,'sem dados'):m.extract(self.db,'2025-01-01','2025-02-01')
    def test_hierarchy_embedded_and_no_external_resources(self):
        with patch.object(m, 'verified_demo_data', side_effect=m.extract):
            release=m.build(self.db,output=self.path/'output')
        self.assertEqual(len(list((release/'dashboards').glob('*.html'))),5)
        self.assertEqual(json.loads((release/'data/vendas/2026/01.json').read_text())['dados']['dias'][0]['vendido'],1001)
        for html in (release/'dashboards').glob('*.html'):
            text=html.read_text();self.assertNotIn('__DATA__',text);self.assertNotIn('<script src=',text);self.assertNotIn('<link ',text)
            for notice in ('NOTICE-echarts.txt', 'LICENSE-echarts.txt', 'LICENSE-d3.txt'):
                self.assertIn((ROOT/'vendor'/notice).read_text(), text)
        with zipfile.ZipFile(release/'cinco-dashboards.zip') as archive:
            self.assertEqual(len(archive.namelist()), 5)
            for name in archive.namelist():
                html=archive.read(name).decode('utf-8')
                self.assertIn((ROOT/'vendor/NOTICE-echarts.txt').read_text(), html)
                self.assertIn((ROOT/'vendor/LICENSE-d3.txt').read_text(), html)
        self.assertEqual(json.loads((self.path/'output/current.json').read_text())['path'],f'releases/{release.name}')

if __name__=='__main__':unittest.main()
