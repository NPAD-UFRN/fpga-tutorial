# Alveo U50: rastreamento de cantos em vídeo com o `cornertracker`

Um exemplo avançado da biblioteca Vitis Vision, do kernel ao resultado: a detecção de cantos e o seu rastreamento por fluxo óptico em quadros de vídeo 1920 × 1080, com um programa de servidor em Python escrito para este tutorial. Supõe as partes [I](../parte-1-gerar-o-xclbin/README.md) e [II](../parte-2-programar-e-rodar-na-u50/README.md).

Seções:

1. [O que o exemplo faz](#o-que-o-exemplo-faz)
2. [Preparar o ambiente](#preparar-o-ambiente)
3. [Os kernels](#os-kernels)
4. [Gerar o `.xclbin`](#gerar-o-xclbin)
5. [O programa de servidor em Python](#o-programa-de-servidor-em-python)
6. [Rodar e interpretar a saída](#rodar-e-interpretar-a-saida)
7. [Limites](#limites)

O `cornertracker` não é um kernel escrito para o tutorial: é um dos exemplos prontos da biblioteca Vitis Vision da AMD, compilado para a U50 e usado com um programa de servidor em Python. Ele mostra como aproveitar uma biblioteca de kernels prontos, como um `.xclbin` com **quatro kernels** é usado em sequência, e como fica a programação quando os dados são imagens: 31 chamadas de kernel para cada par de quadros. O exemplo detecta cantos num quadro de vídeo e os acompanha até o quadro seguinte. É visão computacional clássica, determinística: o detector de Harris (1988) e o fluxo óptico de Lucas e Kanade (1981).

Arquivos desta pasta, em [`src/`](src/): [`host_cornertracker.py`](src/host_cornertracker.py), o programa de servidor em pyxrt, em Python puro; [`jobs.cfg`](src/jobs.cfg), a configuração da ligação (16 sínteses em paralelo), passada ao `Makefile` da biblioteca; [`kernels/`](src/kernels/), uma cópia dos arquivos dos quatro kernels e da configuração deles, só para leitura (licença Apache 2.0; a compilação usa os da biblioteca clonada). Os quadros do vídeo são extraídos em [Rodar e interpretar a saída](#rodar-e-interpretar-a-saida). Tudo o que está nesta página foi executado no `fpga0`.

## O que o exemplo faz

Para cada par de quadros, os quatro kernels rodam em sequência:

| Ordem | Kernel | O que faz | Chamadas por par |
|---|---|---|---|
| 1 | `cornerTracker` | Detector de Harris no quadro de partida: marca os pontos onde o brilho muda em duas direções (quinas de prédios, de carros, de placas) e devolve a lista deles. | 1 (só quando a lista é iniciada ou refeita) |
| 2 | `pyr_down_accel` | Reduz os dois quadros à metade, montando uma pirâmide de 5 níveis (1920 × 1080 até 120 × 68). | 4 |
| 3 | `pyr_dense_optical_flow_accel` | Fluxo óptico denso: o deslocamento de **cada pixel** entre os dois quadros, do nível mais reduzido ao original, 5 iterações por nível. | 25 |
| 4 | `cornerupdate_accel` | Move cada canto pelo fluxo interpolado na sua posição, guardada com 1/32 de pixel; descarta os que saem da imagem. | 1 |

A pirâmide existe porque o método de Lucas e Kanade só mede deslocamentos de um ou dois pixels: no nível mais reduzido, um movimento de 30 pixels vira 2, e a estimativa é refinada nível a nível. As iterações refinam a aproximação linear do método. A lista de cantos é detectada no primeiro quadro e, nos pares seguintes, vem do rastreamento; de tempos em tempos ela é refeita, porque cantos se perdem e objetos novos entram na cena.

Os parâmetros são fixados na compilação, em [`src/kernels/xf_config_params.h`](src/kernels/xf_config_params.h) (cada kernel ainda tem o seu cabeçalho de portas e tipos: [`xf_corner_tracker_accel_config.h`](src/kernels/xf_corner_tracker_accel_config.h), [`xf_pyr_down_accel_config.h`](src/kernels/xf_pyr_down_accel_config.h) e [`xf_pyr_dense_optical_flow_accel_config.h`](src/kernels/xf_pyr_dense_optical_flow_accel_config.h)):

| Parâmetro | Valor | Efeito |
|---|---|---|
| `HEIGHT`, `WIDTH` | 1080, 1920 | Tamanho máximo dos quadros; o `.xclbin` só serve para quadros até este tamanho. |
| `NUM_LEVELS`, `NUM_ITERATIONS` | 5, 5 | Níveis da pirâmide e iterações do fluxo por nível: 25 chamadas por par. |
| `WINSIZE_OFLOW` | 11 | Janela de 11 × 11 pixels do fluxo óptico. |
| `FILTER_WIDTH`, `BLOCK_WIDTH`, `NMS_RADIUS` | 3, 3, 1 | O Harris: gradiente 3 × 3, janela 3 × 3 e supressão de não máximos de raio 1 (k = 0,04 no kernel). |
| `MAXCORNERS` | 10000 | Tamanho das listas de cantos. |
| `TYPE_FLOW_WIDTH`, `TYPE_FLOW_INT` | 16, 10 | Cada componente do fluxo em ponto fixo de 16 bits, 6 de fração (1/64 de pixel). |
| `XF_NPPC1` | 1 pixel por ciclo | A 300 MHz, um quadro de 1080p leva 6,9 ms em cada kernel que o percorre. |

## Preparar o ambiente

Este é o único exemplo que precisa de algo além do que o `fpga0` já tem: a biblioteca Vitis Vision, com os kernels e o `Makefile` que os compila, e um ambiente conda com o OpenCV e o `ffmpeg`. O `fpga0` não tem internet, então os dois são instalados pelo login, que tem internet e compartilha a *home* com o `fpga0`. O programa de servidor em Python não precisa de nada disso, só do XRT e do Python do sistema.

O login limita cada usuário a 320 processos e *threads* (`ulimit -u`), e programas que abrem muitas *threads* falham; por isso os comandos desta página usam `git -c index.threads=1` e `ffmpeg -threads 1`.

### A biblioteca Vitis Vision

O repositório inteiro das Vitis Libraries é grande; o clone parcial abaixo, no login, traz só a parte de visão usada pelo exemplo (370 MB), em `~/Vitis_Libraries`, a pasta que os comandos desta página usam:

```bash
cd ~
git -c index.threads=1 clone --depth 1 --filter=blob:none --sparse -b 2024.2 https://github.com/Xilinx/Vitis_Libraries.git
cd Vitis_Libraries
git -c index.threads=1 sparse-checkout set vision/L1 vision/L3 vision/ext vision/data
```

O ramo `2024.2` é o da versão do Vitis instalada no `fpga0`. Sem o `index.threads=1`, o `git` para com `unable to create threaded lstat`. A pasta `vision/data` traz o vídeo de onde saem os quadros.

### OpenCV e `ffmpeg`: um ambiente conda no login

O `Makefile` da biblioteca exige as variáveis `OPENCV_INCLUDE` e `OPENCV_LIB` até para compilar só os kernels, embora eles não usem o OpenCV; o OpenCV também serve ao programa de servidor em C++ da biblioteca, que é opcional. O `ffmpeg` vem junto e extrai os quadros do vídeo. O ambiente é criado no login, com o `conda` do sistema, e fica em `~/.conda/envs/vision` (o nome `vision` é o que os comandos desta página usam):

```bash
conda create -y -n vision --override-channels -c conda-forge "libopencv=4.13.*=headless*"
```

O `--override-channels -c conda-forge` evita o canal `defaults`, cujos termos de uso o `conda` do NPAD não tem aceitos. O ambiente ocupa 916 MB, com o OpenCV 4.13 sem interface gráfica e o `ffmpeg`. O `fpga0` não tem o comando `conda`, mas enxerga o ambiente pela *home*: os comandos desta página chamam os arquivos dele pelo caminho.

## Os kernels

Os arquivos dos kernels, em `vision/L3/examples/cornertracker` na biblioteca (cópia em [`src/kernels/`](src/kernels/)), são finos: declaram as portas e chamam a função da biblioteca, que está nos cabeçalhos `L1/include/` da Vitis Vision ([github.com/Xilinx/Vitis_Libraries](https://github.com/Xilinx/Vitis_Libraries/tree/2024.2/vision), ramo `2024.2`). No [`xf_corner_tracker_accel.cpp`](src/kernels/xf_corner_tracker_accel.cpp), o do Harris, as imagens chegam por ponteiros `ap_uint<32>*` (cada palavra de 32 bits traz 4 pixels de 8 bits, lidos em rajada pela porta `m_axi`), `Array2xfMat` converte a rajada num fluxo de pixels e `#pragma HLS DATAFLOW` faz as etapas trabalharem em cadeia, pixel a pixel; o buffer `params` entra com o limiar e a ordem de redetectar e sai com o número de cantos achados, e os escalares são registradores `s_axilite`, como o `n` do kernel de Fibonacci. [`HarrisImg.hpp`](src/kernels/HarrisImg.hpp) encadeia `cornerHarris` (a imagem de resposta, com um pixel marcado em cada canto) e `cornersImgToList` (a lista de posições). Os outros três têm a mesma forma: [`pyr_down_accel`](src/kernels/xf_pyr_down_accel.cpp) reduz os dois quadros de uma vez; [`pyr_dense_optical_flow_accel`](src/kernels/xf_pyr_dense_optical_flow_accel.cpp) recebe os dois quadros de um nível e o fluxo da chamada anterior (que ele amplia na troca de nível) e grava o fluxo novo, guardando 50 linhas do segundo quadro no chip para ler cada pixel deslocado; [`cornerupdate_accel`](src/kernels/xf_cornerupdate_accel.cpp) lê a lista de cantos (posições inteiras, vindas do Harris, ou com fração, vindas da atualização anterior), interpola o fluxo nos quatro vizinhos de cada canto e grava as listas atualizadas, marcando no bit 42 os cantos que saíram da imagem. A síntese dos quatro juntos ocupa 57,5 mil LUTs (7,9 % do que a plataforma deixa), 165 BRAMs (14 %) e 138 DSPs (2,3 %), dois terços do fluxo óptico; o relógio de 300 MHz fechou.

## Gerar o `.xclbin`

A biblioteca traz, para cada exemplo, um `Makefile` que compila os kernels (`make xclbin`) e o programa de servidor em C++ (`make host`); para a U50, basta apontar a plataforma. As variáveis `OPENCV_INCLUDE` e `OPENCV_LIB` apontam para o [ambiente conda](#opencv-e-ffmpeg-um-ambiente-conda-no-login), porque o `check_env` do `Makefile` as exige para qualquer alvo, e a ligação usa o [`jobs.cfg`](src/jobs.cfg) desta pasta (`[vivado]` e `synth.jobs=16`: 16 sínteses em paralelo). No `fpga0`, com a compilação em segundo plano:

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
source /opt/xilinx/xrt/setup.sh
export OPENCV_INCLUDE=$HOME/.conda/envs/vision/include/opencv4
export OPENCV_LIB=$HOME/.conda/envs/vision/lib
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
cd ~/Vitis_Libraries/vision/L3/examples/cornertracker
setsid nohup make xclbin TARGET=hw PLATFORM=$PLAT EXTRA_VPP_FLAGS="--config $HOME/FPGA_test/parte-5-cornertracker/src/jobs.cfg" > compila.log 2>&1 < /dev/null &
```

No `fpga0`, a compilação levou 2 h 09 min: 12 min para os quatro kernels (`v++ -c`, um por um) e 1 h 58 min para a ligação. Terminou bem se o `compila.log` acaba em *Total elapsed time*, sem nenhuma linha com `ERROR`. O resultado é `build_dir.hw.xilinx_u50_gen3x16_xdma_5_202210_1/krnl_cornertracker.xclbin`, de 35 MB, com os quatro kernels, todos com os argumentos no banco `HBM[0]`. Os alvos `sw_emu` e `hw_emu` existem no `Makefile` da biblioteca (`make run TARGET=sw_emu` roda o programa em C++ na emulação), mas não foram usados neste tutorial.

> **Nota.** O programa de servidor em C++ da biblioteca, opcional, compila no mesmo terminal com `make host TARGET=hw PLATFORM=$PLAT` e precisa do OpenCV do ambiente conda; o programa em Python abaixo não precisa dele nem de numpy. Para rodá-lo no `fpga0`, o OpenCV do ambiente tem de estar no `LD_LIBRARY_PATH`, e aí o carregador OpenCL que o programa encontra é o do ambiente, que só procura placas no `vendors` do próprio ambiente, vazio: defina `OCL_ICD_VENDORS=/etc/OpenCL/vendors` para ele achar o XRT.

## O programa de servidor em Python

O [`host_cornertracker.py`](src/host_cornertracker.py) faz o que o programa em C++ da biblioteca faz, com o pyxrt: lê os quadros em PGM (tons de cinza, 8 bits), roda os quatro kernels para cada par e grava um PNG com os cantos, tudo em Python puro, porque o Python do `fpga0` não tem numpy nem OpenCV; as chamadas do pyxrt estão numeradas nos comentários. Os quatro kernels vêm do mesmo `.xclbin` (`pyxrt.kernel` quatro vezes, com o mesmo UUID e um nome por kernel), e os buffers são os dois quadros em cinco níveis cada, dois buffers de fluxo que se revezam, as duas listas de cantos e `params`, todos no banco `HBM[0]`; os de fluxo têm uma linha a mais, zerada, porque o kernel de atualização lê os vizinhos de baixo de cada canto sem conferir se está na última linha. Como o pyxrt 2.18 só escreve escalares inteiros e o `scale_in` do fluxo é `float`, o programa passa os 32 bits do `float` como um inteiro (`bits_de_float`), já que o registrador é o mesmo. A ordem das chamadas é a do programa em C++: Harris só quando a lista é (re)iniciada, quatro reduções da pirâmide, 25 chamadas do fluxo do nível 4 ao 0, e a atualização, cada uma esperando a anterior, porque lê o que ela gravou; a primeira chamada do fluxo parte de um buffer sempre zerado (`fluxo_zero`), porque, mesmo com `init_flag`, o kernel usa o que lê nela, e reaproveitar o buffer do par anterior fazia os cantos divergirem do C++ a partir do segundo par. Com os cinco quadros do teste da própria biblioteca (256 × 144), o programa produziu, nos quatro pares, exatamente os mesmos cantos que o programa em C++.

<a id="rodar-e-interpretar-a-saida" name="rodar-e-interpretar-a-saida"></a>

## Rodar e interpretar a saída

Os quadros vêm do vídeo de exemplo da biblioteca, `vision/data/cornerTrack.mp4`: uma rua vista do alto com a câmera parada, em 3840 × 2160 e 30 quadros por segundo. Como os kernels aceitam no máximo 1920 × 1080, o vídeo é reduzido na extração. Os pares deste tutorial são os quadros 30, 105, 180 e 255 (1 s, 3,5 s, 6 s e 8,5 s), cada um com o quadro **3 posições adiante** (0,1 s), para o deslocamento ficar visível; com quadros consecutivos o rastreamento funciona igual, com deslocamentos três vezes menores.

A extração é feita no login, com o `ffmpeg` do [ambiente conda](#opencv-e-ffmpeg-um-ambiente-conda-no-login) e uma *thread* só, numa pasta `quadros/` dentro da pasta da parte; os comandos abaixo extraem os quadros 180 e 183:

```bash
mkdir -p ~/FPGA_test/parte-5-cornertracker/quadros
cd ~/FPGA_test/parte-5-cornertracker/quadros
~/.conda/envs/vision/bin/ffmpeg -threads 1 -i ~/Vitis_Libraries/vision/data/cornerTrack.mp4 -vf "select=eq(n\,180),scale=1920:1080" -fps_mode passthrough -frames:v 1 -pix_fmt gray q180.pgm
~/.conda/envs/vision/bin/ffmpeg -threads 1 -i ~/Vitis_Libraries/vision/data/cornerTrack.mp4 -vf "select=eq(n\,183),scale=1920:1080" -fps_mode passthrough -frames:v 1 -pix_fmt gray q183.pgm
```

Para os outros pares e para a sequência mais abaixo, repita trocando o número no filtro e no nome do arquivo (30, 33, 105, 108, 255, 258, 186, 189 e 192); para rodar outro par, troque também os nomes no comando abaixo.

No `fpga0`, depois do `setup.sh` do XRT:

```bash
cd ~/FPGA_test/parte-5-cornertracker
python3 src/host_cornertracker.py ~/Vitis_Libraries/vision/L3/examples/cornertracker/build_dir.hw.xilinx_u50_gen3x16_xdma_5_202210_1/krnl_cornertracker.xclbin 0000:81:00.1 saida quadros/q180.pgm quadros/q183.pgm
```

A saída:

```text
placa   : 0000:81:00.1; xclbin carregado em 101 ms
quadros : 2 de 1920 x 1080; limiar do Harris 20000; redetecção a cada 5 par(es)
par 0: Harris no quadro 0, 346 cantos, 346 rastreados, 0 descartados; deslocamento médio 1.5 px, máximo 20.0 px
        tempos (ms): harris 7.6 | pirâmide 9.7 | fluxo 62.4 | atualização 0.3 | par inteiro 83
```

Como ler:

- **Cantos**: o Harris achou 346 no quadro 180; todos foram rastreados até o quadro 183 (nenhum saiu da imagem).
- **Deslocamento**: a média de 1,5 pixel é dominada pelos cantos parados (prédios, árvores, veículos estacionados); o máximo de 20 pixels é de um veículo em movimento.
- **Tempos**: o Harris leva 7,6 ms por quadro de 1080p, perto dos 6,9 ms de um pixel por ciclo a 300 MHz; a pirâmide, 9,7 ms nas quatro chamadas; o fluxo, 62,4 ms nas 25 chamadas (as do nível 0 são as mais longas); a atualização é desprezível. Um par inteiro leva 83 ms, uns 12 pares por segundo, contando as cópias e as esperas do Python. O programa em C++ da biblioteca, com os mesmos kernels, levou cerca de 490 ms por par no vídeo inteiro, porque recria os buffers a cada quadro e copia os dados a cada chamada.

O resultado é `saida/par_0.png`, o quadro de chegada em tons de cinza com cada canto em vermelho e, em amarelo, o segmento da posição onde ele foi detectado até a posição rastreada, e `saida/par_0.txt`, com uma linha por canto (`x y x_anterior y_anterior`). Os quatro pares, em 1920 × 1080:

![Quadro 183, com os cantos detectados no quadro 180 e rastreados até ele](img/par_q180_q183.png)

![Quadro 33, a partir do quadro 30](img/par_q030_q033.png)

![Quadro 108, a partir do quadro 105](img/par_q105_q108.png)

![Quadro 258, a partir do quadro 255](img/par_q255_q258.png)

O que ver nas imagens: os cantos cobrem toda a cena, porque o Harris não distingue objetos parados de objetos em movimento; o que separa uns dos outros é o rastro amarelo, que só os veículos e os pedestres têm. O ponto na quina inferior esquerda de cada imagem é um canto espúrio da borda, que o programa em C++ também produz.

| Par | Cantos | Rastreados | Deslocamento máximo |
|---|---|---|---|
| 30 → 33 | 324 | 322 | 23 px |
| 105 → 108 | 338 | 336 | 34 px |
| 180 → 183 | 346 | 346 | 20 px |
| 255 → 258 | 356 | 352 | 22 px |

**Uma sequência.** Com mais de dois quadros, os cantos são acompanhados de par em par, e refeitos a cada `--harris-a-cada` pares (padrão 5). Os quadros 180, 183, 186, 189 e 192:

```bash
cd ~/FPGA_test/parte-5-cornertracker
python3 src/host_cornertracker.py ~/Vitis_Libraries/vision/L3/examples/cornertracker/build_dir.hw.xilinx_u50_gen3x16_xdma_5_202210_1/krnl_cornertracker.xclbin 0000:81:00.1 sequencia quadros/q180.pgm quadros/q183.pgm quadros/q186.pgm quadros/q189.pgm quadros/q192.pgm
```

```text
par 0: Harris no quadro 0, 346 cantos, 346 rastreados, 0 descartados; deslocamento médio 1.5 px, máximo 20.0 px
par 1: 346 cantos, 329 rastreados, 17 descartados; deslocamento médio 2.5 px, máximo 20.7 px
par 2: 346 cantos, 329 rastreados, 17 descartados; deslocamento médio 2.1 px, máximo 19.0 px
par 3: 346 cantos, 327 rastreados, 19 descartados; deslocamento médio 2.0 px, máximo 19.1 px
```

Sem o Harris, o par leva 75 ms. Os cantos descartados são os que saíram da imagem ou cuja posição deixou de ser válida; a lista nunca cresce entre duas detecções, por isso ela é refeita periodicamente. Em `xbutil examine -d 0000:81:00.1 -r dynamic-regions`, o *Usage* das quatro unidades sobe de 1, 4, 25 e 1 por par.

## Limites

- **Tamanho fixo na compilação.** Quadros maiores que 1920 × 1080 exigem mudar `HEIGHT` e `WIDTH` e recompilar (2 h), e os buffers de linha crescem com a largura.
- **Só tons de cinza de 8 bits.** A conversão de cor e a leitura de vídeo ficam fora da placa (`ffmpeg`).
- **Um pixel por ciclo.** Os kernels foram sintetizados com `XF_NPPC1`; a biblioteca aceita `XF_NPPC8` em vários deles, com 8 pixels por ciclo, ao custo de mais lógica.
- **O servidor manda em tudo.** Cada par são 31 chamadas sequenciais com espera; o tempo de 83 ms é quase todo de kernel, mas quem quiser vazão de vídeo em tempo real precisa de várias cópias dos kernels ou de um único kernel que encadeie as etapas.
