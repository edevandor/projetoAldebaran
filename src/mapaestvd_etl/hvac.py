"""Catálogo HVAC imutável e reconhecimento conservador por documento.

Nenhum atributo técnico é inferido a partir de SKU ou descrição suja do ERP.
Quantidades omitidas usam uma convenção unitária explícita e auditável.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .db import connect_db, initialize_database, timestamp_now, _execute_sql_script

PARSER_VERSION = 'hvac-md-v3'
RULES_VERSION = 'hvac-documento-v3'
UNIT_UNITS = frozenset({'UN', 'AP', 'CJ', 'PC'})


def packed(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value) -> str:
    return hashlib.sha256(packed(value).encode()).hexdigest()


def normalized(value: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', value).split()).upper()


def one(values):
    unique = {v for v in values if v is not None}
    return next(iter(unique)) if len(unique) == 1 else None


def _component_attributes(lines, index, first_line):
    attributes = {}
    for position in range(index + 1, len(lines)):
        declaration = re.match(r'^\s+- (SKU|Modelo):\s*(.*)$', lines[position])
        if not declaration:
            break
        field, literal = declaration.groups()
        literal = literal.rstrip()
        match = re.fullmatch(r'`([^`]+)`\.?', literal)
        missing_sku = field == 'SKU' and literal in {'não localizado.', 'falha.'}
        if field in attributes or (not match and not missing_sku):
            raise ValueError(f'{field} inválido ou repetido na linha {first_line + position}')
        attributes[field] = match[1] if match else None
    return attributes


def parse_catalog(text: str) -> dict:
    """Lê todas as seções; sintaxe de componente desconhecida bloqueia a carga."""
    lines = text.splitlines()
    section = ''
    records, individuals, variable_rules = [], [], []
    compositions = {}
    headings = [i for i, line in enumerate(lines) if re.match(r'^#{2,3} ', line)] + [len(lines)]
    for position, start in enumerate(headings[:-1]):
        heading = lines[start]
        if heading.startswith('## '):
            section = heading[3:]
            continue
        if section in ('Modelo de registro', 'Objetivo'):
            continue
        end = headings[position+1]
        title = heading[4:]
        body = lines[start+1:end]
        raw = '\n'.join(lines[start:end])
        if section.startswith('Cadastro de componentes'):
            if title != 'Multi-Split Marca Exemplo':
                raise ValueError(f'Família de componentes sem parser: linha {start+1}')
            role, family = None, None
            individual_start = len(individuals)
            rule_minimum = None
            rule_scope = None
            rule_text = []
            for i, line in enumerate(body):
                if line.startswith('#### '):
                    family = line[5:]
                    role = ('condensadora' if family.startswith('Condensadoras') else
                            None if family == 'Regra de reconhecimento variável' else 'evaporadora')
                    continue
                if family == 'Regra de reconhecimento variável':
                    rule_text.append(line)
                    minimum = re.match(r'- Mínimo de evaporadoras por condensadora: `(\d+)`\.$', line)
                    scope = re.match(r'- Escopo da associação: `([^`]+)`\.$', line)
                    if minimum: rule_minimum = int(minimum[1])
                    if scope: rule_scope = scope[1]
                    continue
                m = re.match(r'- `(\d+)` — (.+) — (\d+) BTU\.', line)
                panel = re.match(r'\s+- Painel `(\d+)` — (.+)\.', line)
                if m:
                    if role not in {'condensadora','evaporadora'}:
                        raise ValueError(f'Papel de componente individual ausente: linha {start+2+i}')
                    individuals.append(dict(produto_id=m[1], papel=role, descricao=m[2], marca='MARCA EXEMPLO',
                        tipo='Multi-Split', btu_componente=int(m[3]),
                        sku_original=_component_attributes(body,i,start+2).get('SKU'), linha_fonte=start+2+i))
                elif panel:
                    individuals.append(dict(produto_id=panel[1], papel='painel', descricao=panel[2], marca='MARCA EXEMPLO',
                        tipo='Multi-Split', btu_componente=None,
                        sku_original=_component_attributes(body,i,start+2).get('SKU'), linha_fonte=start+2+i))
                elif re.match(r'\s*- `\d+`|\s*- Painel `',line):
                    raise ValueError(f'Componente individual não interpretado: linha {start+2+i}')
            group_parts = individuals[individual_start:]
            condenser_ids = sorted(p['produto_id'] for p in group_parts if p['papel']=='condensadora')
            evaporator_ids = sorted(p['produto_id'] for p in group_parts if p['papel']=='evaporadora')
            if not condenser_ids or not evaporator_ids:
                raise ValueError(f'Grupo Multi-Split sem condensadoras ou evaporadoras: linha {start+1}')
            if rule_minimum != 1 or rule_scope != 'mesmo_documento_e_movimento':
                raise ValueError(f'Regra variável Multi-Split ausente ou inválida: linha {start+1}')
            if not any('1 condensadora + 1..N evaporadoras' in line for line in rule_text):
                raise ValueError(f'Critério variável Multi-Split ausente: linha {start+1}')
            composition_id = digest(['multisplit_variavel','MARCA EXEMPLO',condenser_ids,evaporator_ids,rule_minimum,rule_scope])
            compositions[composition_id] = dict(composicao_id=composition_id,nome='MULTI-SPLIT MARCA EXEMPLO',
                marca='MARCA EXEMPLO',marca_original='MARCA EXEMPLO',tipo='Multi-Split',btu=None,btu_status='nao_informado',
                forma_comercializacao='composicao_variavel',tecnologia=None,ciclo=None,tensao_literal=None,
                refrigerante_literal=None,painel_status='nao_aplicavel',vigencia_inicio=None,vigencia_fim=None,
                vigencia_status='nao_informada',observacoes='\n'.join(line for line in rule_text if line.startswith('- ')),
                componentes=[])
            variable_rules.append(dict(composicao_id=composition_id,marca='MARCA EXEMPLO',tipo='Multi-Split',
                papel_ancora='condensadora',papel_dependente='evaporadora',minimo_dependentes=rule_minimum,
                escopo_associacao=rule_scope,estrategia_rateio='uma_por_condensadora_depois_distribuir'))
            records.append(dict(linha_fonte=start+1,composicao_id=composition_id,secao=section,titulo_original=title,
                                texto_original=raw,status='componente_individual'))
            continue
        pieces = [part.strip() for part in title.split('|')]
        if len(pieces) != 4:
            raise ValueError(f'Título sem quatro campos: linha {start+1}')
        name, brand, kind, btu_raw = pieces
        if btu_raw.isdecimal() and int(btu_raw)>0:
            btu, btu_status = int(btu_raw), 'informado'
        elif normalized(btu_raw) in {'N/A', 'NA'}:
            btu, btu_status = None, 'nao_aplicavel'
        else:
            raise ValueError(f'BTU inválido na linha {start+1}: {btu_raw}')
        components, panel_status = [], 'nao_informado'
        for i, line in enumerate(body):
            m = re.match(r'- (ID[^:\n]+): `([^`]+)`\.$',line)
            if not m:
                if line.startswith('- ID ') and ': `' in line:
                    raise ValueError(f'Linha de componente inválida: {start+2+i}')
                continue
            label, product = m.groups()
            base = label.split(' (')[0]
            included = []
            if label.startswith('ID único do conjunto'):
                included = re.search(r'\(([^)]+)\)',label)[1].split(' + ')
                role = 'conjunto_integrado'
                if 'painel' in included:
                    panel_status = 'incluso_no_id_conjunto'
            elif label == 'ID único do aparelho completo':
                role = 'aparelho_completo'
            else:
                role = {'ID Condensadora':'condensadora','ID Evaporadora':'evaporadora',
                        'ID Painel':'painel','ID Controle':'controle'}.get(base)
                if role is None:
                    raise ValueError(f'Papel desconhecido: {label}')
            if product == 'NA':
                if role == 'painel' and panel_status != 'incluso_no_id_conjunto':
                    panel_status = 'nao_aplicavel'
                elif role != 'painel':
                    raise ValueError(f'NA em componente obrigatório: linha {start+2+i}')
                continue
            if not product.isdecimal():
                raise ValueError(f'ID inválido na linha {start+2+i}')
            if role == 'painel':
                panel_status = 'id_separado'
            quantity = re.search(r'quantidade (\d+)', label)
            capacity = re.search(r'(\d+) BTU',label)
            attributes = _component_attributes(body,i,start+2)
            sku = attributes.get('SKU')
            components.append(dict(produto_id=product,papel=role,papeis_inclusos_json=packed(included),
                sku_original=sku,modelo_original=attributes.get('Modelo'),
                sku_status='nao_localizado' if sku is None or sku.casefold()=='não localizado' else 'informado',
                quantidade_requerida=int(quantity[1]) if quantity else 1,
                quantidade_base='explicita' if quantity else 'convencao_unitaria_revisavel',
                btu_componente=int(capacity[1]) if capacity else (btu if role=='aparelho_completo' else None),
                linha_fonte=start+2+i))
        record = dict(linha_fonte=start+1,composicao_id=None,secao=section,titulo_original=title,
                      texto_original=raw,status='pendente_id')
        if components:
            if any(c['quantidade_requerida']<=0 for c in components):
                raise ValueError('Quantidade requerida deve ser positiva')
            # Não usa SKU: códigos textuais podem ser repetidos, ausentes ou incorretos.
            identity = [normalized(name),normalized(brand),normalized(kind),btu,
                        sorted((c['papel'],c['produto_id'],c['quantidade_requerida']) for c in components)]
            cid = digest(identity)
            upper_name = normalized(name)
            technology = 'INVERTER' if 'INVERTER' in upper_name else ('ON/OFF' if 'ON/OFF' in upper_name else None)
            cycle = 'Q/F' if 'Q/F' in upper_name else ('FRIO' if re.search(r'\bFRIO\b',upper_name) else None)
            voltage = re.search(r'\b(?:110|127|220|380)\s*V\b',upper_name)
            refrigerant = re.search(r'\bR-?\s*(?:22|32|410A?)\b',upper_name)
            form = ('id_unico' if len(components)==1 and components[0]['papel'] in
                    {'conjunto_integrado','aparelho_completo'} else 'multicomponente')
            notes = '\n'.join(line for line in body if line.startswith('- ') and not line.startswith('- ID '))
            if cid not in compositions:
                compositions[cid] = dict(composicao_id=cid,nome=name,marca=normalized(brand),marca_original=brand,
                    tipo=kind,btu=btu,btu_status=btu_status,forma_comercializacao=form,tecnologia=technology,
                    ciclo=cycle,tensao_literal=voltage[0] if voltage else None,
                    refrigerante_literal=refrigerant[0] if refrigerant else None,
                    painel_status=panel_status,observacoes=notes,componentes=components)
            else:
                old = compositions[cid]
                comparable = ('papel', 'produto_id', 'quantidade_requerida', 'papeis_inclusos_json',
                              'sku_original', 'modelo_original', 'btu_componente')
                previous_parts, revised_parts = (
                    Counter(tuple(part[field] for field in comparable) for part in parts)
                    for parts in (old['componentes'], components)
                )
                if previous_parts != revised_parts or old['painel_status'] != panel_status:
                    raise ValueError(f'Repetição da composição com atributos conflitantes: linha {start+1}')
                if notes and notes not in old['observacoes']:
                    old['observacoes'] += '\n'+notes
            record.update(composicao_id=cid,status='composicao')
        elif 'pendentes de ID' not in section and 'SKU-only' not in section:
            raise ValueError(f'Composição sem ID fora de seção de pendências: linha {start+1}')
        records.append(record)
    if not compositions:
        raise ValueError('Catálogo não contém composições válidas')
    return dict(composicoes=list(compositions.values()),registros=records,individuais=individuals,
                regras_variaveis=variable_rules)


def _insert(connection, table, data):
    keys = ','.join(data)
    connection.execute(f'INSERT INTO {table}({keys}) VALUES ({",".join("?" for _ in data)})',tuple(data.values()))


def _load_products(connection, catalog_id, parsed):
    products = defaultdict(lambda: dict(brands=set(),roles=set(),skus=set(),btus=set(),capacities=set(),compositions=set()))
    for comp in parsed['composicoes']:
        for part in comp['componentes']:
            p=products[part['produto_id']]
            p['brands'].add(comp['marca']);p['roles'].add(part['papel']);p['compositions'].add(comp['composicao_id'])
            if part['sku_status']=='informado':p['skus'].add(part['sku_original'])
            if comp['btu'] is not None:p['btus'].add(comp['btu'])
            if part['btu_componente'] is not None:p['capacities'].add(part['btu_componente'])
    for part in parsed['individuais']:
        p=products[part['produto_id']]
        p['brands'].add(part['marca']);p['roles'].add(part['papel'])
        if part['sku_original']:p['skus'].add(part['sku_original'])
        if part['btu_componente'] is not None:p['capacities'].add(part['btu_componente'])
    for rule in parsed['regras_variaveis']:
        for part in parsed['individuais']:
            if part['marca']==rule['marca'] and part['tipo']==rule['tipo'] and part['papel'] in {
                rule['papel_ancora'],rule['papel_dependente']
            }:
                products[part['produto_id']]['compositions'].add(rule['composicao_id'])
    for pid,p in products.items():
        _insert(connection,'dim_hvac_produto',dict(catalogo_id=catalog_id,produto_id=pid,
            marca=one(p['brands']),papel=one(p['roles']),btu_componente=one(p['capacities']),
            marcas_json=packed(sorted(p['brands'])),papeis_json=packed(sorted(p['roles'])),
            skus_json=packed(sorted(p['skus'])),btus_composicoes_json=packed(sorted(p['btus'])),
            composicoes_count=len(p['compositions']),conflito_atributos=int(any(len(p[k])>1 for k in ('brands','roles','skus','capacities')))))


def load_catalog(connection, source: Path, *, knowledge_year=2026, activate=True) -> dict:
    raw=source.read_bytes(); text=raw.decode('utf-8-sig')
    parsed=parse_catalog(text)
    sha=hashlib.sha256(raw).hexdigest(); catalog_id=digest([sha,PARSER_VERSION,knowledge_year])
    connection.execute('BEGIN IMMEDIATE')
    try:
        exists=connection.execute('SELECT 1 FROM ctl_hvac_catalogo WHERE catalogo_id=?',(catalog_id,)).fetchone()
        if not exists:
            _insert(connection,'ctl_hvac_catalogo',dict(catalogo_id=catalog_id,arquivo_sha256=sha,
                parser_version=PARSER_VERSION,fonte_nome=source.name,fonte_markdown=text,
                carregado_em=timestamp_now(),ano_conhecimento=knowledge_year,
                cobertura_historica='Catálogo parcial; aplicação retrospectiva em anos anteriores ao de conhecimento, com vigência e exaustividade não comprovadas.'))
            for comp in parsed['composicoes']:
                _insert(connection,'dim_hvac_composicao',dict(catalogo_id=catalog_id,**{k:v for k,v in comp.items() if k!='componentes'}))
                for n,part in enumerate(comp['componentes'],1):
                    _insert(connection,'bridge_hvac_componente',dict(catalogo_id=catalog_id,composicao_id=comp['composicao_id'],componente_ordem=n,**part))
            for record in parsed['registros']:_insert(connection,'hvac_fonte_registro',dict(catalogo_id=catalog_id,**record))
            for part in parsed['individuais']:_insert(connection,'hvac_componente_individual',dict(catalogo_id=catalog_id,**part))
            for rule in parsed['regras_variaveis']:_insert(connection,'hvac_regra_composicao_variavel',dict(catalogo_id=catalog_id,**rule))
            _load_products(connection,catalog_id,parsed)
        if activate:
            _activate_catalog(connection, catalog_id)
        connection.execute('COMMIT')
    except Exception:
        connection.execute('ROLLBACK');raise
    return dict(catalogo_id=catalog_id,arquivo_sha256=sha,idempotente=bool(exists),
                composicoes=len(parsed['composicoes']),registros_fonte=len(parsed['registros']),
                componentes_individuais=len(parsed['individuais']),regras_variaveis=len(parsed['regras_variaveis']),
                pendencias=sum(r['status']=='pendente_id' for r in parsed['registros']))


def _activate_catalog(connection, catalog_id):
    connection.execute('''INSERT INTO ctl_hvac_catalogo_ativo VALUES(1,?)
        ON CONFLICT(singleton) DO UPDATE SET catalogo_id=excluded.catalogo_id''', (catalog_id,))


def _movement(row):
    value=row['ValorCentavos']
    return 'venda' if value>0 else ('devolucao' if value<0 else 'indeterminado')


def _valid_quantity(row):
    return (row['Un.'] in UNIT_UNITS and abs(row['QtdX10000'])>0
            and abs(row['QtdX10000'])%10000==0 and _movement(row)!='indeterminado'
            and not (row['ValorCentavos']>0 and row['QtdX10000']<0))


def _invalid_product_ids(rows):
    units=defaultdict(set)
    invalid=set()
    for row in rows:
        units[row['ID']].add(row['Un.'])
        if not _valid_quantity(row):invalid.add(row['ID'])
    # Não soma AP/UN/CJ/PC entre si para o mesmo ID sem conversão confirmada.
    invalid.update(pid for pid,values in units.items() if len(values)>1)
    return invalid


def recognize_document(rows, requirements):
    """Resolve um documento/movimento sem reutilizar recursos compartilhados.

    Um grupo conectado de candidatos completos só é aceito quando a soma das
    demandas cabe no estoque documental. Caso contrário todo o grupo é ambíguo;
    não se escolhe um modelo arbitrariamente nem se soma o limite de cada um.
    """
    available=Counter(); invalid=_invalid_product_ids(rows)
    for row in rows:
        if _valid_quantity(row):available[row['ID']]+=abs(row['QtdX10000'])//10000
        else:invalid.add(row['ID'])
    present={r['ID'] for r in rows}
    candidates={}
    for cid,required in requirements.items():
        if not present.intersection(required):continue
        missing={pid:max(0,q-available[pid]) for pid,q in required.items() if available[pid]<q}
        count=min(available[pid]//q for pid,q in required.items())
        status='quantidade_invalida' if invalid.intersection(required) else ('incompleto' if count==0 else 'reconhecido')
        candidates[cid]=dict(quantidade_candidata=count,quantidade_reconhecida=0,status=status,
            motivo={'quantidade_invalida':'Unidade, quantidade fracionária/zero ou sinal inválido; sem conversão automática.',
                    'incompleto':'Nem todos os componentes requeridos estão disponíveis.',
                    'reconhecido':'Todos os componentes disponíveis sem disputa de quantidade.'}[status],
            faltantes_json=packed(missing))
    complete={cid for cid,c in candidates.items() if c['status']=='reconhecido'}
    remaining=set(complete)
    while remaining:
        group={remaining.pop()}
        ids=set(requirements[next(iter(group))])
        while True:
            adjacent={cid for cid in remaining if ids.intersection(requirements[cid])}
            if not adjacent:break
            remaining-=adjacent;group|=adjacent
            for cid in adjacent:ids.update(requirements[cid])
        demand=Counter()
        for cid in group:
            for pid,q in requirements[cid].items():demand[pid]+=q*candidates[cid]['quantidade_candidata']
        conflict=any(q>available[pid] for pid,q in demand.items())
        for cid in group:
            if conflict:
                candidates[cid].update(status='ambiguo',motivo='Candidatos completos disputam as mesmas unidades; nenhuma escolha automática.')
            else:candidates[cid]['quantidade_reconhecida']=candidates[cid]['quantidade_candidata']
    demands=defaultdict(Counter)
    for cid,c in candidates.items():
        for pid,q in requirements[cid].items():
            if c['quantidade_reconhecida']:demands[pid][cid]=q*c['quantidade_reconhecida']*10000
    return candidates,demands


def recognize_variable_document(rows, fixed_demands, fixed_candidates, requirements, rule, anchors, dependents):
    """Aloca evaporadoras livres entre as condensadoras de uma composição variável.

    A unidade de reconhecimento é uma condensadora acompanhada por pelo menos
    ``minimo_dependentes`` evaporadoras do grupo. Composições fixas reconhecidas
    consomem suas quantidades primeiro; IDs envolvidos em disputa ficam reservados.
    """
    invalid=_invalid_product_ids(rows)
    available=Counter()
    present={row['ID'] for row in rows}
    for row in rows:
        if row['ID'] not in invalid and _valid_quantity(row):
            available[row['ID']]+=abs(row['QtdX10000'])//10000

    fixed_allocated=Counter()
    for product_id,by_composition in fixed_demands.items():
        fixed_allocated[product_id]+=sum(by_composition.values())//10000
    ambiguous_ids={product_id for composition_id,candidate in fixed_candidates.items()
        if candidate['status']=='ambiguo' for product_id in requirements[composition_id]}
    remaining={product_id:max(0,available[product_id]-fixed_allocated[product_id])
        for product_id in anchors|dependents if product_id not in ambiguous_ids}
    condenser_available={product_id:remaining.get(product_id,0) for product_id in anchors}
    evaporator_available={product_id:remaining.get(product_id,0) for product_id in dependents}
    condenser_count=sum(condenser_available.values())
    evaporator_count=sum(evaporator_available.values())
    invalid_group_ids=invalid & (anchors|dependents)

    # Evaporadoras avulsas não criam uma linha candidata Multi-Split.
    if condenser_count==0:
        if not (present & anchors & invalid_group_ids):
            return None,Counter()
        candidate_count=0
        recognized_count=0
        status='quantidade_invalida'
        reason='Condensadora Multi-Split presente, mas sua unidade/quantidade não pode ser alocada.'
        condenser_allocation={}
        evaporator_allocation={}
    else:
        candidate_count=condenser_count
        recognized_count=min(condenser_count,evaporator_count//rule['minimo_dependentes'])
        condenser_allocation={}
        systems=[]
        left=recognized_count
        for product_id in sorted(condenser_available):
            assigned=min(left,condenser_available[product_id])
            if assigned:
                condenser_allocation[product_id]=assigned
                systems.extend(dict(numero_sistema=len(systems)+1,condensadora_id=product_id,evaporadoras=Counter())
                    for _ in range(assigned))
                left-=assigned
            if not left:break
        evaporator_remaining=Counter(evaporator_available)
        for system in systems:
            for _ in range(rule['minimo_dependentes']):
                product_id=next((pid for pid in sorted(evaporator_remaining) if evaporator_remaining[pid]>0),None)
                if product_id is None:raise RuntimeError('Rateio Multi-Split perdeu uma evaporadora mínima')
                system['evaporadoras'][product_id]+=1
                evaporator_remaining[product_id]-=1
        system_index=0
        while any(qty>0 for qty in evaporator_remaining.values()) and systems:
            product_id=next(pid for pid in sorted(evaporator_remaining) if evaporator_remaining[pid]>0)
            systems[system_index]['evaporadoras'][product_id]+=1
            evaporator_remaining[product_id]-=1
            system_index=(system_index+1)%len(systems)
        evaporator_allocation=Counter()
        for system in systems:
            for product_id,qty in system['evaporadoras'].items():evaporator_allocation[product_id]+=qty
        if recognized_count:
            status='reconhecido'
            reason=(f'{recognized_count} condensadora(s) associada(s) a '
                    f'{sum(evaporator_allocation.values())} evaporadora(s) disponíveis; '
                    'composições reconhecidas foram alocadas primeiro e excedentes rateados entre os sistemas.')
        elif invalid_group_ids:
            status='quantidade_invalida'
            reason='Condensadora presente, mas não há evaporadoras elegíveis com unidade/quantidade válida.'
        else:
            status='incompleto'
            reason='Condensadora Multi-Split sem evaporadora livre no mesmo documento e movimento.'

    missing_condensers={product_id:qty-condenser_allocation.get(product_id,0)
        for product_id,qty in condenser_available.items() if qty>condenser_allocation.get(product_id,0)}
    missing_evaporators={product_id:qty-evaporator_allocation.get(product_id,0)
        for product_id,qty in evaporator_available.items() if qty>evaporator_allocation.get(product_id,0)}
    candidate=dict(quantidade_candidata=candidate_count,quantidade_reconhecida=recognized_count,
        status=status,motivo=reason,faltantes_json=packed({
            'condensadoras_sem_evaporadora':missing_condensers,
            'evaporadoras_sem_condensadora':missing_evaporators,
            'rateio_por_condensadora':[
                dict(numero_sistema=system['numero_sistema'],condensadora_id=system['condensadora_id'],
                     evaporadoras=dict(system['evaporadoras'])) for system in systems
            ],
            'ids_quantidade_invalida':sorted(invalid_group_ids),
        }))
    demands=Counter()
    for product_id,qty in condenser_allocation.items():demands[product_id]+=qty*10000
    for product_id,qty in evaporator_allocation.items():demands[product_id]+=qty*10000
    return candidate,demands


def refresh_recognition(connection, *, catalog_id=None) -> dict:
    connection.execute('BEGIN IMMEDIATE')
    try:
        if catalog_id is None:
            active=connection.execute('SELECT catalogo_id FROM ctl_hvac_catalogo_ativo').fetchone()
            if not active:raise ValueError('Carregue o catálogo antes do reconhecimento')
            catalog_id=active[0]
        rows=[dict(r) for r in connection.execute('''SELECT v.*,p.escopo_hash FROM vw_itens_venda v
            JOIN ctl_release r ON r.release_id=v.releaseId
            JOIN ctl_particao p ON p.particao_id=r.particao_id
            ORDER BY v.releaseId,v.arquivoSha256,v.linhaOrigem''')]
        releases=[r[0] for r in connection.execute('SELECT release_id FROM ctl_particao_ativa ORDER BY release_id')]
        fingerprint=digest([releases,rows])
        existing=connection.execute('''SELECT processamento_id FROM ctl_hvac_processamento
            WHERE catalogo_id=? AND regras_version=? AND entrada_sha256=?''',(catalog_id,RULES_VERSION,fingerprint)).fetchone()
        if existing:
            run_id=existing[0]
        else:
            cursor=connection.execute('''INSERT INTO ctl_hvac_processamento(catalogo_id,regras_version,
                releases_json,entrada_sha256,processado_em,linhas_entrada,valor_entrada_centavos)
                VALUES(?,?,?,?,?,?,?)''',(catalog_id,RULES_VERSION,packed(releases),fingerprint,timestamp_now(),len(rows),sum(r['ValorCentavos'] for r in rows)))
            run_id=cursor.lastrowid
            requirements=defaultdict(Counter)
            for part in connection.execute('SELECT * FROM bridge_hvac_componente WHERE catalogo_id=?',(catalog_id,)):
                requirements[part['composicao_id']][part['produto_id']]+=part['quantidade_requerida']
            variable_rules=[]
            for rule in connection.execute('SELECT * FROM hvac_regra_composicao_variavel WHERE catalogo_id=?',(catalog_id,)):
                members=[dict(r) for r in connection.execute('''SELECT produto_id,papel FROM hvac_componente_individual
                    WHERE catalogo_id=? AND marca=? AND tipo=? AND papel IN (?,?) ORDER BY produto_id''',
                    (catalog_id,rule['marca'],rule['tipo'],rule['papel_ancora'],rule['papel_dependente']))]
                variable_rules.append((dict(rule),
                    {r['produto_id'] for r in members if r['papel']==rule['papel_ancora']},
                    {r['produto_id'] for r in members if r['papel']==rule['papel_dependente']}))
            known={r[0] for r in connection.execute('SELECT produto_id FROM dim_hvac_produto WHERE catalogo_id=?',(catalog_id,))}
            docs=defaultdict(list)
            for row in rows:
                key=(row['NF'],row['Protocolo'],row['Emissão'],row['escopo_hash'],_movement(row))
                docs[key].append(row)
            for key,document_rows in docs.items():
                invalid_products=_invalid_product_ids(document_rows)
                nf,protocol,emission,scope,movement=key
                doc_id=digest(key[:-1])
                candidates,demands=recognize_document(document_rows,requirements)
                for rule,anchors,dependents in variable_rules:
                    candidate,variable_demands=recognize_variable_document(
                        document_rows,demands,candidates,requirements,rule,anchors,dependents)
                    if candidate is not None:
                        candidates[rule['composicao_id']]=candidate
                        for product_id,quantity in variable_demands.items():
                            demands[product_id][rule['composicao_id']]+=quantity
                ambiguous_ids={pid for cid,c in candidates.items() if c['status']=='ambiguo' for pid in requirements[cid]}
                for cid,candidate in candidates.items():
                    _insert(connection,'fato_hvac_composicao_documento',dict(processamento_id=run_id,catalogo_id=catalog_id,
                        documento_id=doc_id,nf=nf,protocolo=protocol,emissao=emission,escopo_hash=scope,
                        movimento=movement,composicao_id=cid,**candidate))
                for row in document_rows:
                    pid=row['ID'];quantity=abs(row['QtdX10000']);allocations=[];left=quantity
                    if _valid_quantity(row) and pid not in invalid_products:
                        for cid in sorted(demands[pid]):
                            assigned=min(left,demands[pid][cid])
                            if assigned:
                                allocations.append((cid,assigned));demands[pid][cid]-=assigned;left-=assigned
                    assigned_total=quantity-left
                    status=('nao_mapeado_catalogo' if pid not in known else
                            'quantidade_invalida' if pid in invalid_products else
                            'ambiguo' if pid in ambiguous_ids else
                            'em_conjunto' if assigned_total==quantity else
                            'parcialmente_em_conjunto' if assigned_total else 'fora_conjuntos_reconhecidos')
                    identity=dict(processamento_id=run_id,release_id=row['releaseId'],arquivo_sha256=row['arquivoSha256'],linha_origem=row['linhaOrigem'])
                    _insert(connection,'fato_hvac_item_classificado',dict(**identity,catalogo_id=catalog_id,
                        documento_id=doc_id,produto_id=pid,movimento=movement,quantidade_x10000=quantity,
                        quantidade_em_conjuntos_x10000=assigned_total,quantidade_fora_conjuntos_x10000=left,
                        valor_centavos=row['ValorCentavos'],status=status))
                    for cid,assigned in allocations:
                        _insert(connection,'bridge_hvac_alocacao',dict(**identity,catalogo_id=catalog_id,composicao_id=cid,quantidade_x10000=assigned))
                if any(q for d in demands.values() for q in d.values()):
                    raise RuntimeError('Alocação não consumiu a demanda reconhecida')
            _verify_run(connection,run_id,len(rows),sum(r['ValorCentavos'] for r in rows))
        _activate_catalog(connection, catalog_id)
        connection.execute('INSERT INTO ctl_hvac_processamento_ativo VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET processamento_id=excluded.processamento_id',(run_id,))
        connection.execute('COMMIT')
    except Exception:
        connection.execute('ROLLBACK');raise
    return dict(processamento_id=run_id,idempotente=bool(existing),linhas=len(rows),
                status={r[0]:r[1] for r in connection.execute('SELECT status,COUNT(*) FROM fato_hvac_composicao_documento WHERE processamento_id=? GROUP BY status',(run_id,))})


def _verify_run(connection,run_id,expected_rows,expected_value):
    counts=connection.execute('SELECT COUNT(*),COALESCE(SUM(valor_centavos),0) FROM fato_hvac_item_classificado WHERE processamento_id=?',(run_id,)).fetchone()
    if tuple(counts)!=(expected_rows,expected_value):raise RuntimeError('Reconciliação de linhas/centavos HVAC falhou')
    bad=connection.execute('''SELECT COUNT(*) FROM fato_hvac_item_classificado f WHERE processamento_id=?
        AND quantidade_em_conjuntos_x10000 != COALESCE((SELECT SUM(a.quantidade_x10000)
        FROM bridge_hvac_alocacao a WHERE a.processamento_id=f.processamento_id AND a.release_id=f.release_id
        AND a.arquivo_sha256=f.arquivo_sha256 AND a.linha_origem=f.linha_origem),0)''',(run_id,)).fetchone()[0]
    if bad:raise RuntimeError('Reconciliação de alocação por linha falhou')
    wrong_source=connection.execute("""SELECT COUNT(*) FROM fato_hvac_item_classificado f
        JOIN fato_item_documento s ON s.releaseId=f.release_id AND s.arquivoSha256=f.arquivo_sha256
        AND s.linhaOrigem=f.linha_origem WHERE f.processamento_id=? AND
        (f.valor_centavos!=s.ValorCentavos OR f.quantidade_x10000!=ABS(s.QtdX10000) OR f.produto_id!=s.ID)""",(run_id,)).fetchone()[0]
    if wrong_source:raise RuntimeError('Linhas HVAC divergiram das linhas de origem')
    wrong_demand=connection.execute("""WITH requeridos AS (
        SELECT catalogo_id,composicao_id,produto_id,SUM(quantidade_requerida) q
        FROM bridge_hvac_componente GROUP BY catalogo_id,composicao_id,produto_id
    ), alocados AS (
        SELECT a.processamento_id,i.documento_id,i.movimento,a.composicao_id,i.produto_id,
        SUM(a.quantidade_x10000) q FROM bridge_hvac_alocacao a
        JOIN fato_hvac_item_classificado i USING(processamento_id,release_id,arquivo_sha256,linha_origem)
        WHERE a.processamento_id=? GROUP BY a.processamento_id,i.documento_id,i.movimento,a.composicao_id,i.produto_id
    ) SELECT COUNT(*) FROM fato_hvac_composicao_documento f
    JOIN requeridos r USING(catalogo_id,composicao_id)
    LEFT JOIN alocados a USING(processamento_id,documento_id,movimento,composicao_id,produto_id)
    WHERE f.processamento_id=? AND COALESCE(a.q,0)!=f.quantidade_reconhecida*r.q*10000""",(run_id,run_id)).fetchone()[0]
    if wrong_demand:raise RuntimeError('Alocação divergiu da composição reconhecida')

    wrong_variable=connection.execute('''WITH alocados AS (
        SELECT a.processamento_id,i.documento_id,i.movimento,a.composicao_id,
        SUM(CASE WHEN p.papel=r.papel_ancora THEN a.quantidade_x10000 ELSE 0 END) ancoras,
        SUM(CASE WHEN p.papel=r.papel_dependente THEN a.quantidade_x10000 ELSE 0 END) dependentes
        FROM bridge_hvac_alocacao a
        JOIN fato_hvac_item_classificado i USING(processamento_id,release_id,arquivo_sha256,linha_origem)
        JOIN hvac_regra_composicao_variavel r USING(catalogo_id,composicao_id)
        JOIN dim_hvac_produto p ON p.catalogo_id=a.catalogo_id AND p.produto_id=i.produto_id
        WHERE a.processamento_id=?
        GROUP BY a.processamento_id,i.documento_id,i.movimento,a.composicao_id
    ) SELECT COUNT(*) FROM fato_hvac_composicao_documento f
    JOIN hvac_regra_composicao_variavel r USING(catalogo_id,composicao_id)
    LEFT JOIN alocados a USING(processamento_id,documento_id,movimento,composicao_id)
    WHERE f.processamento_id=? AND (
      COALESCE(a.ancoras,0)!=f.quantidade_reconhecida*10000 OR
      COALESCE(a.dependentes,0)<f.quantidade_reconhecida*r.minimo_dependentes*10000
    )''',(run_id,run_id)).fetchone()[0]
    if wrong_variable:raise RuntimeError('Alocação Multi-Split divergiu da regra variável')

    if connection.execute('PRAGMA foreign_key_check').fetchone():raise RuntimeError('Violação de chave estrangeira HVAC')


def verify_hvac(connection) -> dict:
    statuses=[dict(r) for r in connection.execute('SELECT * FROM vw_hvac_status')]
    if not statuses:return dict(ok=False,motivo='Catálogo ainda não carregado')
    status=statuses[0]
    if not status['atualizado']:return dict(ok=False,motivo='Catálogo ou releases mudaram; execute hvac-refresh',**status)
    totals=connection.execute('SELECT COUNT(*),COALESCE(SUM(ValorCentavos),0) FROM vw_itens_venda').fetchone()
    _verify_run(connection,status['processamento_id'],*totals)
    return dict(ok=True,**status,linhas=totals[0],valor_centavos=totals[1],
        conjuntos={r[0]:dict(vendidos=r[1],devolvidos=r[2]) for r in connection.execute('''SELECT status,
        SUM(conjuntos_vendidos),SUM(conjuntos_devolvidos) FROM vw_hvac_conjuntos_documento GROUP BY status''')})


def export_catalog(connection, output: Path) -> list[str]:
    """Somente catálogo: nada de linhas de vendas/devoluções no CSV."""
    output.mkdir(parents=True,exist_ok=True)
    outputs=[]
    queries={
        'catalogo_composicoes.csv':'SELECT * FROM vw_hvac_catalogo ORDER BY marca,tipo,btu,nome,composicao_id',
        'catalogo_componentes.csv':'SELECT * FROM vw_hvac_componentes ORDER BY marca,composicao_id,componente_ordem',
        'catalogo_produtos_erp.csv':'SELECT * FROM vw_hvac_produtos_cadastro ORDER BY marca,papel,produto_id',
        'catalogo_pendencias.csv':'SELECT * FROM vw_hvac_pendencias ORDER BY linha_fonte',
        'catalogo_componentes_individuais.csv':'''SELECT i.* FROM hvac_componente_individual i
             JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id) ORDER BY produto_id''',
    }
    for filename,query in queries.items():
        path=output/filename;temp=path.with_suffix('.tmp')
        cursor=connection.execute(query)
        with temp.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f,delimiter=';');writer.writerow([c[0] for c in cursor.description]);writer.writerows(cursor)
        temp.replace(path);outputs.append(str(path))
    return outputs


def initialize_hvac_database(database: Path, project_root: Path):
    initialize_database(database,project_root)
    connection=connect_db(database)
    try:
        connection.execute('BEGIN IMMEDIATE')
        sql_dir = project_root / 'sql'
        _execute_sql_script(connection,(sql_dir/'hvac_schema.sql').read_text(encoding='utf-8'))
        columns = {column[1] for column in connection.execute('PRAGMA table_info(bridge_hvac_componente)')}
        if 'modelo_original' not in columns:
            connection.execute('ALTER TABLE bridge_hvac_componente ADD COLUMN modelo_original TEXT')
        _execute_sql_script(connection,(sql_dir/'hvac_views.sql').read_text(encoding='utf-8'))
        connection.execute('COMMIT')
    except Exception:
        connection.execute('ROLLBACK');raise
    finally:connection.close()


def load_hvac(project_root: Path, source: Path | None=None) -> dict:
    database=project_root/'data'/'warehouse'/'analytics.sqlite'
    initialize_hvac_database(database,project_root)
    connection=connect_db(database)
    try:
        catalog=load_catalog(connection,source or project_root/'composicaoProdutosHVAC.md',activate=False)
        recognition=refresh_recognition(connection,catalog_id=catalog['catalogo_id'])
        verification=verify_hvac(connection)
        exports=export_catalog(connection,project_root/'data'/'warehouse'/'hvac')
        return dict(catalogo=catalog,reconhecimento=recognition,verificacao=verification,planilhas=exports)
    finally:connection.close()
