import requests
import re
import json
import math
import os
import sys
import unicodedata
from datetime import datetime, timedelta

import supermercados

try:
    from dotenv import load_dotenv
    load_dotenv()
    load_dotenv(".env.local")
except ImportError:
    pass

# ─── Configuração ─────────────────────────────────────────────────────────────
# Aceita até quatro contas SerpAPI (250 chamadas grátis cada = 1000/mês). Quando
# uma esgota a cota, o scraper passa automaticamente para a próxima na ordem.
SERP_API_KEYS = [k for k in (os.getenv("SERPAPI_KEY", ""),
                             os.getenv("SERPAPI_KEY_2", ""),
                             os.getenv("SERPAPI_KEY_3", ""),
                             os.getenv("SERPAPI_KEY_4", "")) if k]
_serp_idx     = 0
SUPABASE_URL  = os.getenv("SUPABASE_URL", "https://yhgdlmmtiyvdgeoxavzn.supabase.co")
SUPABASE_KEY  = os.getenv("SUPABASE_KEY", "")
# Artefatos de runtime ficam junto do script (pipeline/), independente do CWD.
_DIR          = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE    = os.path.join(_DIR, "cache_serpapi.json")
SNAPSHOT_FILE = os.path.join(_DIR, "snapshot_pf.json")

SUPA_HEADERS = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}

# ─── Regras anti-inflação de preço ───────────────────────────────────────────
# Palavras que indicam produto premium/atípico → descarta o resultado.
# "ração/rações" é global: nenhum título de alimento humano usa a palavra, e ela
# aparecia como ração de peixe carnívoro nos pescados (pirarucu, 3 de 4 ofertas
# da coleta de 07/09) e como ração/núcleo suíno nos miúdos.
PALAVRAS_NAO_GLOBAIS = ["gourmet", "premium", "luxo", "importado", "seleção especial",
                        "cesta", "kit presente", "trufado",
                        "ração", "racao", "rações", "racoes"]
# Radicais que também descartam o resultado, casando qualquer flexão e ignorando
# acento: "orgânico/Orgânica/orgânicos", "artesanal/artesanais". Palavra exata
# não serve aqui — na coleta de 17/08 as 72 ofertas orgânicas/artesanais
# apareciam em 6 grafias diferentes.
RADICAIS_NAO_GLOBAIS = ["organic", "artesan"]
# Fração descartada em cada ponta da distribuição de preço normalizado do
# ingrediente (decil inferior e superior). n < 10 → não corta nada.
FRACAO_DECIL = 0.10
# Descarta preços muito fora da mediana do lote (pega erro de vírgula: 40 → 40000).
LIMITE_RAZAO_MEDIANA = 4.0   # mantém só preços entre mediana/4 e mediana*4
# Quantas ofertas da busca processar. O crédito da SerpAPI é cobrado por CHAMADA,
# não por resultado — cortar a lista não economiza nada, só joga fora oferta já
# paga. Com o corte antigo (15), 89 dos 123 ingredientes da coleta de 10/08
# pararam exatamente em 15 ofertas, ou seja o limite era do código, não do Google.
MAX_OFERTAS = int(os.getenv("MAX_OFERTAS", "60"))
# Localidade da busca. Com location="Brazil" o Google Shopping deixou de
# devolver as listagens de supermercado em algum ponto entre 14 e 21/09/2026: a
# participação de marketplace nas observações subiu de 17% (31/08) para 31%
# (21/09) e o arroz saiu de R$ 4,29/kg para R$ 13,85 sem o mercado ter mudado.
# Medido em 21/09 com a MESMA query ("arroz branco tipo 1"), 1 crédito por teste:
#   location="Brazil"           → 50% marketplace, n=13, R$ 19,90/kg
#   + google_domain só          → 50% marketplace, n=13, R$ 19,90/kg (não resolve)
#   location="Sao Paulo,..."    →  8% marketplace, n=26, R$  4,84/kg
#   location="Rio de Janeiro..."→  2% marketplace, n=25, R$  4,80/kg
#   location="Recife,..."       → 42% marketplace, n=12, R$ 26,32/kg (não resolve)
# As cinco coletas anteriores tinham o arroz entre R$ 4,20 e R$ 4,59, então a
# metrópole é que devolve o dado certo. Não é viés local: as lojas que voltam são
# Angeloni (SC), Zaffari (RS), GBarbosa (NE), Nordestão (RN), Koch (SC) e
# Zona Sul (RJ) — o parâmetro destrava a vertical de supermercado, não a cidade.
# SP e Rio dão a mesma lista e diferem 0,8%; Recife não tem essa cobertura.
# google_domain acompanha porque foi assim que o teste passou: location sozinho
# não chegou a ser medido, e trocar por não-testado não vale o crédito.
LOCATION = "Sao Paulo,State of Sao Paulo,Brazil"
# Timeout de cada chamada à SerpAPI. 30s cortava respostas que chegariam.
TIMEOUT_SERP = 60
# Amostra mínima da coleta anterior para ela poder servir de teto no anti-alta.
AMOSTRA_MIN_REF = 4
# Quanto acima da mediana da coleta anterior a oferta ainda é aceita. Era 1.5 e
# travava o índice: no backtest das coletas 41–45 (com o multipack já corrigido)
# a mediana do catálogo não saía de R$ 29,90 em cinco semanas, porque o teto da
# semana anterior virava o teto da seguinte. Com 2.0 o ruído fica praticamente
# igual (ofertas com variação >20%: 14,7% contra 13,7%; reversões 6,1% contra
# 5,6%), corta 42% menos oferta (2.251 contra 3.892) e o nível volta a se mover.
# Desligar de vez não serve: sem teto nenhum o ruído dobra (23,2% e 10,6%).
TETO_ANTI_ALTA = 2.0
# ─── Faixa de embalagem aceita (g ou ml), por ingrediente ────────────────────
# O preço por quilo de um sachê de 10 g e o de um granel de 1 kg são negócios
# diferentes, e a mediana não deveria misturar os dois: quando o mix de
# embalagem da resposta muda, a série se mexe sem o mercado ter mexido. Medido
# na coleta 46 (terço de embalagem menor contra terço maior, mesmo ingrediente):
#   Pimenta do reino  sachê 10 g a R$ 299/kg  x  granel 1 kg a R$  77/kg  (3,9x)
#   Tucupi            500 ml   a R$  45/L     x  4 L      a R$  13/L     (3,5x)
#   Guariroba         200 g    a R$ 148/kg    x  1,16 kg  a R$  84/kg    (1,8x)
#   Louro             20 g     a R$ 125/kg    x  500 g    a R$  79/kg    (1,6x)
# Milho verde e Pimenta fresca tinham viés medido também, mas toda faixa que
# tentei neles AFASTOU a mediana da série (13,54 -> 18,76 contra 14,67 no milho;
# 42,00 -> 49,84 contra 41,00 na pimenta). Ficam de fora até haver critério
# melhor que o meu palpite sobre qual embalagem a casa compra.
# O critério da faixa é a embalagem que uma casa compra para fazer o prato, que
# é o que o índice mede — não a mais barata por quilo. Ingrediente fora deste
# dicionário não tem faixa: só entram os que têm distorção medida.
FAIXA_EMBALAGEM = {
    # tempero seco: sachê/pote pequeno, não granel de atacado
    "Pimenta do reino":   (20, 200),
    "Louro (folha)":      (5, 100),
    "Açafrão da terra":   (50, 500),
    # conserva e polpa
    "Guariroba":          (150, 700),
    "Tucupi":             (300, 2000),
    "Extrato de tomate":  (100, 500),
    # frios e queijos: peça/pedaço, não fatia de 130 g
    "Queijo prato":       (300, 1500),
    "Queijo mussarela":   (300, 1500),
    "Linguiça calabresa": (300, 1500),
    # salgadinho de pacote; 19/10/2026: só pacote de 500 g a 1 kg (decisão do
    # responsável: os menores não fazem sentido para restaurante). 10/11/2026:
    # só pacote de 900 g ou mais (o de 500 g sai a 25–42/kg contra 23–33 do
    # quilo); até 2 kg para o pacote grande de lanchonete
    "Batata palha":       (900, 2000),
    # 19/10/2026: pacote de 300 g da Banca do Ramon saía a 123/kg contra 68–80
    # do pacote de 1 kg (coletas 46, 48–50); galão de 10 kg também fora
    "Camarão seco":       (500, 1500),
    # 19/10/2026: pacote de 500 g de loja pequena a 73,50/kg (coletas 48–49)
    # contra 42–52 do quilo no atacarejo
    "Carne de sol":       (1000, 5000),
    # 19/10 e 27/10/2026: o histórico é calabresa defumada a quilo; pacote de
    # 400–500 g saía a 37–48/kg contra 18–27 do quilo (coleta 51)
    "Linguiça defumada":  (1000, 5000),
    # 03/11/2026: pote de 270–560 g é compra de casa (decisão do responsável);
    # restaurante compra o balde de 1,8 kg (Tenda: 23–53/kg contra 57–183 do pote)
    "Palmito":            (1500, 5000),
    # 03/11/2026: mesma regra; vidro de pequi fatiado de 140–600 g saía a 61–145/kg
    # contra 20–42 do pacote com caroço, fardo congelado (15 kg) e polpa em balde
    "Pequi":              (900, 15000),
    # revisão de 15/10/2026: a mediana pulava com o mix de embalagem da semana
    # (Mostarda 18 -> 181 com galão de 2,9 kg x Dijon de 215 g; Orégano com
    # sachê de 7 g). A faixa de 15/10 do Palmito (250–600 g) ficava aqui também e,
    # por ser a segunda chave igual do dicionário, apagava a de 03/11: o balde de
    # 1,8 kg era descartado e o Palmito saiu sem oferta na coleta 55 (23/11/2026).
    # 19/10/2026: embalagem de restaurante (bisnaga/pote de 700 g a 1 kg) com a
    # busca "mostarda amarela 1kg". Com a busca antiga a resposta mudava de mix
    # toda semana: sachê de 200 g a 15–45/kg, marca cara de 170–375 g a 40–85,
    # Hemmer de 700 g–1 kg a 24–30. Replay do 50 com esta faixa: 23,99 (n=11).
    "Mostarda":           (500, 1100),
    "Orégano":            (40, 250),
    "Colorau/Urucum":     (50, 500),
    "Cominho":            (30, 500),
    # 25/11/2026: a busca é a garrafa de 965 ml; lata de 350 ml, pet de 500–600 ml
    # e garrafinha de 700 ml de marca artesanal saem a outro nível por litro
    "Cachaça":            (900, 1000),
}
# Orçamento de tempo do bloco, em minutos (0 = sem limite, padrão local). Ao
# estourar, o scraper para no ingrediente atual, grava o snapshot com o que já
# coletou e sai com código 4 — o workflow salva no banco e abre outro bloco, que
# pega só os pendentes. Sem isso a coleta de 14/09 foi morta pelo timeout do
# runner aos 30 min e perdeu ~120 chamadas de SerpAPI já pagas.
DEADLINE_MIN = float(os.getenv("DEADLINE_MIN", "0"))
# Ofertas lidas direto do catálogo dos supermercados (pipeline/supermercados.py),
# somadas às da SerpAPI. DESLIGADO por padrão: medido em 15/10/2026 no catálogo
# inteiro, os filtros por ingrediente foram ajustados ao que o Google devolve e
# deixam passar o sortimento da loja — ração "Filhotes" no Filhote/Piraíba,
# creme dental no Hortelã, cachaça no Jambu, salsicha na Linguiça defumada —
# e a mediana do sortimento inteiro sobe de nível (Cachaça 70,02/L contra 14,76).
LOJAS_DIRETAS = os.getenv("LOJAS_DIRETAS") == "1"
# Exceção ao desligado: itens em que a loja direta passou pelo filtro no nível do
# histórico. Medido em 25/11/2026 (revisão da coleta 55) com as 9 lojas e o
# filtro desta versão, contra a mediana das coletas 45–54: Cachaça 18,06 x 18,48
# (n=29, 7 lojas; nessa semana o Google só trouxe loja dos EUA) e Patinho 59,69
# x 60,14 (n=19, 8 lojas; o Google trouxe n=4). No catálogo inteiro a loja
# direta fica em média 10–20% acima e erra produto em vários itens (ração no
# Filhote, 5x no Açafrão e no Siri), por isso só estes dois.
LOJAS_DIRETAS_ITENS = {"Cachaça", "Patinho bovino"}
# Itens em que a loja direta entra só como reforço, quando o Google deixa menos
# de MIN_SEM_REFORCO ofertas. Chegaram com 1–9 ofertas na coleta 60. Medido em
# 28/12/2026 nas coletas 52–60: somar as lojas toda semana subiria o nível mesmo
# com amostra boa (Flocão 7,00 -> 9,43 com n=19; Coentro 39,45 -> 44,85 com n=12).
# Linguiça defumada: com 'calabresa' obrigatória sobram ~4 do Google (coleta 60).
LOJAS_SE_FALTAR = {"Vinagre", "Pimenta do reino", "Flocão de milho (cuscuz)", "Coentro",
                   "Linguiça defumada"}
MIN_SEM_REFORCO = 5
# Pula a SerpAPI (zero crédito). Com LOJAS_DIRETAS=1 serve para completar um
# snapshot só com as lojas: SCRAPE_ONLY=... SCRAPE_MERGE=1.
SEM_SERPAPI = os.getenv("SEM_SERPAPI") == "1"
# Itens que a busca do Google nunca acha e que têm fonte fixa: buscar só gasta
# crédito. Carne de bode: "sem resultados" nas contas #2, #3 e #4 em 12/10/2026,
# três chamadas por semana para terminar sempre na fonte fixa.
SO_FONTE_FIXA = {"Carne de bode"}
# Códigos de saída lidos pelo laço de blocos do workflow.
SAI_NADA_PENDENTE = 3   # catálogo vazio: nada a coletar, nem snapshot escrito
SAI_BLOCO_PARCIAL = 4   # parou no orçamento; snapshot escrito, ainda falta item

# ─── Catálogo de ingredientes (vem da tabela 'ingredientes' do Supabase) ──────
# Cada ingrediente tem: id, nome, busca, unidade, peso_ref_g, palavras_ok, palavras_nao.
#   unidade:
#     'g' / 'ml'  → extrai peso/volume do título → R$/g (ou R$/ml)
#     'unidade'   → ovo: extrai nº de unidades, divide por peso_ref_g → R$/g
#     'maco'      → folhas/verduras por maço: divide por peso_ref_g → R$/g
# A normalização sempre resulta em R$/g (ml tratado como ≈g) para o custo por
# prato = preço × quantidade da receita.
def _ids_coletados_recentes(dias=6):
    """ingrediente_ids com coleta bem-sucedida (qtd_resultados>0) em algum
    snapshot dos últimos `dias` dias. Usado para pular a reraspagem: um rerun
    pega só o que faltou (manuais/não-encontrados). Desligado por FORCE_RESCRAPE=1."""
    corte = (datetime.now() - timedelta(days=dias)).strftime("%Y-%m-%d")
    r = requests.get(f"{SUPABASE_URL}/rest/v1/snapshots?select=id&data=gte.{corte}",
                     headers=SUPA_HEADERS, timeout=30)
    r.raise_for_status()
    ids = [s["id"] for s in r.json()]
    if not ids:
        return set()
    ids_csv = ",".join(str(i) for i in ids)
    r = requests.get(f"{SUPABASE_URL}/rest/v1/precos"
                     f"?select=ingrediente_id&snapshot_id=in.({ids_csv})&qtd_resultados=gt.0",
                     headers=SUPA_HEADERS, timeout=30)
    r.raise_for_status()
    return {p["ingrediente_id"] for p in r.json() if p["ingrediente_id"] is not None}


def medianas_coleta_anterior(janela=5):
    """Referência do filtro anti-alta: para cada ingrediente, a MAIOR mediana
    entre as últimas `janela` coletas que tiveram amostra suficiente.

    Era só a coleta imediatamente anterior, e isso fazia um defeito de uma semana
    virar teto da seguinte. Em 14/09 o Queijo prato saiu a R$ 10,79 num item cujas
    quatro coletas anteriores ficaram entre R$ 59,30 e R$ 62,96; esse 10,79 imporia
    teto de R$ 21,58 e cortaria todas as ofertas reais de queijo. Treze ingredientes
    estavam nessa situação em 21/09.

    O máximo, e não a mediana das medianas, porque o teto só corta POR CIMA: usar o
    maior valor recente erra para o lado de deixar passar, e quem barra produto
    errado é o filtro de produto. A mediana das medianas consertaria o Queijo prato
    e quebraria a Pimenta do reino, cujo valor certo (R$ 299) é justamente o mais
    recente, contra R$ 59,98 de mediana das quatro anteriores.

    Devolve (maior, menor, qtd) em R$/g. São dois valores porque teto e piso
    precisam de âncoras opostas: o teto sai do MAIOR (errar deixando passar) e o
    piso sai do MENOR (idem). Ancorar os dois no máximo, como fiz na primeira
    versão, transformava o piso no filtro mais agressivo do pipeline — cortava
    Repolho a R$ 2,69 e Limão a R$ 6,66, que são preços certos de supermercado.
    """
    hoje = datetime.now().strftime("%Y-%m-%d")
    # data<hoje de propósito: em coleta por blocos o snapshot mais recente é o
    # de hoje (gravado pelo bloco anterior), e ele não pode ser teto de si mesmo.
    r = requests.get(f"{SUPABASE_URL}/rest/v1/snapshots?select=id&data=lt.{hoje}"
                     f"&order=data.desc&limit={janela}",
                     headers=SUPA_HEADERS, timeout=30)
    r.raise_for_status()
    snaps = r.json()
    if not snaps:
        return {}
    ids = ",".join(str(s["id"]) for s in snaps)
    r = requests.get(f"{SUPABASE_URL}/rest/v1/precos"
                     f"?select=ingrediente_id,mediana_normalizada,qtd_resultados"
                     f"&snapshot_id=in.({ids})",
                     headers=SUPA_HEADERS, timeout=30)
    r.raise_for_status()
    faixa = {}
    for p in r.json():
        iid, med = p["ingrediente_id"], p["mediana_normalizada"]
        qtd = p.get("qtd_resultados") or 0
        if iid is None or med in (None, 0) or qtd < AMOSTRA_MIN_REF:
            continue
        med = float(med)
        if iid not in faixa:
            faixa[iid] = (med, med, qtd)
        else:
            maior, menor, q = faixa[iid]
            faixa[iid] = (max(maior, med), min(menor, med), max(q, qtd))
    return faixa


def carregar_catalogo():
    # ignora só itens de preço fixo (custo_fixo). Itens com preço manual TAMBÉM
    # são raspados: precisamos do preço online para o blend manual×online.
    url = (f"{SUPABASE_URL}/rest/v1/ingredientes"
           "?select=id,nome,busca,unidade,peso_ref_g,palavras_ok,palavras_nao"
           "&ativo=eq.true&unidade=neq.fixo&order=id")
    resp = requests.get(url, headers=SUPA_HEADERS, timeout=30)
    resp.raise_for_status()
    cat = resp.json()
    # scrape direcionado: SCRAPE_ONLY="Nome 1,Nome 2" raspa só esses (economiza API)
    apenas = [n.strip() for n in os.getenv("SCRAPE_ONLY", "").split(",") if n.strip()]
    if apenas:
        cat = [i for i in cat if i["nome"] in apenas]
        faltando = set(apenas) - {i["nome"] for i in cat}
        if faltando:
            print(f"⚠️  SCRAPE_ONLY não encontrou no catálogo: {sorted(faltando)}")
    # pula itens já coletados com sucesso nos últimos 6 dias — assim um rerun pega
    # só o que faltou (manuais/não-encontrados). FORCE_RESCRAPE=1 força o full run.
    if os.getenv("FORCE_RESCRAPE") != "1":
        recentes = _ids_coletados_recentes(6)
        antes = len(cat)
        cat = [i for i in cat if i["id"] not in recentes]
        if antes != len(cat):
            print(f"⏭️  Pulando {antes - len(cat)} item(ns) com coleta nos últimos 6 dias "
                  f"(use FORCE_RESCRAPE=1 para raspar tudo)")
    for ing in cat:
        ing["palavras_ok"]  = [p for p in (ing.get("palavras_ok") or "").split("|") if p]
        ing["palavras_nao"] = [p for p in (ing.get("palavras_nao") or "").split("|") if p]
    return cat

# ─── Cache local ──────────────────────────────────────────────────────────────
def carregar_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def salvar_cache(cache):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)

def chave_cache(ingrediente):
    hoje = datetime.now().strftime("%Y-%m-%d")
    return f"{hoje}_{ingrediente['nome']}"

# ─── Extrator de peso/volume (R$/g e R$/ml) ──────────────────────────────────
# Unidades reconhecidas e seus fatores para g/ml (ordem importa: kg antes de g).
# 'gr', 'grs', 'gramas', 'kilo' e 'quilo' faltavam: "500GR" não casa com g\b
# porque o 'r' fecha a fronteira de palavra. Eram 33 descartes por
# "sem_quantidade_no_titulo" na coleta 46 — e justamente as ofertas certas da
# Goma de tapioca, do Camarão seco e do Colorau. Ordem importa: kg antes de g,
# 'gramas' antes de 'grs' antes de 'g'.
_UNIDADES_QTD = [
    (r'kg',      1000),
    (r'kilos?',  1000),
    (r'quilos?', 1000),
    (r'litros?', 1000),
    # "Leite Longa Vida Nestle Ninho 1lt": o l\b não fecha antes do 't', e o
    # leite de supermercado da coleta 47 saía como "sem quantidade no título"
    (r'lts?\b',  1000),
    (r'l\b',     1000),
    (r'ml\b',    1),
    (r'gramas?', 1),
    (r'grs?\b',  1),
    (r'g\b',     1),
]
# Título que anuncia o preço do quilo mesmo tendo outros pesos escritos:
# "Frango Inteiro Peso entre 1,5KG a 2,5KG Preço do kg".
_PRECO_POR_QUILO = re.compile(r'(?:pre[çc]o|valor)\s*(?:do|por|p/)\s*(?:kg|quilo)|r\$\s*/\s*kg')
# Conector de multipack: "2x500g", "2 × 500 ml", "kit 3 pacotes de 500 g",
# "6 garrafas de 900 ml". O total é n × quantidade — usar só a quantidade da
# embalagem subcontava o anúncio e inflava o preço normalizado (COL-002).
_MULTIPACK = r'(\d+)\s*(?:[x×]|(?:pacotes?|garrafas?|latas?|caixas?|potes?|unidades?)\s+de)\s*'
# Açougue e hortifruti cotam o quilo SEM escrever o número: "Matambre bovino kg",
# "Cebola Nacional Kg", "CARNE DE SIRI LIMPA R$ / KG", "Costela cordeiro kg".
# O preço do anúncio já é o preço do quilo. Sem esta regra o título não tinha
# quantidade e a oferta era descartada: 244 das 550 rejeições por
# "sem_quantidade_no_titulo" da coleta de 10/08 eram deste formato, e é o que
# zerava o Matambre bovino em todas as coletas desde que ele entrou no catálogo.
_UNIDADE_SOZINHA = re.compile(r'\b(?:kg|quilos?|kilos?|litros?)\b')
# Contagem do kit escrita LONGE da quantidade, que o _MULTIPACK não alcança:
# "Kit 6 Macarrão Espaguete Urbano 500g", "KIT 3 unid ... 500g", "Kit C/ 06 ...
# 500g", "Guariroba Em Conserva Kit Com 2 Unidades Peso Líquido 580g". Sem isto
# o preço do kit inteiro era dividido pelo peso de UMA unidade: 11 das 20
# ofertas aceitas do Macarrão na coleta 45 vieram de 2x a 6x infladas
# (R$ 99,80/kg num espaguete de R$ 16,63/kg) e foram excluídas na mão.
# O (?!\d) no lugar de \b é o que deixa "Kit 4x Macarrão ... 500g" ser lido: ali
# o dígito é colado no 'x' e a fronteira de palavra não fecha.
_KIT_ANTES = re.compile(r'\b(?:kit|leve|combo|pack)\s*(?:c/|com|de)?\s*(\d{1,2})(?![\d.,])')
# Número solto abrindo o título: "10 Macarrão ... Pacote 500g Cada",
# "2 Forma Queijo Muçarela ... 2,5 Kg". Não vale quando esse número JÁ é a
# quantidade ("8,5 Kg Carne Seca Salgada"), daí o lookahead de unidade.
_CONTAGEM_INICIO = re.compile(r'^\s*(\d{1,2})\s*x?\s+(?!kg|g\b|ml|l\b|kilos?|quilos?|litros?)[a-zà-ÿ]')
# Contagem DEPOIS da quantidade, só com marcador explícito de kit ou de "com N
# unidades": "Pão Francês Panetto 60g Com 4 unidades" (lido R$ 103,83/kg, é
# R$ 25,96), "Leite Integral Italac 1 l (Cx 12 un)", "Macarrão ... 500g Kit
# C/26", "Cachaça Pitú 965ml - C/ 4un" (coleta 47). Número solto depois da
# quantidade continua ignorado: em "Caldo Maggi Caixa 114g 12 Unidades" e
# "Caldo Maggi 114g C/12 Carne" os 114 g já são o total da caixa.
_KIT_DEPOIS = re.compile(r'\b(?:kit|pack|fardo|cx|caixa|embalagem|emb\.?)\s*(?:c/|com|de)?\s*(\d{1,2})(?![\d.,])'
                         r'|(?:\bcom|c/)\s*(\d{1,2})\s*(?:unidades?|unid|und|un)\b')

# Peso "aproximado" no título: o número é o peso do ITEM, não o da embalagem, e
# o preço anunciado costuma ser o do quilo. O mesmo texto significa o contrário
# conforme o produto, e o título não distingue:
#   "Frango Inteiro Resfriado 3kg (Peso Aproximado)"  R$ 11,99 -> lido 4,00/kg   (errado, é 11,99/kg)
#   "Beterraba Kg - Peso Aprox. Un 0,300 kg"          R$  6,29 -> lido 20,97/kg  (errado, é 6,29/kg)
#   "Abóbora Cabotian (Aprox. 2,5 Kg)"                R$ 11,59 -> lido 4,64/kg   (CERTO, é a abóbora inteira)
# Com duas leituras possíveis e nada no texto decidindo, a oferta sai — mesma
# regra do título com duas quantidades. São 304 ofertas em 19.325 (1,6%).
_PESO_APROXIMADO = re.compile(r'(?:aprox\.?|aproximad[oa]s?|~)', re.I)


def peso_de_peca(titulo):
    """Peso acima de 1,1 kg escrito como peso de UMA peça (sem kit, sem N x Q,
    sem "preço do kg"). Nesse título o preço pode ser da peça ou do quilo, e a
    mesma loja faz dos dois jeitos (Pão de Açúcar/Extra, coletas 41-49):
      "Filé Mignon Sem Cordão Bovino Resfriado 2,1kg" R$ 99,90 -> quilo
      "Frango Inteiro Swift 3,3kg"                    R$ 12,90 -> quilo
      "Laranja Pera Pra Valer 3kg"                    R$ 13,99 -> saco
      "Costela De Cordeiro Guidara Congelado 2kg"     R$ 109,99 -> peça
    Lido sempre como peça, o quilo do filé virava 47,57 e saía como outlier, e
    sobrava o corte premium. Devolve o peso em g ou None."""
    t = titulo.lower()
    if _PRECO_POR_QUILO.search(t) or re.search(_MULTIPACK + r'\d', t):
        return None
    qtd = extrair_quantidade(titulo)
    if not qtd or qtd <= 1100:
        return None
    m = re.search(r'(\d+[\.,]?\d*)\s*(?:kg|kilos?|quilos?|lts?\b|l\b|litros?)', t)
    if not m or _contagem_kit(t[:m.start()], t[m.end():]) > 1:
        return None
    return qtd


def quantidade_ambigua(titulo):
    """True quando o peso do título está marcado como aproximado e as duas
    leituras (preço do item x preço do quilo) dariam resultados diferentes.

    Perto de 1 kg as duas coincidem, então ali não há ambiguidade e a oferta
    fica: "Tomate Saladete (aprox 1kg)" dá R$/kg igual nos dois sentidos.
    """
    if not _PESO_APROXIMADO.search(titulo):
        return False
    qtd = extrair_quantidade(titulo)
    return bool(qtd) and not (900 <= qtd <= 1100)


def _contagem_kit(prefixo, sufixo=""):
    """Quantas unidades o título anuncia além da quantidade. No prefixo vale
    qualquer marcador de kit; no sufixo só os de _KIT_DEPOIS, porque em "Caldo
    Tablete Carne Maggi Caixa 114g 12 Unidades" os 114 g já são o total da
    caixa, e multiplicar por 12 quebraria as 6 ofertas de caldo da coleta 45."""
    m = _KIT_ANTES.search(prefixo) or _CONTAGEM_INICIO.search(prefixo)
    if m:
        n = int(m.group(1))
    else:
        m = _KIT_DEPOIS.search(sufixo)
        n = int(m.group(1) or m.group(2)) if m else 1
    return n if n > 1 else 1

def _quantidades_distintas(titulo_lower):
    """Todas as quantidades escritas no título, em gramas/ml. Mais de uma = o
    título não diz qual é a da embalagem."""
    vals = set()
    for unidade, multiplicador in _UNIDADES_QTD:
        for m in re.finditer(r'(\d+[\.,]?\d*)\s*' + unidade, titulo_lower):
            vals.add(round(float(m.group(1).replace(',', '.')) * multiplicador, 2))
    return vals


def extrair_quantidade(titulo):
    titulo_lower = titulo.lower()
    for unidade, multiplicador in _UNIDADES_QTD:
        m = re.search(_MULTIPACK + r'(\d+[\.,]?\d*)\s*' + unidade, titulo_lower)
        if m:
            # "N x Q" é estrutura explícita: o total é N*Q e não há ambiguidade,
            # mesmo que o título repita o total ("1Kg - 10 pacotes de 100g").
            n = int(m.group(1))
            valor = float(m.group(2).replace(',', '.'))
            return n * valor * multiplicador
    # Sem multipack, duas quantidades diferentes no título tornam a embalagem
    # indecidível: lista de tamanhos ("2 kg 1kg 500g 300g" no Colorau, que virou
    # R$ 7,25/kg por ler o primeiro) ou faixa de peso ("540g a 1,020Kg"). O
    # parser escolhia a primeira que casasse. Agora a oferta sai, salvo quando o
    # título diz que o preço é o do quilo.
    if len(_quantidades_distintas(titulo_lower)) > 1:
        return 1000.0 if _PRECO_POR_QUILO.search(titulo_lower) else None
    for unidade, multiplicador in _UNIDADES_QTD:
        m = re.search(r'(\d+[\.,]?\d*)\s*' + unidade, titulo_lower)
        if m:
            valor = float(m.group(1).replace(',', '.'))
            return valor * multiplicador * _contagem_kit(titulo_lower[:m.start()], titulo_lower[m.end():])
    # último recurso, só depois de falharem todos os padrões COM número
    if _UNIDADE_SOZINHA.search(titulo_lower):
        return 1000.0
    return None

# ─── Extrator de contagem (ovo: unidades; maço: maços) ───────────────────────
def extrair_contagem(titulo):
    """Quantas unidades/maços o anúncio contém. Ex: 'ovos 30 unidades' → 30,
    '2 dúzias' → 24, 'cheiro verde 2 maços' → 2. Sem contagem explícita, 1."""
    titulo_lower = titulo.lower()
    # multiplicador explícito por padrão — o teste por substring no regex nunca
    # casava ('dúzia' não é substring de 'd[úu]zias?') e '2 dúzias' virava 2 (COL-001)
    padroes = [
        (r'(\d+)\s*d[úu]zias?', 12),
        (r'(\d+)\s*unidades?', 1), (r'bandeja\s*com\s*(\d+)', 1), (r'caixa\s*com\s*(\d+)', 1),
        (r'(\d+)\s*ovos', 1), (r'c/\s*(\d+)', 1), (r'(\d+)\s*maços?', 1), (r'kit\s*(\d+)', 1),
    ]
    for padrao, mult in padroes:
        m = re.search(padrao, titulo_lower)
        if m:
            return int(m.group(1)) * mult
    return 1

# ─── Limpa preço ──────────────────────────────────────────────────────────────
# Preço em outra moeda: o Google Shopping, mesmo com location no Brasil, devolve
# loja de fora quando a busca tem pouca oferta nacional. Na coleta 55 (23/11/2026)
# a Cachaça veio só de lojas de bebida dos EUA (Total Wine, Norfolk Wine &
# Spirits) e o Pacu trouxe "Red PACU FISH - OWERE" a "R$25.50 (NGN 6,000)".
# limpar_preco tira o símbolo e lê o número como real; isto barra antes.
_MOEDA_ESTRANGEIRA = re.compile(
    r'[$€£¥₦]|\b(?:USD|EUR|GBP|NGN|ARS|CLP|MXN|COP|UYU|PYG|PEN|BOB|CAD|AUD|JPY|CNY)\b')


def moeda_estrangeira(preco_txt):
    """True se o texto do preço traz moeda que não é o real (tira o R$ e
    procura qualquer outro símbolo ou código de moeda)."""
    sem_real = re.sub(r'R\s*\$', ' ', str(preco_txt or ""))
    return bool(_MOEDA_ESTRANGEIRA.search(sem_real))


def resposta_estrangeira(dados):
    """True se mais da metade das ofertas da resposta vem com preço em outra moeda."""
    itens = ofertas_da_resposta(dados)
    fora = sum(1 for i in itens if moeda_estrangeira(i.get("price") or ""))
    return bool(itens) and fora * 2 > len(itens)


def limpar_preco(preco_txt):
    if not preco_txt:
        return None
    limpo = re.sub(r'[^\d,\.]', '', str(preco_txt))
    if not limpo:
        return None
    if ',' in limpo and '.' not in limpo:
        limpo = limpo.replace(',', '.')
    elif ',' in limpo and '.' in limpo:
        limpo = limpo.replace('.', '').replace(',', '.')
    try:
        return float(limpo)
    except ValueError:
        return None

# ─── Origem da oferta ────────────────────────────────────────────────────────
# Anúncio de marketplace é de terceiro, e é dele que vem quase todo produto
# errado: kit lido como unidade, semente, embalagem industrial, marca premium.
# Na coleta 47 o Leite fechava em R$ 11,03/L com kit de marketplace e em
# R$ 7,44 só com supermercado; o Arroz, 7,44 contra 5,83; o Feijão branco,
# 19,42 contra 14,90. Decisão do responsável em 28/09: SUPERMERCADO PRIMEIRO —
# o marketplace só entra quando, depois de todos os filtros, não sobra nenhuma
# oferta de supermercado (Camarão seco, Pimenta do reino e Pirarucu seco só
# existem lá). Nos queijos nem assim: só supermercado, decisão de 21/09.
LOJAS_MARKETPLACE = ("mercado livre", "mercadolivre", "shopee", "magalu",
                     "ebay", "aliexpress", "amazon", "americanas",
                     # Leite do 48: caixa com 12 a R$ 13,16/L em Casas Bahia e Pontofrio
                     "casas bahia", "pontofrio", "ponto frio")
# 19/10/2026: Carne de sol (marketplace a 73–170/kg contra 42–52 no atacarejo)
# e Tucupi (35–39/L contra 15/L na Bemol). Sem oferta de supermercado na
# semana, entra a fonte fixa (Mercantil e Bemol, API de catálogo).
# Mostarda idem (marketplace a 51–61/kg contra ~25 no supermercado; fonte fixa
# Prezunic, Hemmer 1 kg).
SO_SUPERMERCADO = {"Queijo prato", "Queijo mussarela", "Carne de sol", "Tucupi", "Mostarda"}

# Título sem peso lido como preço do quilo, se o preço couber na faixa (R$/kg).
# 17/11/2026: açougue anuncia "Carne de Sol Coxão Duro" a 55,99 sem escrever kg;
# na coleta 54 saíram 4 ofertas certas assim (Oba, Machado, Casa do Norte, Vitalia).
SEM_PESO_E_QUILO = {"Carne de sol": (30, 90)}
# Conserva vendida só por embalagem: o peso acima de 1,1 kg é sempre do balde, nunca
# preço do quilo. Sem isto o balde de palmito de 1,8 kg a R$ 35,90 caía na
# decisão peça x quilo (peso_de_peca) e, com o histórico em ~43/kg, era lido como
# 35,90/kg em vez de 19,94/kg (achado na revisão da coleta 55, 25/11/2026).
SO_EMBALAGEM = {"Palmito", "Pequi"}


def eh_marketplace(loja):
    l = (loja or "").lower()
    return any(m in l for m in LOJAS_MARKETPLACE)


# Lojas premium: nunca entram, nem quando não sobra outra oferta. Na coleta 53
# (09/11/2026) Mambo e Santa Luzia tinham 92 ofertas e puxavam o nível para
# cima; foram tiradas na revisão de 10/11 e o bloqueio vale daqui em diante.
# Nome EXATO da loja (sem caixa/espaço): "Santa Luzia" por substring pegaria
# supermercado comum de mesmo nome em outra cidade. Nomes conferidos pelo
# domínio do link no histórico (mambo.com.br, santaluzia.com.br).
LOJAS_PREMIUM = {"mambo", "mambo delivery", "mambo supermercados",
                 "santa luzia", "casa santa luzia"}


def eh_premium(loja):
    return (loja or "").strip().lower() in LOJAS_PREMIUM


# Loja que erra o produto num item sem o título denunciar. Flora Ervas vende
# mostarda em grão como "Mostarda Amarela (1 KG)": apagada à mão nas coletas 57,
# 58 e 60. Nome exato, como em LOJAS_PREMIUM.
LOJAS_FORA_DO_ITEM = {"Mostarda": {"flora ervas"}}

# Termo que o título precisa ter ALÉM de palavras_ok (que aceita qualquer uma).
# O histórico de Linguiça defumada é calabresa; paio, mignon, portuguesa e mista
# (35–52/kg contra 20–30) foram 42 ofertas apagadas à mão nas coletas 57 a 60.
TERMO_OBRIGATORIO = {"Linguiça defumada": "calabresa"}


# Atacadão no Google Shopping: em produto vendido a peso o título diz "Preço por
# quilo" mas o preço é o da peça (kg × peso médio da unidade). Conferido na API
# do site em 02/12/2026: bacon Seara 42,90/kg aparecia 12,87 (peça de 300 g),
# coxa e sobrecoxa 11,89/kg aparecia 9,51 (800 g), pernil 19,90/kg aparecia 29,85
# (1,5 kg). O peso não vem no título, então a oferta não tem conserto: sai.
def eh_peca_atacadao(loja, titulo):
    return ((loja or "").strip().lower() in ("atacadão", "atacadao")
            and re.search(r'\bquilo\b', (titulo or "").lower()) is not None)


# ─── Validação de produto ─────────────────────────────────────────────────────
def _casa_palavra(termo, texto):
    """Casamento por palavra inteira. Com substring pura, palavra_nao curta
    derrubava produto certo por coincidência de letras na coleta de 10/08:
    'kit' casava Kitano (a marca líder da Pimenta do reino, 3 ofertas),
    'pimenta' casava Pimentao, 'suco' casava 'Sucos Limão', 'sabor' casava
    Kisabor. Só o filtro de exclusão usa isto — palavras_ok segue por
    substring, que é o lado permissivo."""
    return re.search(rf'(?<![0-9a-zà-ÿ]){re.escape(termo.lower())}(?![0-9a-zà-ÿ])', texto) is not None


def _sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto)
                   if unicodedata.category(c) != "Mn")


def _casa_radical(radical, texto_sem_acento):
    """Palavra que COMEÇA com o radical, em texto já sem acento. Só a lista
    global usa isto — em palavras_nao por ingrediente o casamento por prefixo
    traria de volta o bug do 'kit' × Kitano."""
    return re.search(rf'(?<![0-9a-z]){radical}[a-z]*(?![0-9a-z])', texto_sem_acento) is not None


# O ingrediente aparece só DEPOIS de um conector: o produto é outra coisa que o
# leva. Coleta 49 (12/10/2026): "Nhoque com Rúcula", "Brisket com salada de
# rúcula", "PIMENTA COM RÚCULA", "Tekitos Queijo e Orégano", "Polpa Abacaxi com
# Hortelã", "Cachaça Jabuticaba & Jambu". palavras_nao por item nunca fecha essa
# lista; a posição da palavra fecha.
_CONECTOR = re.compile(r'\s(?:com|c/|sabor|&|e)\s')


def ingrediente_secundario(titulo_lower, palavras_ok):
    m = _CONECTOR.search(titulo_lower)
    if not m:
        return False
    posicoes = [titulo_lower.find(p.lower()) for p in palavras_ok if p.lower() in titulo_lower]
    return min(posicoes) > m.start()


def produto_valido(titulo, ingrediente):
    titulo_lower = titulo.lower()
    for palavra in PALAVRAS_NAO_GLOBAIS:
        if _casa_palavra(palavra, titulo_lower):
            return False, f"global '{palavra}'"
    titulo_simples = _sem_acento(titulo_lower)
    for radical in RADICAIS_NAO_GLOBAIS:
        if _casa_radical(radical, titulo_simples):
            return False, f"global '{radical}*'"
    if not any(p.lower() in titulo_lower for p in ingrediente["palavras_ok"]):
        return False, "produto fora do escopo"
    obrigatorio = TERMO_OBRIGATORIO.get(ingrediente.get("nome"))
    if obrigatorio and obrigatorio not in titulo_lower:
        return False, f"sem '{obrigatorio}'"
    if ingrediente_secundario(titulo_lower, ingrediente["palavras_ok"]):
        return False, "ingrediente secundário"
    for palavra in ingrediente["palavras_nao"]:
        if _casa_palavra(palavra, titulo_lower):
            return False, f"contém '{palavra}'"
    return True, "ok"

# ─── Filtro de sanidade vs mediana (pega erro de vírgula/decimal) ────────────
def filtrar_sanidade(precos):
    if len(precos) < 3:
        return precos
    m = mediana(precos)
    if not m:
        return precos
    return [p for p in precos if m / LIMITE_RAZAO_MEDIANA <= p <= m * LIMITE_RAZAO_MEDIANA]

# ─── Normalização → R$/g (ou R$/ml) + texto de exibição ──────────────────────
def normalizar(preco, titulo, ing):
    u = ing["unidade"]
    if u in ("g", "ml"):
        qtd = extrair_quantidade(titulo)
        if not qtd:
            return None
        norm  = preco / qtd                       # R$/g ou R$/ml
        label = "kg" if u == "g" else "L"
        exib  = f"R$ {norm * 1000:.2f}/{label}"
        return norm, exib, label
    # maço com peso escrito vale pelo peso: "RUCULA 150G" a R$ 19,99 era lido
    # como 1 maço de 100 g (R$ 199,90/kg); são R$ 133,27/kg (coleta 49). Peso
    # acima de 3 maços é outro produto: "MANJERICAO 1KG" a R$ 30 é erva seca a
    # granel, e "Solução Nutritiva Rúcula 1000 Litros" nem alimento é.
    if u == "maco":
        qtd = extrair_quantidade(titulo)
        if qtd:
            if qtd > 3 * (ing.get("peso_ref_g") or 0):
                return None
            norm = preco / qtd
            return norm, f"R$ {norm * 1000:.2f}/kg", "kg"
    # 'unidade' (ovo) ou 'maco' (folhas): preço por unidade/maço ÷ peso de ref.
    peso = ing.get("peso_ref_g")
    if not peso:
        return None
    cont       = extrair_contagem(titulo)
    preco_unit = preco / cont
    norm       = preco_unit / peso                # R$/g
    exib       = f"R$ {preco_unit:.2f}/un (≈R$ {norm * 1000:.2f}/kg)"
    return norm, exib, "kg"

# ─── Filtro de outliers (IQR) ─────────────────────────────────────────────────
def filtrar_outliers(precos):
    if len(precos) < 4:
        return precos
    p = sorted(precos)
    q1 = p[len(p) // 4]
    q3 = p[(len(p) * 3) // 4]
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return [x for x in precos if lo <= x <= hi]

# ─── Corte dos decis extremos ─────────────────────────────────────────────────
def cortar_decis(resultados, fracao=FRACAO_DECIL):
    """Descarta os `fracao` MAIORES preços normalizados do ingrediente.

    O corte era nas duas pontas e a ponta de baixo estava jogando fora o dado
    certo: na coleta 46 foram 155 ofertas cortadas, das quais 72 eram de
    supermercado e mais baratas que TODAS as aceitas — Arroz a R$ 3,29 no
    Angeloni (mediana ficou 4,84), Cachaça a R$ 22,41 (mediana 45,45), Camarão
    fresco a R$ 44,98 na Zona Sul (mediana 136,24). Quando o lote está tomado
    por kit de marketplace, a oferta de supermercado é a mais barata e o corte
    inferior a elimina por ser minoria, empurrando o índice para cima.

    A ponta de cima continua cortada: é lá que moram kit, embalagem pequena e
    linha premium. Quem protege a ponta de baixo agora é o piso do anti-alta,
    ancorado no histórico do próprio ingrediente, e não um quantil cego.

    Trabalha sobre os REGISTROS porque duas ofertas de preço idêntico precisam
    ser cortadas uma a uma. Retorna (mantidos, cortados)."""
    n = len(resultados)
    k = int(n * fracao)
    if k == 0:
        return resultados, []
    ordenados = sorted(resultados, key=lambda r: r["preco_normalizado"])
    return ordenados[:n - k], ordenados[n - k:]

# ─── Mediana ──────────────────────────────────────────────────────────────────
def mediana(valores):
    v = sorted([x for x in valores if x is not None])
    if not v:
        return None
    meio = len(v) // 2
    return v[meio] if len(v) % 2 != 0 else (v[meio - 1] + v[meio]) / 2

# ─── Busca via SerpAPI ────────────────────────────────────────────────────────
def chaves_com_saldo(chaves):
    """Tira da coleta as contas com saldo zero no mês. A consulta ao /account
    da SerpAPI não gasta crédito.

    A rotação começa sempre pela conta #1, então ela é a primeira a zerar e fica
    zerada até a renovação. Zerada, ela contava como "conta que não respondeu" e
    transformava todo "não encontrado" em falha de busca: a Carne de bode saiu do
    snapshot de 08/10 assim. Fora da lista, o vazio de todas as contas COM saldo
    volta a valer como fato de mercado. Conta cujo saldo não deu para ler
    (rede, chave inválida) fica: o 429/401 continua tratado na própria busca."""
    ativas = []
    for n, key in enumerate(chaves, 1):
        try:
            saldo = requests.get("https://serpapi.com/account", params={"api_key": key},
                                 timeout=30).json().get("total_searches_left")
        except (requests.RequestException, ValueError, AttributeError):
            saldo = None
        if saldo == 0:
            print(f"  ⏭️  conta #{n} sem saldo neste mês — fora desta coleta")
            continue
        print(f"  🔑 conta #{n}: {saldo if saldo is not None else 'saldo ilegível'} busca(s) disponível(is)")
        ativas.append(key)
    return ativas


def _buscar_serp(query):
    """Consulta a SerpAPI, alternando entre as contas quando a cota esgota.
    Retorna o JSON da resposta ou None em caso de falha em todas as chaves."""
    global _serp_idx
    if not SERP_API_KEYS:
        print("  ❌ Nenhuma SERPAPI_KEY configurada")
        return None
    vazio, indisponiveis, estrangeira = None, 0, None
    for _ in range(len(SERP_API_KEYS)):
        key = SERP_API_KEYS[_serp_idx]
        params = {
            "engine": "google_shopping", "q": query, "num": MAX_OFERTAS,
            "gl": "br", "hl": "pt", "location": LOCATION, "api_key": key,
            "google_domain": "google.com.br",
        }
        if estrangeira is not None:
            params["no_cache"] = "true"   # o cache devolveria a mesma resposta dos EUA
        # timeout de leitura da SerpAPI é intermitente e tirava o ingrediente do
        # snapshot na primeira falha (3 itens em 17/08). 60s + 1 retentativa na
        # MESMA conta: gasta no máximo 1 chamada extra por ingrediente afetado.
        resp = None
        for tentativa in (1, 2):
            try:
                resp = requests.get("https://serpapi.com/search", params=params, timeout=TIMEOUT_SERP)
                break
            except requests.RequestException as e:
                print(f"  ⏳ erro de rede ({tentativa}/2): {e}")
        if resp is None:
            # antes isto abortava a busca inteira na primeira conta com rede ruim.
            # Uma conta fora do ar não é resposta do Google: conta como
            # indisponível e a próxima ainda é tentada.
            print("  ❌ rede fora depois de 2 tentativas nesta conta")
            indisponiveis += 1
            _serp_idx = (_serp_idx + 1) % len(SERP_API_KEYS)
            continue
        try:
            dados = resp.json()
        except ValueError:
            dados = {}
        erro = dados.get("error", "")
        if resp.status_code == 200 and not erro:
            # Em 01/12 a SerpAPI ignorou a location em 9 buscas e devolveu só lojas
            # dos EUA/Portugal (preço em US$): Alface, Farinha de trigo, Queijo
            # coalho, Mussarela e as linguiças fecharam com n=0. Refaz UMA vez em
            # outra conta, sem cache; se vier igual, segue com ela (o filtro de
            # moeda descarta e o item fica como hoje).
            if estrangeira is None and resposta_estrangeira(dados) and len(SERP_API_KEYS) > 1:
                estrangeira = dados
                print(f"  ↻ resposta em moeda estrangeira na conta #{_serp_idx + 1}; "
                      f"re-tentando na próxima sem cache")
                _serp_idx = (_serp_idx + 1) % len(SERP_API_KEYS)
                continue
            return dados
        # "Google hasn't returned any results" é intermitente no Google Shopping:
        # re-tentar a mesma busca em outra conta resgata a maioria (na coleta de
        # 01/07 o retry zerou os não-encontrados; em 09/07, sem retry, foram 22).
        if "returned any results" in erro:
            vazio = dados
            print(f"  ↻ sem resultados na conta #{_serp_idx + 1}; re-tentando na próxima")
            _serp_idx = (_serp_idx + 1) % len(SERP_API_KEYS)
            continue
        # 401/429 ou erro de cota → tenta a próxima conta
        print(f"  ⚠️  chave #{_serp_idx + 1} falhou ({resp.status_code} {erro}); tentando próxima")
        indisponiveis += 1
        _serp_idx = (_serp_idx + 1) % len(SERP_API_KEYS)
    # "sem resultados" só vale como fato de mercado se TODAS as contas chegaram a
    # responder. Em 14/09 a conta #1 estava esgotada (429) o run inteiro e o
    # vazio das outras três virou qtd_resultados=0 em 6 ingredientes que na
    # semana anterior tinham trazido de 27 a 40 ofertas — Carne ovina, Feijão de
    # corda, Goma de tapioca, Palmito, Pescada e Traíra saíram do índice como se
    # tivessem sumido do mercado. Com chave esgotada ou rede fora no meio, isto
    # é falha de busca: o ingrediente fica fora do snapshot e o recálculo mantém
    # o preço anterior por carry-forward.
    if estrangeira is not None:
        return estrangeira
    if vazio is not None and indisponiveis == 0:
        return vazio   # todas as contas responderam e todas vieram vazias
    if vazio is not None:
        print(f"  ❌ vazio em {len(SERP_API_KEYS) - indisponiveis} conta(s), mas "
              f"{indisponiveis} indisponível(is) — falha de busca, não 'não encontrado'")
        return None
    print("  ❌ Todas as chaves SerpAPI falharam/esgotaram")
    return None


def _registrar_descarte(saida, ingrediente, titulo, loja, link, preco_bruto, preco_normalizado, motivo):
    """Evidência de descarte (Fase 2, docs/021): oferta rejeitada vira registro
    com motivo no snapshot, em vez de sumir num print."""
    if saida is None:
        return
    saida.append({
        "ingrediente_id":    ingrediente["id"],
        "ingrediente":       ingrediente["nome"],
        "titulo":            titulo,
        "loja":              loja,
        "link":              link,
        "preco_bruto":       preco_bruto,
        "preco_normalizado": preco_normalizado,
        "motivo":            motivo,
    })


def filtrar_ofertas(ingrediente, itens, medianas_ant=None, descartados_out=None):
    """Aplica TODOS os filtros a uma lista de ofertas cruas e devolve as aceitas.

    Pura de propósito: não faz rede nem lê cache. A coleta chama com o que a
    SerpAPI devolveu; o replay (scripts/replay_coleta.py) chama com as ofertas
    já gravadas em price_observations. Se o filtro morasse dentro da busca, o
    replay estaria testando um código diferente do que roda na produção.

    Cada item é um dict no formato da SerpAPI: title, price, source, link.

    Supermercado primeiro: roda sem marketplace e só refaz com ele se não sobrou
    nenhuma oferta (ver LOJAS_MARKETPLACE). Os descartes registrados são os da
    passada que valeu.
    """
    descartes = []
    resultados = _filtrar(ingrediente, itens, medianas_ant, descartes, aceita_marketplace=False)
    if (not resultados and ingrediente["nome"] not in SO_SUPERMERCADO
            and any(eh_marketplace(i.get("source")) for i in itens)):
        print("  ↩️  nenhuma oferta de supermercado sobrou — refazendo com marketplace")
        descartes = []
        resultados = _filtrar(ingrediente, itens, medianas_ant, descartes, aceita_marketplace=True)
    if descartados_out is not None:
        descartados_out.extend(descartes)
    return resultados


def _filtrar(ingrediente, itens, medianas_ant, descartados_out, aceita_marketplace):
    resultados, rejeitados, motivos, pecas = [], 0, [], []
    # Mesma loja, mesmo título: conta uma vez (fica a primeira). ofertas_da_resposta
    # compara o texto cru do preço e deixou passar 8 linhas repetidas na coleta
    # 53 (laranja Oba 2x2, fubá redestore 3x, azeite bigbox 2x); antes, o
    # Londripeixe meia banda entrou até 5x no Tambaqui (47–49). Até 23/11/2026 a
    # chave incluía o preço, e o mesmo "Tambaqui Meia Banda kg" do Londripeixe
    # entrava 4x a 51,09–51,79 (coletas 53, 54 e 55, apagadas à mão toda semana).
    vistos = set()
    for item in itens:
        titulo    = item.get("title", "")
        preco_txt = item.get("price", "")
        loja      = item.get("source", "N/A")
        link      = item.get("product_link") or item.get("link") or item.get("url") or ""
        if not link:
            import urllib.parse
            qs = urllib.parse.urlencode({"q": ingrediente["busca"], "tbm": "shop"})
            link = f"https://www.google.com/search?{qs}"

        chave = ((loja or "").strip().lower(), (titulo or "").strip().lower())
        if chave in vistos:
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "oferta_repetida")
            continue
        vistos.add(chave)
        if moeda_estrangeira(preco_txt):
            rejeitados += 1
            motivos.append((titulo, f"preço em moeda estrangeira ({preco_txt})"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                None, None, "moeda_estrangeira")
            continue
        if eh_peca_atacadao(loja, titulo):
            rejeitados += 1
            motivos.append((titulo, "Atacadão: preço da peça, não do quilo"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "preco_da_peca_atacadao")
            continue
        if eh_premium(loja):
            rejeitados += 1
            motivos.append((titulo, f"loja premium ({loja})"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "loja_premium")
            continue
        if (loja or "").strip().lower() in LOJAS_FORA_DO_ITEM.get(ingrediente["nome"], ()):
            rejeitados += 1
            motivos.append((titulo, f"loja fora do item ({loja})"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "loja_fora_do_item")
            continue
        if not aceita_marketplace and eh_marketplace(loja):
            rejeitados += 1
            motivos.append((titulo, f"loja de marketplace ({loja})"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "loja_marketplace")
            continue
        valido, motivo = produto_valido(titulo, ingrediente)
        if not valido:
            rejeitados += 1
            motivos.append((titulo, motivo))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, f"produto_invalido: {motivo}")
            continue
        if ingrediente["unidade"] in ("g", "ml") and quantidade_ambigua(titulo):
            rejeitados += 1
            motivos.append((titulo, "peso aproximado: item ou quilo, o título não diz"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                limpar_preco(preco_txt), None, "peso_aproximado_ambiguo")
            continue
        faixa = FAIXA_EMBALAGEM.get(ingrediente["nome"])
        if faixa and ingrediente["unidade"] in ("g", "ml"):
            qtd_emb = extrair_quantidade(titulo)
            if qtd_emb and not (faixa[0] <= qtd_emb <= faixa[1]):
                rejeitados += 1
                motivos.append((titulo, f"embalagem de {qtd_emb:.0f} fora da faixa {faixa}"))
                _registrar_descarte(descartados_out, ingrediente, titulo, loja, link,
                                    limpar_preco(preco_txt), None,
                                    f"embalagem_fora_da_faixa: {qtd_emb:.0f} nao esta em {faixa[0]}-{faixa[1]}")
                continue
        preco = limpar_preco(preco_txt)
        if not preco:
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link, None, None, "preco_ilegivel")
            continue
        norm = normalizar(preco, titulo, ingrediente)
        faixa_kg = SEM_PESO_E_QUILO.get(ingrediente["nome"])
        if not norm and faixa_kg and faixa_kg[0] <= preco <= faixa_kg[1]:
            norm = (preco / 1000, f"R$ {preco:.2f}/kg", "kg")
        if not norm:
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link, preco, None, "sem_quantidade_no_titulo")
            continue
        preco_norm, exibicao, _label = norm
        if (ingrediente["unidade"] in ("g", "ml") and ingrediente["nome"] not in SO_EMBALAGEM
                and peso_de_peca(titulo)):
            pecas.append((titulo, preco, loja, link, preco_norm, _label))
            continue

        resultados.append({
            "ingrediente_id":    ingrediente["id"],
            "ingrediente":       ingrediente["nome"],
            "titulo":            titulo,
            "preco_bruto":       preco,
            "preco_normalizado": preco_norm,
            "exibicao":          exibicao,
            "loja":              loja,
            "link":              link,
        })

    # Peça com peso: leitura (peça ou quilo) mais perto do nível do item nas
    # coletas anteriores (média geométrica da maior e da menor mediana recente).
    # O histórico só escolhe entre as duas leituras, não corta: para errar,
    # teria de estar fora por mais que a raiz do peso. Testado em 15/10 com a
    # mediana da PRÓPRIA resposta como referência principal e descartado: com
    # corte premium na resposta, a peça de boutique virava preço do quilo. Ela
    # fica só para item sem histórico (Tambaqui do 41: sem ela, saía o peixe
    # inteiro e sobravam meia banda e costela). Sem nenhuma referência, sai.
    ref = (medianas_ant or {}).get(ingrediente["id"])
    if ref and ref[2] >= AMOSTRA_MIN_REF:
        nivel = math.sqrt(ref[0] * ref[1])
    else:
        nivel = mediana([r["preco_normalizado"] for r in resultados])
    for titulo, preco, loja, link, por_peca, label in pecas:
        if not nivel:
            rejeitados += 1
            motivos.append((titulo, "peso de peça sem referência para decidir peça x quilo"))
            _registrar_descarte(descartados_out, ingrediente, titulo, loja, link, preco, None,
                                "peso_da_peca_sem_referencia")
            continue
        por_quilo = preco / 1000
        norm = por_quilo if abs(math.log(por_quilo / nivel)) < abs(math.log(por_peca / nivel)) else por_peca
        resultados.append({
            "ingrediente_id":    ingrediente["id"],
            "ingrediente":       ingrediente["nome"],
            "titulo":            titulo,
            "preco_bruto":       preco,
            "preco_normalizado": norm,
            "exibicao":          f"R$ {norm * 1000:.2f}/{label}",
            "loja":              loja,
            "link":              link,
        })

    # anti-alta: descarta preço acima de TETO_ANTI_ALTA x a mediana do ingrediente na coleta
    # anterior (provável produto errado/embalagem menor inflando o preço).
    # Duas travas contra o laço de realimentação que matou a Pimenta do reino:
    # em 13/07 sobrou 1 anúncio a R$37,98/kg (o preço real é ~R$200/kg), esse
    # n=1 virou teto de R$56,97 e passou a descartar todas as ofertas boas das
    # coletas seguintes, congelando a série em 37,98 por 4 coletas até zerar.
    #   1. referência apurada sobre amostra pequena não vira teto;
    #   2. o filtro nunca zera o ingrediente — se ele cortaria TUDO, quem está
    #      errada é a referência, não o mercado.
    ref = (medianas_ant or {}).get(ingrediente["id"])
    med_ant, med_min, n_ant = ref if ref else (None, None, 0)
    inflados = 0
    if med_ant and n_ant >= AMOSTRA_MIN_REF:
        teto = med_ant * TETO_ANTI_ALTA
        # Piso testado e DESCARTADO em 21/09. Com o corte de decil inferior fora,
        # tentei ancorar um piso no histórico para barrar preço impossível por
        # baixo (o Feijão preto a R$ 0,45/kg cotado em saco de lixo). Nas duas
        # ancoragens — maior e menor mediana recente — o piso cortou preço CERTO
        # de supermercado e afastou o índice da série: razão 1,048 e 1,029 contra
        # 1,023 sem piso nenhum. Limão ia de R$ 6,66 para 18,12 (série 10,00),
        # Cebola de 5,99 para 8,99 (série 7,74). Quem barra o saco de lixo é o
        # filtro de produto, que é onde aquele defeito sempre esteve.
        sobreviventes = [r for r in resultados if r["preco_normalizado"] <= teto]
        if resultados and not sobreviventes:
            print(f"  ⚠️  anti-alta cortaria TODAS as {len(resultados)} ofertas "
                  f"(teto R${teto * 1000:.2f}/kg vindo das coletas anteriores) — "
                  f"referência provavelmente errada, filtro ignorado nesta rodada")
        else:
            for r in resultados:
                if r["preco_normalizado"] > teto:
                    _registrar_descarte(descartados_out, ingrediente, r["titulo"], r["loja"], r["link"],
                                        r["preco_bruto"], r["preco_normalizado"],
                                        f"alta_50pct: teto R${teto * 1000:.2f}/kg")
            inflados = len(resultados) - len(sobreviventes)
            resultados = sobreviventes
            if inflados:
                print(f"  🚫 {inflados} descartado(s) por preço acima do teto da coleta anterior "
                      f"(teto R${teto * 1000:.2f}/kg)")
    elif med_ant:
        print(f"  ℹ️  anti-alta desligado: coleta anterior teve só {n_ant} resultado(s) "
              f"(mínimo {AMOSTRA_MIN_REF} para servir de teto)")

    # sanidade (erro de vírgula) → depois outliers (dispersão)
    antes = len(resultados)
    norm = [r["preco_normalizado"] for r in resultados]
    norm = filtrar_sanidade(norm)
    norm = filtrar_outliers(norm)
    for r in resultados:
        if r["preco_normalizado"] not in norm:
            _registrar_descarte(descartados_out, ingrediente, r["titulo"], r["loja"], r["link"],
                                r["preco_bruto"], r["preco_normalizado"], "sanidade_ou_outlier")
    resultados = [r for r in resultados if r["preco_normalizado"] in norm]

    # decis extremos: tira os 10% mais baratos e os 10% mais caros do que sobrou
    resultados, cortados = cortar_decis(resultados)
    for r in cortados:
        _registrar_descarte(descartados_out, ingrediente, r["titulo"], r["loja"], r["link"],
                            r["preco_bruto"], r["preco_normalizado"], "decil_extremo")

    print(f"  ✅ {len(resultados)} válidos | {rejeitados} produto errado | "
          f"{antes - len(resultados) - len(cortados)} descartados (sanidade/outlier) | "
          f"{len(cortados)} nos decis extremos")
    # diagnóstico: se nada passou mas vieram produtos, mostra o que foi rejeitado e por quê
    if not resultados and motivos:
        print("  🔎 nenhum válido — títulos rejeitados:")
        for t, m in motivos[:8]:
            print(f"       - [{m}] {t}")

    return resultados


def ofertas_da_resposta(dados):
    """Ofertas da resposta da SerpAPI: a lista principal + os blocos de
    categorized_shopping_results (o "Opções populares" do Google Shopping).

    Até 08/10 só a lista principal era lida. Na coleta de 08/10 o Frango inteiro
    ('frango inteiro congelado kg') trouxe 40 ofertas na principal, só 4 de frango
    inteiro, e as 15 dos blocos eram quase todas frango inteiro de supermercado:
    1 válido lendo só a principal, 8 lendo as duas. Mesma chamada, zero crédito.
    Oferta repetida entre as listas (título + loja + preço) entra uma vez só."""
    itens = list(dados.get("shopping_results", []))
    vistos = {(i.get("title"), i.get("source"), i.get("price")) for i in itens}
    for bloco in dados.get("categorized_shopping_results", []):
        for item in bloco.get("shopping_results", []):
            chave = (item.get("title"), item.get("source"), item.get("price"))
            if chave not in vistos:
                vistos.add(chave)
                itens.append(item)
    return itens


def _junta_lojas(itens, ofertas_lojas):
    """Soma as ofertas das lojas às da SerpAPI. O Google também lista essas
    lojas: mesma descrição e mesmo preço contam uma vez só."""
    vistos = {((i.get("title") or "").lower(), limpar_preco(i.get("price"))) for i in itens}
    return itens + [o for o in ofertas_lojas
                    if ((o["title"] or "").lower(), limpar_preco(o["price"])) not in vistos]


def buscar_ingrediente(ingrediente, cache, medianas_ant=None, descartados_out=None):
    chave = chave_cache(ingrediente)
    if chave in cache:
        # cache guarda só os aceitos; num rerun do mesmo dia os descartes não
        # são reavaliados (a coleta original já os registrou)
        print(f"\n💾 {ingrediente['nome']} → cache de hoje")
        return cache[chave]

    print(f"\n🔍 {ingrediente['nome']} → '{ingrediente['busca']}'")
    if SEM_SERPAPI or ingrediente["nome"] in SO_FONTE_FIXA:
        print("  ⏭️  SerpAPI pulada")
        dados = {}
    else:
        dados = _buscar_serp(ingrediente["busca"])
    reforco = ingrediente["nome"] in LOJAS_SE_FALTAR
    usa_lojas = (LOJAS_DIRETAS or ingrediente["nome"] in LOJAS_DIRETAS_ITENS
                 or (reforco and dados is None))
    lojas = supermercados.ofertas_lojas(ingrediente) if usa_lojas else []
    if dados is None and not lojas:
        # falha de infraestrutura (cota esgotada/rede), não fato de mercado:
        # None faz o main() deixar o ingrediente FORA do snapshot, em vez de
        # gravar qtd_resultados=0 e mandá-lo para a fila de leitura manual
        print("  ❌ busca falhou (cota/rede) — ingrediente fica FORA deste snapshot")
        return None
    itens = _junta_lojas(ofertas_da_resposta(dados or {})[:MAX_OFERTAS], lojas)
    descartes = []
    resultados = filtrar_ofertas(ingrediente, itens, medianas_ant, descartes) if itens else []
    if reforco and not usa_lojas and len(resultados) < MIN_SEM_REFORCO:
        lojas = supermercados.ofertas_lojas(ingrediente)
        if lojas:
            itens, descartes = _junta_lojas(itens, lojas), []
            resultados = filtrar_ofertas(ingrediente, itens, medianas_ant, descartes)
    if not itens:
        # grava o vazio no cache do dia: a SerpAPI guarda a própria busca por ~1h
        # e devolve o mesmo vazio instantaneamente, então re-perguntar nos blocos
        # 2 e 3 só queima chave. Em 14/09 foram 8 repetições x 4 contas.
        print("  ⚠️  Sem resultados")
        cache[chave] = []
        salvar_cache(cache)
        return []
    print(f"  📥 {len(itens)} ofertas filtradas")

    if descartados_out is not None:
        descartados_out.extend(descartes)
    cache[chave] = resultados
    salvar_cache(cache)
    return resultados

# ─── Main ─────────────────────────────────────────────────────────────────────
def gravar_snapshot(resumo, todos, descartados, falhas_busca):
    """Grava o snapshot no disco. Chamado a cada ingrediente (checkpoint): se o
    processo morrer no meio, o que já foi coletado continua salvável."""
    with open(SNAPSHOT_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "data":          datetime.now().strftime("%Y-%m-%d"),
            "fonte":         "Google Shopping via SerpAPI",
            "resumo":        resumo,
            "resultados":    todos,
            "descartados":   descartados,
            "falhas_busca":  falhas_busca,
        }, f, ensure_ascii=False, indent=2)


def main():
    global SERP_API_KEYS
    print("🍽️  ÍNDICE PF — Scraper (catálogo dinâmico, modelo por prato)")
    print(f"📅 {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("=" * 60)

    catalogo = carregar_catalogo()
    print(f"📦 {len(catalogo)} ingredientes ativos no catálogo")
    if not catalogo:
        print("✅ Nada pendente para coletar.")
        sys.exit(SAI_NADA_PENDENTE)

    if not SEM_SERPAPI:
        SERP_API_KEYS = chaves_com_saldo(SERP_API_KEYS)
    if LOJAS_DIRETAS:
        print(f"🏪 Supermercados diretos ligados: {len(supermercados.LOJAS)} lojas")

    # referência anti-alta: mediana de cada ingrediente na coleta anterior
    # (lida ANTES desta coleta gravar o snapshot novo)
    try:
        medianas_ant = medianas_coleta_anterior()
        print(f"🛡️  Filtro anti-alta ativo: referência de {len(medianas_ant)} ingredientes "
              f"da coleta anterior (acima de {TETO_ANTI_ALTA:g}x a mediana = descarte)")
    except Exception as e:
        medianas_ant = {}
        print(f"⚠️  Filtro anti-alta desativado (falha ao ler a coleta anterior: {e})")

    cache, todos, resumo, descartados, falhas_busca = carregar_cache(), [], [], [], []
    inicio, pendentes = datetime.now(), []
    if DEADLINE_MIN:
        print(f"⏱️  Orçamento deste bloco: {DEADLINE_MIN:g} min")
    for i, ing in enumerate(catalogo):
        if DEADLINE_MIN and (datetime.now() - inicio).total_seconds() > DEADLINE_MIN * 60:
            pendentes = [x["nome"] for x in catalogo[i:]]
            print(f"\n⏳ Orçamento de {DEADLINE_MIN:g} min esgotado em {i}/{len(catalogo)}. "
                  f"{len(pendentes)} ingrediente(s) ficam para o próximo bloco.")
            break
        resultados = buscar_ingrediente(ing, cache, medianas_ant, descartados)
        # None = a busca não chegou a rodar (cota/rede). Fica fora do resumo:
        # sem linha em `precos`, o recálculo mantém o preço da coleta anterior
        # por carry-forward, em vez de registrar um zero que o admin lê como
        # "não encontrado" e sai cotando na mão à toa.
        if resultados is None:
            falhas_busca.append(ing["nome"])
            continue
        todos.extend(resultados)

        norm = [r["preco_normalizado"] for r in resultados if r["preco_normalizado"]]
        med  = mediana(norm)
        label = "L" if ing["unidade"] == "ml" else "kg"
        resumo.append({
            "ingrediente_id":      ing["id"],
            "ingrediente":         ing["nome"],
            "mediana_normalizada": round(med, 6) if med else None,   # R$/g
            "mediana_exibicao":    round(med * 1000, 2) if med else None,  # R$/kg ou R$/L
            "label":               label,
            "qtd_resultados":      len(resultados),
        })
        gravar_snapshot(resumo, todos, descartados, falhas_busca)

    # ─── Tabela final ────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print(f"  {'INGREDIENTE':<30} {'PREÇO MEDIANO':>15} {'RESULTADOS':>10}")
    print("=" * 60)
    for r in resumo:
        preco = f"R$ {r['mediana_exibicao']:.2f}/{r['label']}" if r["mediana_exibicao"] else "N/A"
        print(f"  {r['ingrediente']:<30} {preco:>15} {r['qtd_resultados']:>10}")
    com_preco = sum(1 for r in resumo if r["mediana_exibicao"])
    print("=" * 60)
    print(f"  {com_preco}/{len(resumo)} ingredientes com preço")
    if falhas_busca:
        print(f"\n  ⚠️  {len(falhas_busca)} ingrediente(s) fora do snapshot por FALHA DE BUSCA "
              f"(cota/rede), não por ausência no mercado:")
        print(f"      {', '.join(falhas_busca)}")

    gravar_snapshot(resumo, todos, descartados, falhas_busca)
    print(f"\n💾 Snapshot salvo em {SNAPSHOT_FILE}")
    if pendentes:
        print(f"⏸️  Bloco parcial: {len(pendentes)} pendente(s) para o próximo bloco "
              f"({', '.join(pendentes[:8])}{'...' if len(pendentes) > 8 else ''})")
        sys.exit(SAI_BLOCO_PARCIAL)
    print("✅ Concluído!")

if __name__ == "__main__":
    main()
