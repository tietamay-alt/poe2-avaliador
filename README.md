# PoE2 avaliador

Passa o mouse num item do **Path of Exile 2**, aperta um atalho e ele te diz **quanto vale**, se é **lixo ou luxo** e se **vale trocar** pelo que tu está usando. Feito ao vivo na live do [Tieta May](https://www.youtube.com/@TietaMay).

> Não é afiliado nem apoiado pela Grinding Gear Games. Não mexe no jogo nem na memória dele: lê só o texto do item que tu copia e, em algumas telas, uma foto da tela quando tu aperta a tecla.

## Comandos (no jogo, com o mouse em cima do item)

| Atalho | O que faz |
|---|---|
| **Ctrl+Alt+C** | Avalia o item: preço, se vale vender, mods bons (★ tier alto) e espaços livres de prefixo/sufixo. Clicar na janelinha abre o trade. |
| **Ctrl+C** | Igual, sem os tiers dos mods (o Ctrl+D do Exiled Exchange também funciona). Na lista do Currency Exchange, onde o jogo não copia, ele lê o nome no balão e mostra o preço de 1. |
| **Ctrl+Alt+E** | Marca o item embaixo do mouse como **o que tu está usando** naquele encaixe. Depois, todo Ctrl+Alt+C de peça igual diz **VALE TROCAR / PARECIDO / NÃO TROCA**. |
| **Ctrl+C de novo** no mesmo item | Se ele ficou só com a estimativa, pesquisa no trade. A conta do craft (chance, custo e receita) está desligada nesta versão: falta acertar a fonte das chances. |
| **Ctrl+Alt+I** | Com o inventário ou o baú aberto: põe o preço em cima de cada moeda e soma tudo. |
| **Ctrl+Alt+I no Ritual** | Com a janela *Favours* aberta: põe o preço em cada Omen, moeda e **item único** (reconhecido pelo desenho). Lixeira = não vale o Tribute; **?** = sem certeza, dá Ctrl+C nele. Depois do reroll, aperta de novo. |
| **Ctrl+Alt+M** | Troca o modo do Ctrl+Alt+I: *mouse* (passa o mouse e ele lê sozinho) ou *tecla* (uma leitura por toque). |
| **Ctrl+Alt+P** | Telas de escolha (Runeshape, recompensas): lê as opções e mostra o preço de cada uma. |

A lista de tudo que tu avaliou fica em **http://127.0.0.1:8770**, com os comandos no topo.

**Cores da janelinha:** cinza = comum · azul = vende (3 ex+) · amarelo = bom (20 ex+) · laranja = tem bala (1 divine+).
Os preços vêm sempre em divine ou exalted **inteiro**, que é como se vende de verdade no jogo.

## Novidades (01/01/2027)

- **Waystone:** o Ctrl+C mostra o quanto ela rende de drop (Item Rarity, Pack Size, Monster Rarity) e para que serve: chefe, Ritual, Vaal Orb ou mapa comum. Sem preço e sem gastar busca no trade.
- **Resposta na hora:** rara mostra PARECE BARATO / BOM / CARO enquanto o trade não confirma, depois que o programa aprende com uns 200 itens teus (precisa do numpy: `py -m pip install numpy`).
- **Trava menos:** para antes do limite de buscas do site (antes vinham pausas de 10 minutos) e gasta uma busca só em armadura, anel, amuleto e cinto.
- **Busca com filtros demais** emagrece sozinha em vez de dar erro.
- **Preço mais certo** em joias, amuletos, únicos e armas com +nível de habilidade.

## Novidades (27/12/2026)

- **Armadura rara com preço mais certo:** a vida que vem em duas linhas agora é somada, e no fim ele procura peças quase iguais à tua (implícito, nível do item, fraturado).
- **Preço de quem vende de verdade:** quando a busca é de peça quase igual, vale o começo da lista, não o meio.
- **Item limpo vale mais:** raro sem craft nenhum é avisado, porque quem compra ainda pode craftar em cima.
- **Notas dos atributos revistas** com 750 itens raros do trade.
- **Janelinha:** uma linha por prefixo/sufixo, com o tier, e mostra tudo que entrou no preço.

## Instalar (Windows)

**O que precisa:** Windows, Python 3.10 ou mais novo, internet e o jogo de preferência em **janela sem bordas**. Não precisa instalar mais nada: ele usa só o que vem com o Python.

1. Instala o **Python**: https://www.python.org/downloads/ (na primeira tela, marca **"Add Python to PATH"**).
2. Baixa este projeto: botão verde **Code > Download ZIP** e **extrai** numa pasta (não abre de dentro do ZIP).
3. Dá dois cliques em **`INICIAR avaliador.bat`**. Ele fica rodando escondido, sem janela. Para ver a lista, abre http://127.0.0.1:8770 no navegador.
4. **Troca a liga (não pula este passo).** Abre `dados/perfil.json` no Bloco de Notas (o arquivo aparece depois da 1ª vez que tu abre o programa), muda a linha da liga e salva:

   ```json
   "liga": "Conquerors of Wraeclast",
   ```

   Escreve o nome igual ao do trade, com as aspas e a vírgula.
5. **Fecha e abre de novo** para a liga valer: no Gerenciador de Tarefas (Ctrl+Shift+Esc), aba *Detalhes*, finaliza o `pythonw.exe` e clica no `INICIAR avaliador.bat` outra vez. Reiniciar o PC também serve. Só clicar de novo no INICIAR **não** troca a liga, porque o programa antigo continua aberto.

> **Preço saindo todo errado?** É a liga. Ele começa na **Standard**, onde o dinheiro vale outra coisa: em 27/12/2026 o divine estava em uns 24 exalted lá e uns 395 na Conquerors of Wraeclast.

**Opcional, no mesmo arquivo:** ele vem de exemplo com uma build de arco. Para ele saber o que serve para ti, muda `"classes_usaveis"` (tipos de item que tu usa), `"palavras_boas"` (atributos que tu procura, em inglês) e `"atributos"` (tua força, destreza e inteligência). O preço funciona sem mexer nisso.

### Já tinha uma versão antiga?
1. Fecha o avaliador (passo 5 acima).
2. Baixa o ZIP novo e extrai em outra pasta.
3. Copia o `dados/perfil.json` da pasta antiga para a `dados` da nova, para não perder a liga.
4. Abre pelo `INICIAR avaliador.bat` da pasta nova.

### Não funcionou?
| O que acontece | O que fazer |
|---|---|
| "Python nao encontrado" | Instala o Python de novo marcando **"Add Python to PATH"**. |
| Aperta o atalho e nada aparece | Abre http://127.0.0.1:8770. Se a página não abrir, o avaliador não está rodando. Se abrir, põe o jogo em janela sem bordas. |
| Preço muito fora | Confere a **liga** (passos 4 e 5). |
| Aparece pausa no trade | É o limite de consultas do site. Espera uns minutos. |
| Outro erro | Olha o fim do arquivo `dados/avaliador.log`. |

### De onde vêm os preços
- Moedas, runas, essências, gemas: [poe2scout](https://poe2scout.com).
- Únicas e raras: o trade oficial (anônimo, sem login), só anúncios de **compra imediata**.

O trade tem limite de consultas por IP. Se tu usa junto o Exiled Exchange ou o PoE Overlay, o limite é dividido entre eles. Se aparecer pausa, espera uns minutos.

### O nível do personagem
Vem do `Client.txt` do jogo, achado sozinho nas pastas comuns da Steam. Se o teu jogo está em outro lugar, coloca o caminho em `"client_txt"` no `dados/perfil.json`.

### Opcional: "vale trocar?" pelo Path of Building
Para comparar pelo **DPS de verdade** (árvore, ascendência, suportes), coloca o [Path of Building PoE2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) na pasta `pob/pob-poe2` e importa o teu personagem nele (Import/Export Build > Character import > Save). Sem isso o avaliador compara pelos números do item (vida, resistência, dano da arma).

### Leitura da tela (Ctrl+Alt+I)
Ele reconhece as moedas pelo desenho. Os moldes em `dados/moldes` são de uma tela 1920x1080. Se o teu jogo usa outra resolução, dá Ctrl+Alt+C numa moeda que ele aprende o desenho da tua tela.

## Jogo em português

Funciona com o jogo em inglês ou em português (pt-BR). Em português, o texto que o jogo copia é traduzido para o inglês antes da avaliação, com o dicionário `dados/traducao_pt.json` (nomes de itens do [Exiled Exchange 2](https://github.com/Kvan7/Exiled-Exchange-2), licença MIT, e os atributos do trade oficial em português). Para refazer o dicionário depois de um patch: `python ferramentas/gerar_traducao_pt.py <items.ndjson pt do EE2> <stats pt do trade>`.

## Licença
MIT: pode usar, mudar e compartilhar.
