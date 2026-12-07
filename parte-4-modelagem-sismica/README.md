# Alveo U50: modelagem sísmica 2D em três placas

Um exemplo avançado, do kernel ao resultado: a propagação de uma onda acústica 2D por diferenças finitas, com a grade dividida entre as três placas e as bordas trocadas pelo programa de servidor em Python a cada passo de tempo. Supõe as partes [I](../parte-1-gerar-o-xclbin/README.md) e [II](../parte-2-programar-e-rodar-na-u50/README.md).

Seções:

1. [O que o exemplo simula](#o-que-o-exemplo-simula)
2. [O kernel](#o-kernel)
3. [Gerar o `.xclbin`](#gerar-o-xclbin)
4. [O programa de servidor](#o-programa-de-servidor)
5. [Rodar e interpretar a saída](#rodar-e-interpretar-a-saida)
6. [Sem placa: emulação com três placas](#sem-placa-emulacao-com-tres-placas)

Arquivos desta pasta, em [`src/`](src/): [`krnl_onda.cpp`](src/krnl_onda.cpp), o kernel, um passo de tempo numa faixa da grade; [`onda3.py`](src/onda3.py), o programa de servidor em pyxrt, que divide a grade, roda os passos, troca as bordas, confere e grava a imagem; [`pgm_para_png.py`](src/pgm_para_png.py), que converte a imagem do campo final para PNG, marcando as fronteiras entre as faixas. Não é preciso instalar nada: o exemplo só usa o que o `fpga0` já tem, e os dois programas são Python puro, sem numpy. Tudo o que está nesta página foi executado no `fpga0`.

## O que o exemplo simula

A equação da onda acústica, discretizada com ordem 8 no espaço (4 vizinhos de cada lado, como num código de RTM) e ordem 2 no tempo:

```text
p_novo = 2 p_atual - p_anterior + c * laplaciano(p_atual) + fonte[t] no ponto da fonte,   c = (v dt / h)²
```

A grade tem n × n pontos a cada 10 m, o passo de tempo é de 2 ms, e o meio tem duas camadas: 1500 m/s acima de 60 % da altura e 2250 m/s abaixo. A fonte é um pulso de Ricker de 10 Hz no centro. As bordas da grade são fixas (sem camada absorvente), então a onda reflete nos limites.

Cada placa calcula uma faixa de linhas. Como cada ponto precisa de 4 vizinhos acima e 4 abaixo, a faixa carrega 4 linhas de borda em cada lado, que pertencem à faixa vizinha. Depois de cada passo, o servidor lê as 4 linhas internas da beirada de cada faixa e as grava na borda da vizinha (por fronteira: duas leituras da placa, duas escritas). Essa troca de bordas é a comunicação que a multiplicação de matrizes não tinha: as placas não se falam diretamente, então tudo passa pela memória do servidor, pelo PCIe, e o exemplo mede quanto isso custa. Com o parâmetro `k`, a troca acontece só a cada `k` passos, com bordas de 4k linhas e os dois campos (atual e anterior): menos trocas, mas cada placa refaz contas na borda, cuja parte válida encolhe 4 linhas por passo até a troca seguinte.

![Campo de pressão final na grade de 2048 × 2048, calculado em três placas](img/onda_2048.png)

A figura é o campo final da grade de 2048 × 2048 em três placas, com as fronteiras entre as faixas tracejadas e a interface entre as camadas pontilhada: a frente circular na camada de cima, a onda transmitida mais longe na de baixo, a reflexão na interface, e nada de diferente onde a frente cruza as fronteiras entre as placas.

## O kernel

O [`krnl_onda.cpp`](src/krnl_onda.cpp) calcula um ponto por ciclo de relógio: o laço `colunas` tem `PIPELINE II = 1` e, a cada ciclo, lê um ponto de `p_atu`, um de `p_ant` e um de `c`, e produz um ponto de `p_nov`. Cada linha da memória entra uma vez só: as últimas 9 linhas de `p_atu` ficam guardadas no chip (`lb`, uma memória por linha), e uma janela de 9 × 9 (`jan`) desliza pela linha, com o ponto calculado no centro, 4 colunas atrás da coluna lida; `ant` e `cc` atrasam `p_ant` e `c` pelo mesmo tanto. A linha calculada vai para a HBM durante a linha seguinte (`sai`, duas linhas que se revezam), para leituras e escritas da memória não concorrerem em rajadas. Os pragmas `DEPENDENCE ... false` em `lb` e `sai` dizem ao HLS que, no mesmo ciclo, a leitura e a escrita nunca caem no mesmo endereço; quem confirma que isso é verdade é a simulação do circuito (`hw_emu`), não a `sw_emu`. A fonte vem de um buffer na placa (`fonte[t]`, com o índice do passo como argumento), e não de um argumento `float`, porque o pyxrt só passa escalares inteiros. São calculadas as linhas 4 a M − 5 da faixa (as 4 primeiras e as 4 últimas são as bordas que o servidor troca, ou a borda fixa do domínio), e as 4 primeiras e as 4 últimas colunas saem zeradas; N vai até 4096, o tamanho das memórias de linha, e M é livre. Na síntese: II = 1, relógio estimado de 411 MHz (alvo 300 MHz), 66 DSPs, 18 mil LUTs, 26 mil FFs e 11 URAMs; o pico é de 300 milhões de pontos por segundo por placa.

## Gerar o `.xclbin`

Os comandos são os da [multiplicação de matrizes](../parte-3-multiplicacao-de-matrizes/README.md#gerar-o-xclbin), com os nomes trocados:

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-4-modelagem-sismica/build_hw
cd ~/FPGA_test/parte-4-modelagem-sismica/build_hw
v++ -c -t hw --platform $PLAT -k krnl_onda -o krnl_onda.xo ../src/krnl_onda.cpp
setsid nohup v++ -l -t hw --platform $PLAT --jobs 32 -o onda.xclbin krnl_onda.xo > link.log 2>&1 < /dev/null &
```

No `fpga0`, o `v++ -c` levou 1 min 10 s, e a ligação, 1 h 02 min; o relógio do kernel ficou em 300 MHz sem redução. A ligação deu certo se o `link.log` termina em *Total elapsed time*, sem nenhuma linha com `ERROR`, e o `onda.xclbin` existe. Na máquina pessoal, os comandos são os mesmos, com o `settings64.sh` da sua instalação e `--jobs 4`.

## O programa de servidor

O [`onda3.py`](src/onda3.py) é o mais longo dos programas dos tutoriais, porque faz a troca de bordas e a conferência. A classe `Faixa` é a parte da grade que fica numa placa: os três campos (anterior, atual, novo), `c` e a série da fonte, em buffers da placa, com bordas de 4 linhas nos limites do domínio e de 4k nas fronteiras entre faixas; `passo` dá a partida no kernel sem esperar, e `gira` faz os três buffers se revezarem sem copiar nada. As funções `copia` e `troca` são a comunicação: por fronteira, as `h` linhas do fim do interior da faixa de cima vão para a borda de cima da faixa de baixo, e as `h` primeiras do interior da de baixo vão para a borda de baixo da de cima, cada cópia feita com um `bo.sync` parcial da placa de origem para o servidor e outro para a placa de destino. O `sync_parcial` divide cada cópia na fronteira de 4 KB, porque na `hw_emu` do XRT 2.18 um `sync` parcial que começa no meio de uma página e passa para a seguinte só copia o pedaço da primeira, sem aviso. `simula` corta a grade em faixas de tamanhos quase iguais, roda os passos (partida em todas as placas, espera por todas, giro, troca a cada k passos), mede o tempo de kernel separado do de troca e junta as faixas no campo final; `referencia_cpu` refaz a conta em Python puro, com precisão dupla, só para grades pequenas. O `main` roda numa placa, depois em todas com troca a cada passo e, se k > 1, também a cada k passos: o campo de três placas tem de ser **idêntico bit a bit** ao de uma placa, e essa é a conferência de que a troca de bordas está certa. O campo final vai para `onda_<n>.pgm`.

<a id="rodar-e-interpretar-a-saida" name="rodar-e-interpretar-a-saida"></a>

## Rodar e interpretar a saída

No `fpga0`:

```bash
source /opt/xilinx/xrt/setup.sh
cd ~/FPGA_test/parte-4-modelagem-sismica
python3 src/onda3.py build_hw/onda.xclbin 2048 1536 4 0000:81:00.1,0000:a1:00.1,0000:e2:00.1
```

Os argumentos são o `.xclbin`, o lado da grade (64 a 3072), o número de passos (padrão 0,75 n, o bastante para a onda atravessar as fronteiras das três faixas), o `k` e as placas. O n vai até 3072 porque, sem um arquivo de conectividade, todos os buffers ficam no banco `HBM[0]` (256 MB), e a rodada de uma placa guarda quatro matrizes n × n.

A saída com n = 2048:

```text
xclbin  : /home/<usuário>/FPGA_test/parte-4-modelagem-sismica/build_hw/onda.xclbin, carregado em 3 placa(s) em 0.1 s
placas  : 0000:81:00.1, 0000:a1:00.1, 0000:e2:00.1
grade   : 2048 x 2048 pontos de 10 m, 1536 passos de 2 ms, fonte de 10 Hz em (1024, 1024), 1500 m/s acima da linha 1228 e 2250 m/s abaixo

1 placa (linhas 2040)
  26.37 s no total: kernel 26.28 s (243 Mpontos/s)

3 placas, troca a cada passo (linhas 680 + 680 + 680)
  9.76 s no total: kernel 9.15 s (698 Mpontos/s), trocas 0.53 s (1536 trocas, 0.35 ms cada)
  aceleração 2.70x; campo final idêntico ao de 1 placa

3 placas, troca a cada 4 passos (linhas 680 + 680 + 680)
  9.89 s no total: kernel 9.34 s (684 Mpontos/s), trocas 0.48 s (384 trocas, 1.25 ms cada)
  aceleração 2.66x; campo final idêntico ao de 1 placa

maior |p| no fim: 0.3083
imagem  : onda_2048.pgm
TESTE PASSOU
```

Como ler:

- **Linhas**: as linhas internas de cada faixa (680 + 680 + 680; as bordas não contam).
- **Kernel e trocas**: o tempo de kernel é a soma, sobre os passos, do tempo entre a partida e o fim do passo mais lento; o de trocas é o das cópias pelo servidor. `Mpontos/s` conta só os pontos calculados.
- **Aceleração**: tempo total de uma placa dividido pelo de três.
- **Idêntico ao de 1 placa**: a conferência principal. Se a troca de bordas tivesse um erro, o campo de três placas divergiria do de uma; num controle feito de propósito sem troca, 7 744 dos 9 216 pontos de uma grade de 96 × 96 saíram diferentes e o teste falhou.
- **CPU**: em grades pequenas (até 128 com 200 passos), aparece a diferença para a conta em precisão dupla na CPU: 7,6 × 10⁻⁶, o arredondamento de `float`.
- **TESTE PASSOU** e código de saída 0.

Os quatro tamanhos medidos, tempo total do laço de tempo (kernel mais trocas):

| n (passos) | 1 placa | 3 placas, troca a cada passo | 3 placas, troca a cada 4 passos |
|---|---|---|---|
| 128 (200) | 0,03 s | 0,08 s (0,44×); trocas de 0,18 ms | 0,08 s com k = 2 (0,40×) |
| 512 (384) | 0,47 s | 0,28 s (1,67×); trocas de 0,19 ms | 0,27 s (1,76×) |
| 1024 (768) | 3,45 s | 1,45 s (2,37×); trocas de 0,23 ms | 1,46 s (2,36×) |
| 2048 (1536) | 26,4 s | 9,76 s (2,70×); trocas de 0,35 ms | 9,89 s (2,66×) |

O que os números mostram: a troca de bordas custa de 0,2 a 0,35 ms por passo, quase fixo (quatro cópias de quatro linhas pelo servidor, oito `sync`), enquanto o cálculo por passo cresce com a grade. Por isso a aceleração vai de 0,44× na grade pequena, onde a troca domina, a 2,70× na grande, onde ela é 5 % do tempo. Trocar a cada 4 passos leva os dois campos e bordas 4 vezes mais largas: 8 vezes mais dados por troca, 2 vezes mais por passo, e mais conta repetida; só compensou com n = 512, onde cada cópia é pequena e o custo fixo de cada `sync` pesa mais que o volume. Uma placa calcula 243 milhões de pontos por segundo com n = 2048 (81 % do pico) e menos em grades pequenas (89 com 128), porque o custo fixo de dar a partida no kernel a cada passo pesa mais.

Para ver o campo, converta o PGM com o [`pgm_para_png.py`](src/pgm_para_png.py), que marca as fronteiras entre as faixas e a interface:

```bash
python3 src/pgm_para_png.py onda_2048.pgm onda_2048.png 2
```

<a id="sem-placa-emulacao-com-tres-placas" name="sem-placa-emulacao-com-tres-placas"></a>

## Sem placa: emulação com três placas

Como na [multiplicação de matrizes](../parte-3-multiplicacao-de-matrizes/README.md#sem-placa-emulacao-com-tres-placas), os comandos com `-t sw_emu` e o `emconfigutil --nd 3` geram o `.xclbin` de emulação e três placas emuladas (para a `hw_emu`, troque `sw_emu` por `hw_emu` em todos os comandos):

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
source /opt/xilinx/xrt/setup.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-4-modelagem-sismica/build_sw_emu
cd ~/FPGA_test/parte-4-modelagem-sismica/build_sw_emu
v++ -c -t sw_emu --platform $PLAT -k krnl_onda -o krnl_onda.xo ../src/krnl_onda.cpp
v++ -l -t sw_emu --platform $PLAT -o onda.xclbin krnl_onda.xo
emconfigutil --platform $PLAT --nd 3 --od .
cd ..
export XCL_EMULATION_MODE=sw_emu
export EMCONFIG_PATH=$PWD/build_sw_emu
python3 src/onda3.py build_sw_emu/onda.xclbin 128 200 2
```

Na `sw_emu`, n = 128 (k = 1 e 2) e n = 96 (k = 1 e 3) com 200 passos deram campos idênticos ao de uma placa e diferença de 8 × 10⁻⁶ para a CPU. Na `hw_emu`, n = 64 com 8 passos levou 4 min e passou com k = 1 e k = 2.

> **Nota.** Foi na `hw_emu` que apareceu o defeito do `sync` parcial que cruza uma página de 4 KB: a primeira versão do programa passava na `sw_emu`, que não emula as cópias entre servidor e placa (a memória dos dois é a mesma), e falhava na `hw_emu` com k = 2. Um erro de cópia só aparece na `hw_emu` ou na placa.
