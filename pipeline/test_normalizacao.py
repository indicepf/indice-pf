# Testes do normalizador de embalagem/quantidade (Fase 0D, COL-001/COL-002).
# Matriz de fixtures da auditoria docs/014 §8.1. Rodar: python3 pipeline/test_normalizacao.py
# Sai com código 1 se qualquer caso falhar.
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scraper_pf import (eh_peca_atacadao, extrair_quantidade, extrair_contagem, produto_valido,  # noqa: E402
                        cortar_decis, quantidade_ambigua, filtrar_ofertas, normalizar,
                        moeda_estrangeira)

CASOS_CONTAGEM = [
    ("1 dúzia", 12),
    ("2 dúzias", 24),
    ("2 duzias", 24),
    ("ovos 30 unidades", 30),
    ("bandeja com 30", 30),
    ("caixa com 12", 12),
    ("cheiro verde 2 maços", 2),
    ("kit 3", 3),
    ("ovos brancos", 1),          # sem contagem explícita
]

CASOS_QUANTIDADE = [
    ("2x500 g", 1000.0),
    ("2x500g", 1000.0),
    ("2 × 500 ml", 1000.0),
    ("kit 3 pacotes de 500 g", 1500.0),
    ("1,5 kg", 1500.0),
    ("6 garrafas de 900 ml", 5400.0),
    ("arroz 5 kg", 5000.0),       # embalagem simples segue igual
    ("azeite 500 ml", 500.0),
    ("farinha de trigo 1kg", 1000.0),
    ("leite 2x1l", 2000.0),
    ("sem quantidade no título", None),
    # quilo cotado sem número (açougue/hortifruti) — títulos reais do snapshot 40
    ("Matambre bovino kg", 1000.0),
    ("Matambre Best Beef Bb kg", 1000.0),
    ("Cebola Nacional Kg", 1000.0),
    ("CARNE DE SIRI LIMPA R$ / KG", 1000.0),
    ("Costela cordeiro cong kg carneiro sul", 1000.0),
    ("Camarão Cinza sem Cabeça M Resfriado Mambo Kg", 1000.0),
    # o número continua tendo precedência sobre o quilo solto
    ("Frango congelado 2,5 kg", 2500.0),
    ("Arroz 5kg tipo 1 preço por kg", 5000.0),
    # contagem do kit escrita LONGE da quantidade (coleta 45: 11 das 20 ofertas
    # aceitas do Macarrão vinham divididas pelo peso de UMA unidade)
    ("Kit 6 Macarrão Espaguete Urbano 500g Sem Glúten", 3000.0),
    ("Kit C/ 06 Macarrão Espaguete Sem Glúten 500g Urbano", 3000.0),
    ("KIT 3 unid Macarrão de Arroz Espaguete Sem Glúten 500g - Urbano", 1500.0),
    ("Kit 4x Macarrão de Arroz Espaguete Sem Glúten Urbano 500g", 2000.0),
    ("Guariroba Em Conserva Kit Com 2 Unidades Peso Líquido 580g", 1160.0),
    ("Repolho Roxo Zilse Kit 3 Potes 540/400g", 1200.0),
    ("Kit C/6 Caldo De Carne Maggi Tablete 114g", 684.0),
    # contagem abrindo o título
    ("10 Macarrão Espaguete Com Ovos Paulista Pacote 500g Cada", 5000.0),
    ("2 Forma Queijo Muçarela Requeijão De Barra 2,5 Kg Injesul", 5000.0),
    ("3 unidades Sal Refinado Cisne 1kg", 3000.0),
    # o número que JÁ é a quantidade não vira contagem
    ("8,5 Kg Carne Seca Salgada Curada - Coxão Mole", 8500.0),
    ("2,5 kg Frango", 2500.0),
    # número no meio do título sem marcador de kit continua sendo só nome
    ("Macarrão Espaguete 8 com ovos 500g Camil", 500.0),
    ("Cachaça 51 Tradicional 965 ml", 965.0),
    # contagem DEPOIS da quantidade fica como está: em "Caixa 114g 12 Unidades"
    # os 114 g já são o total da caixa
    ("Caldo Tablete Carne Maggi Caixa 114g 12 Unidades", 114.0),
    ("Caldo Maggi 114g C/12 Carne", 114.0),
    # 'gr', 'grs', 'gramas', 'kilo': títulos reais que a coleta 46 descartou como
    # "sem quantidade no título" só porque o g\b não fecha depois do 'r'
    ("Camarão Seco Inteiro 500gr Salgado Vatapá", 500.0),
    ("FARINHA PANKO - NEUTRO - 500GR", 500.0),
    ("Cominho Em Pó (50 gramas)", 50.0),
    ("Tapioca Tradicional Du Jeca Pacote 500 Gramas", 500.0),
    ("Colorifico 200gr (colorau) -", 200.0),
    ("Feijão de Fava Rajado Preto 1kilo Sofia Magia", 1000.0),
    ("CALDO DE CARNE CART 10X57GR KNORR", 570.0),
    # 'lt' (coleta 47)
    ("Leite Longa Vida Nestle Ninho 1lt Integral", 1000.0),
    ("Leite Lg Vd Ninho 1lt Integral", 1000.0),
    # duas quantidades diferentes sem multipack: embalagem indecidível, sai
    ("COLORAU EXTRA FORTE COLORIFICO 100% 2 kg 1kg 500g 300g COM LAUDO", None),
    ("Bisteca Suína Sadia 540g a 1,020Kg", None),
    ("Milho Espanhol Mostarda e Mel Granel-200g-500g", None),
    # ...salvo quando o próprio título diz que o preço é o do quilo
    ("Frango Inteiro Peso entre 1,5KG a 2,5KG Preço do kg", 1000.0),
    # multipack explícito decide mesmo com o total repetido no título
    ("Polpa de Açaí 1Kg - 10 pacotes de 100g", 1000.0),
    ("Açaí Médio 11% Polpa 1 Kg (10x100g)", 1000.0),
    # contagem DEPOIS da quantidade, com marcador explícito (coleta 47)
    ("Pão Francês Panetto 60g Com 4 unidades", 240.0),
    ("Leite Integral Italac 1 l (Cx 12 un)", 12000.0),
    ("Macarrão Com Ovos Espaguete N.8 Dona Benta 500g Kit C/26", 13000.0),
    ("Cachaça Pitú Original Garrafa 965ml - C/ 4un", 3860.0),
    ("Arroz Branco Camil 1kg Tipo 1 - Kit Com 6 Unidades", 6000.0),
    ("Macarrão Espaguete c/ Ovos 500g Emb. c/ 24 un. - Dona Benta", 12000.0),
    # LIMITE CONHECIDO: número solto depois da quantidade continua ignorado.
    # Aqui subconta (são 2 pacotes de 500 g), mas a regra oposta quebraria o
    # caldo Maggi logo acima, onde os 114 g já são o total da caixa. O título
    # não distingue os dois casos.
    ("FECULA DE MANDIOCA GOMA AMAFIL 500GR - 2 UNIDADES", 500.0),
    # sem unidade nenhuma segue sem quantidade
    ("Matambre - 1953 (374453)", None),
    ("Camarão Cinza Fresco", None),
    ("Cenoura Extra Oba", None),
]

# (título, palavras_ok, palavras_nao, esperado_valido) — casos de casamento
# parcial que descartavam produto certo na coleta de 10/08
CASOS_PALAVRA = [
    ("Pimenta do Reino Kitano Preta Moída 50g", ["pimenta do reino"], ["kit"], True),
    ("Kitano Pimenta-do-reino preta moída 50g", ["reino"], ["kit"], True),
    ("Pimentao Verde kg", ["pimentão", "pimentao"], ["pimenta"], True),
    ("Limão Tahiti Fresco 1kg - Sucos Limão Taiti", ["limão"], ["suco"], True),
    ("Kisabor Maionese Tradicional", ["maionese"], ["sabor"], True),
    # o bloqueio de palavra inteira continua valendo
    ("Kit 3 Pimenta do Reino 50g", ["pimenta do reino"], ["kit"], False),
    ("Pimenta do Reino Smart com Moedor 50g", ["pimenta do reino"], ["moedor"], False),
    ("Óleo de Girassol Soya 900ml", ["óleo"], ["girassol"], False),
    ("Filé Mignon Gourmet", ["filé mignon"], [], False),   # palavra global
    # radicais globais: qualquer flexão, com ou sem acento (títulos do snapshot 41)
    ("LARANJA PERA ORGÂNICA - kg", ["laranja"], [], False),
    ("ABÓBORA CABOTIA ORGÂNICO - kg", ["abóbora"], [], False),
    ("Abóbora Cabotiá Orgânicos Do Sul 500g", ["abóbora"], [], False),
    ("Açaí Organico 1kg", ["açaí"], [], False),
    ("Bacon Artesanal Defumado E Temperado 1kg", ["bacon"], [], False),
    ("Queijos artesanais 500g", ["queijo"], [], False),
    ("Pimentão Verde Desidratado Em Flocos 500g", ["pimentão"], ["desidratado"], False),
    # o radical casa por prefixo de palavra ("Orgânicos do Sul", "Organics"),
    # mas não no meio dela
    ("Açaí Bioorganico 1kg", ["açaí"], [], True),
    # palavra inteira não casa o plural: 'semente' deixava passar "Sementes"
    # (coleta 47, Abóbora). O plural vai escrito na lista do ingrediente.
    ("Sementes de Abóbora Híbrida Tetsukabuto Takii (Cabotia) Lata Com 300 Gramas",
     ["abóbora"], ["semente"], True),
    ("Sementes de Abóbora Híbrida Tetsukabuto Takii (Cabotia) Lata Com 300 Gramas",
     ["abóbora"], ["semente", "sementes"], False),
]

# (preços, esperado_mantidos) — corte do decil SUPERIOR apenas.
# A ponta de baixo deixou de ser cortada em 21/09: ela estava eliminando a
# oferta de supermercado quando o lote vinha tomado por kit de marketplace
# (72 casos numa única coleta). Quem protege por baixo agora é o piso do
# anti-alta, ancorado no histórico do ingrediente.
CASOS_DECIL = [
    ([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [1, 2, 3, 4, 5, 6, 7, 8, 9]),  # n=10 → só o topo
    ([1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 5, 6, 7, 8, 9]),      # n=9  → não corta
    ([5, 5, 5, 5, 5, 5, 5, 5, 5, 99], [5] * 9),                      # o caro sai, os iguais ficam
    ([], []),
]

# (título, esperado) — peso marcado como aproximado: o número é o peso do ITEM,
# e o preço costuma ser o do quilo. O mesmo texto significa o contrário conforme
# o produto (frango x abóbora), então a oferta sai por ambiguidade.
CASOS_AMBIGUO = [
    ("Frango Inteiro Resfriado 3kg ( Peso Aproximado)", True),
    ("Frango Inteiro Congelado Carrefour Classic Aprox. 2,8kg", True),
    ("Beterraba Kg - Peso Aprox. Un 0,300 kg", True),
    ("Abóbora Cabotian (Aprox. 2,5 Kg)", True),      # perde uma oferta certa, e tudo bem
    ("Tomate Saladete (aprox 1kg)", False),          # perto de 1 kg as duas leituras coincidem
    ("Frango Inteiro Seara 2,5kg", False),           # sem 'aprox', o peso é da embalagem
    ("Arroz Branco Tipo 1 5kg", False),
    ("Camarão Cinza Fresco", False),                 # sem peso nenhum
]

# (lojas das ofertas, nome do ingrediente, lojas esperadas nas aceitas) —
# supermercado primeiro, marketplace só se não sobrar nenhuma (28/09)
_LEITE = {"id": 1, "nome": "Leite", "busca": "leite", "unidade": "ml", "peso_ref_g": None,
          "palavras_ok": ["leite"], "palavras_nao": []}
CASOS_ORIGEM = [
    (["Angeloni", "Mercado Livre", "Shopee"], "Leite", {"Angeloni"}),
    (["Mercado Livre", "Shopee"], "Leite", {"Mercado Livre", "Shopee"}),   # só existe marketplace
    (["Mercado Livre", "Shopee"], "Queijo prato", set()),                 # queijo: nunca marketplace
    # lojas premium (10/11/2026): nunca entram, nem como último recurso
    (["Mambo Delivery", "Casa Santa Luzia", "Angeloni"], "Leite", {"Angeloni"}),
    (["Mambo", "Santa Luzia"], "Leite", set()),
    (["Mambo", "Shopee"], "Leite", {"Shopee"}),
    (["Supermercado Santa Luzia"], "Leite", {"Supermercado Santa Luzia"}),  # nome exato, não substring
]

# Oferta repetida (coleta 53): mesma loja + título + preço conta uma vez.
# (ofertas (título, preço, loja), quantas aceitas)
CASOS_REPETIDA = [
    ([("Leite Integral 1L", "R$ 5,00", "Oba Hortifruti")] * 3, 1),
    ([("Leite Integral 1L", "R$ 5,00", "Oba Hortifruti"),
      ("Leite Integral 1L", "R$5,00", "Oba Hortifruti "),
      ("leite integral 1l", "R$ 5,00", "oba hortifruti")], 1),           # grafia do preço/caixa
    ([("Leite Integral 1L", "R$ 5,00", "Oba Hortifruti"),
      ("Leite Integral 1L", "R$ 5,00", "Angeloni")], 2),                 # outra loja: fica
    ([("Leite Integral 1L", "R$ 5,00", "Oba Hortifruti"),
      ("Leite Integral 1L", "R$ 5,10", "Oba Hortifruti")], 1),           # outro preço: conta uma vez
    ([("Leite Integral 1L", "R$ 51,09", "Londripeixe São Paulo"),        # coleta 55: 4x a 51,09–51,79
      ("Leite Integral 1L", "R$ 51,39", "Londripeixe São Paulo"),
      ("Leite Integral 1L", "R$ 51,79", "Londripeixe São Paulo"),
      ("Leite Integral 1L", "R$ 51,49", "Londripeixe São Paulo")], 1),
]

# Moeda estrangeira (coleta 55): loja dos EUA e da Nigéria lidas como real.
CASOS_MOEDA = [
    ("R$ 23,99", False),
    ("R$23.99", False),
    ("23.99", False),               # VTEX e fonte fixa mandam só o número
    ("", False),
    ("$23.99", True),
    ("US$ 23,99", True),
    ("R$25.50 (NGN 6,000)", True),
    ("€ 12,00", True),
    ("23.99 USD", True),
]

# Faixa de embalagem por item (FAIXA_EMBALAGEM): título, preço, aceito?
_PALMITO = {"id": 76, "nome": "Palmito", "busca": "palmito", "unidade": "g", "peso_ref_g": None,
            "palavras_ok": ["palmito"], "palavras_nao": []}
_BATATA_PALHA = {"id": 17, "nome": "Batata palha", "busca": "batata palha", "unidade": "g",
                 "peso_ref_g": None, "palavras_ok": ["batata palha"], "palavras_nao": []}
CASOS_FAIXA = [
    (_PALMITO, "Palmito de Pupunha Picado D Rei 1,8kg", "35,90", True),   # balde (03/11)
    (_PALMITO, "Palmito Pupunha Inteiro Select 300g", "18,30", False),
    (_BATATA_PALHA, "Batata Palha Tionek 1kg", "23,99", True),
    (_BATATA_PALHA, "Batata Palha Tradicional 500 g Pacote Fritt's", "12,30", False),
    (_BATATA_PALHA, "Batata Palha Ouro Safra Tradicional 900g", "28,99", True),
    ({**_LEITE, "nome": "Cachaça", "palavras_ok": ["cacha"]}, "Cachaça Pitú Limão em Lata 350ml", "5,99", False),
    ({**_LEITE, "nome": "Cachaça", "palavras_ok": ["cacha"]}, "Cachaca Pirassununga 51 965ml", "13,80", True),
]


# Termo obrigatório e loja recusada por item (coleta 60)
_DEFUMADA = ["defumada", "defumado"]
CASOS_ITEM = [
    ("Linguiça defumada", _DEFUMADA, "Linguiça tipo calabresa sadia defumada kg", "Condor", True),
    ("Linguiça defumada", _DEFUMADA, "Linguiça Mista Defumada Sadia kg", "Central Max", False),
    ("Linguiça defumada", _DEFUMADA, "Linguiça Calabresa Sadia 1kg", "Mercantil", False),
    ("Mostarda", ["mostarda"], "Mostarda Amarela (1 KG)", "Flora Ervas", False),
    ("Mostarda", ["mostarda"], "Mostarda hemmer amarela 1kg", "Zart Supermercados", True),
]

# Ingrediente secundário (coleta 49): o produto é outra coisa que leva o ingrediente.
CASOS_SECUNDARIO = [
    ("Nhoque com Rúcula e Tomate Seco", ["rúcula"], False),
    ("PIMENTA COM RÚCULA", ["rúcula"], False),
    ("Tekitos Queijo e Orégano 300g", ["orégano"], False),
    ("Cachaça Jabuticaba & Jambu 700ml", ["jambu"], False),
    ("Rúcula Hidropônica Unidade", ["rúcula"], True),
    ("Coxa com Sobrecoxa de Frango kg", ["coxa"], True),
    ("Alho e Cebola Triturados 200g", ["alho"], True),   # ingrediente antes do conector
]

# Peça com peso: a leitura mais perto do nível das coletas anteriores.
# (título, preço, nível R$/kg do histórico, R$/kg esperado; None = saiu)
_FILE = {"id": 1, "nome": "Filé mignon", "busca": "filé mignon", "unidade": "g",
         "palavras_ok": ["filé mignon", "laranja", "frango"], "palavras_nao": []}
CASOS_PECA = [
    ("Filé Mignon Sem Cordão Bovino Resfriado 2,1kg", "99,90", 90.0, 99.9),
    ("Filé Mignon Nelore Carabranca 2,0Kg", "259,60", 115.0, 129.8),
    ("Laranja Pera Pra Valer 3kg", "13,99", 3.9, 4.66),
    ("Frango Inteiro Swift 3,3kg", "12,90", 10.0, 12.9),
    ("Filé Mignon Peça 2,0Kg", "199,80", None, None),          # sem referência nenhuma: sai
    ("Filé Mignon kg", "99,90", None, 99.9),                   # sem dúvida: fica
]


# Carne de sol sem peso no título = preço do quilo, só dentro de 30–90 (17/11/2026)
CASOS_SEM_PESO = [
    ("Carne de Sol Coxão Duro", "55,99", 55.99),
    ("Carne Do Sol Especial Tipo A", "53,99", 53.99),   # "carne do sol" vale
    ("Carne de sol", "256,50", None),                   # fora da faixa: não é quilo
    ("Carne de sol desfiada", "12,99", None),           # abaixo da faixa
    ("Carne De Sol - Adicione A Cada 500g", "49,99", None),  # tem peso: regra de embalagem
]


def main():
    falhas = 0
    # sem histórico, a referência é a resposta: peixe inteiro 2 kg a R$ 53,98 com
    # outras ofertas a ~30/kg é o peixe a 26,99/kg, não 53,98
    tamb = {**_FILE, "palavras_ok": ["tambaqui"]}
    itens = [{"title": t, "price": p, "source": "Loja"} for t, p in
             (("Tambaqui Escamado kg", "26,00"), ("Tambaqui eviscerado kg", "30,00"),
              ("Tambaqui Inteiro Fresco 2kg", "53,98"))]
    res = [r for r in filtrar_ofertas(tamb, itens) if "Inteiro" in r["titulo"]]
    obtido = round(res[0]["preco_normalizado"] * 1000, 2) if res else None
    ok = obtido == 26.99
    falhas += 0 if ok else 1
    print(f"  {'ok ' if ok else 'FALHA'} peça       sem histórico, referência da resposta -> {obtido} (esperado 26.99)")
    for titulo, preco, nivel, esperado in CASOS_PECA:
        ref = {1: (nivel / 1000, nivel / 1000, 10)} if nivel else {}
        res = filtrar_ofertas(_FILE, [{"title": titulo, "price": preco, "source": "Loja"}], ref)
        obtido = round(res[0]["preco_normalizado"] * 1000, 2) if res else None
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} peça       {titulo!r} R$ {preco} -> {obtido} (esperado {esperado})")
    for titulo, ok, esperado in CASOS_SECUNDARIO:
        obtido, motivo = produto_valido(titulo, {"palavras_ok": ok, "palavras_nao": []})
        passou = obtido == esperado
        falhas += 0 if passou else 1
        print(f"  {'ok ' if passou else 'FALHA'} secundário {titulo!r} -> {obtido} ({motivo})")
    rucula = {"unidade": "maco", "peso_ref_g": 100}
    for titulo, preco, esperado in (("RUCULA 150G", 19.99, 133.27), ("Rúcula Unidade", 3.99, 39.9),
                                    ("Solução Nutritiva Rúcula 1000 Litros", 48.34, None),
                                    ("Rúcula 500g", 20.0, None)):
        norm = normalizar(preco, titulo, rucula)
        obtido = round(norm[0] * 1000, 2) if norm else None
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} maço       {titulo!r} -> {obtido} (esperado {esperado})")
    for lojas, nome, esperado in CASOS_ORIGEM:
        ing = {**_LEITE, "nome": nome}
        itens = [{"title": "Leite Integral 1L", "price": "R$ 5,00", "source": l} for l in lojas]
        obtido = {r["loja"] for r in filtrar_ofertas(ing, itens)}
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} origem     {nome} {lojas} -> {sorted(obtido)}")
    for ofertas, esperado in CASOS_REPETIDA:
        itens = [{"title": t, "price": p, "source": l} for t, p, l in ofertas]
        descartes = []
        obtido = len(filtrar_ofertas(_LEITE, itens, descartados_out=descartes))
        rep = sum(1 for d in descartes if d["motivo"] == "oferta_repetida")
        ok = obtido == esperado and rep == len(ofertas) - esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} repetida   {len(ofertas)} ofertas -> {obtido} aceitas, {rep} repetidas (esperado {esperado})")
    for txt, esperado in CASOS_MOEDA:
        obtido = moeda_estrangeira(txt)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} moeda      {txt!r} -> {obtido} (esperado {esperado})")
    itens = [{"title": "Cachaca 51 1L", "price": "$23.99", "source": "Total Wine & More"},
             {"title": "Cachaça 51 965ml", "price": "R$ 13,80", "source": "Savegnago"}]
    descartes = []
    obtido = {r["loja"] for r in filtrar_ofertas({**_LEITE, "nome": "Cachaça", "palavras_ok": ["cacha"]},
                                                  itens, descartados_out=descartes)}
    ok = obtido == {"Savegnago"} and any(d["motivo"] == "moeda_estrangeira" for d in descartes)
    falhas += 0 if ok else 1
    print(f"  {'ok ' if ok else 'FALHA'} moeda      filtro: aceitas {sorted(obtido)}")
    for loja, titulo, esperado in [("Atacadão", "Bacon Defumado Seara Preço por quilo", True),
                                   ("Atacadão", "Pernil Suíno Aurora Congelado Preço por quilo na peça", True),
                                   ("Atacadão", "Bacon Fatiado Aurora 1kg", False),
                                   ("Atacadão São Roque", "Bacon Seara Preço por quilo", False),
                                   ("Condor", "Bacon seara defumado - pedaço kg", False)]:
        obtido = eh_peca_atacadao(loja, titulo)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} atacadão   {loja} | {titulo} -> {obtido}")
    for ing, titulo, preco, esperado in CASOS_FAIXA:
        res = filtrar_ofertas(ing, [{"title": titulo, "price": preco, "source": "Loja"}])
        obtido = bool(res)
        ok = obtido == esperado
        if ok and res and ing is _PALMITO:   # balde: preço da embalagem, não do quilo
            ok = round(res[0]["preco_normalizado"] * 1000, 2) == 19.94
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} faixa      {ing['nome']} {titulo!r} -> {obtido} (esperado {esperado})")
    for nome, ok_, titulo, loja, esperado in CASOS_ITEM:
        ing = {**_FILE, "nome": nome, "palavras_ok": ok_}
        obtido = bool(filtrar_ofertas(ing, [{"title": titulo, "price": "25,00", "source": loja}]))
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} item       {loja} | {titulo!r} -> {obtido} (esperado {esperado})")
    for titulo, esperado in CASOS_AMBIGUO:
        obtido = quantidade_ambigua(titulo)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} ambíguo    {titulo!r} -> {obtido}")
    for titulo, ok, nao, esperado in CASOS_PALAVRA:
        ing = {"palavras_ok": ok, "palavras_nao": nao}
        obtido, motivo = produto_valido(titulo, ing)
        passou = obtido == esperado
        falhas += 0 if passou else 1
        print(f"  {'ok ' if passou else 'FALHA'} palavra    {titulo!r} -> {obtido} ({motivo})")
    for titulo, esperado in CASOS_CONTAGEM:
        obtido = extrair_contagem(titulo)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} contagem   {titulo!r} -> {obtido} (esperado {esperado})")
    for titulo, esperado in CASOS_QUANTIDADE:
        obtido = extrair_quantidade(titulo)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} quantidade {titulo!r} -> {obtido} (esperado {esperado})")
    for precos, esperado in CASOS_DECIL:
        mantidos, cortados = cortar_decis([{"preco_normalizado": p} for p in precos])
        obtido = sorted(r["preco_normalizado"] for r in mantidos)
        ok = obtido == esperado and len(mantidos) + len(cortados) == len(precos)
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} decil      {precos} -> {obtido} (esperado {esperado})")
    sol = {**_FILE, "nome": "Carne de sol", "palavras_ok": ["carne de sol", "carne sol", "carne do sol"]}
    for titulo, preco, esperado in CASOS_SEM_PESO:
        res = filtrar_ofertas(sol, [{"title": titulo, "price": preco, "source": "Loja"}])
        obtido = round(res[0]["preco_normalizado"] * 1000, 2) if res else None
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(f"  {'ok ' if ok else 'FALHA'} sem peso   {titulo!r} R$ {preco} -> {obtido} (esperado {esperado})")
    total = (len(CASOS_CONTAGEM) + len(CASOS_QUANTIDADE) + len(CASOS_PALAVRA)
             + len(CASOS_DECIL) + len(CASOS_AMBIGUO) + len(CASOS_ORIGEM)
             + len(CASOS_SECUNDARIO) + len(CASOS_PECA) + len(CASOS_REPETIDA)
             + len(CASOS_SEM_PESO) + len(CASOS_MOEDA) + len(CASOS_FAIXA) + len(CASOS_ITEM) + 6)
    print(f"\n{total - falhas}/{total} casos passaram")
    if falhas:
        sys.exit(1)

if __name__ == "__main__":
    main()
