# Alveo U50: multiplicação de matrizes em três placas

Um exemplo avançado, do kernel ao resultado: a multiplicação de matrizes em `float` dividida entre as três placas do `fpga0`, com o programa de servidor em Python. Supõe as partes [I](../parte-1-gerar-o-xclbin/README.md) e [II](../parte-2-programar-e-rodar-na-u50/README.md).

Seções:

1. [O que o exemplo faz](#o-que-o-exemplo-faz)
2. [O kernel](#o-kernel)
3. [Gerar o `.xclbin`](#gerar-o-xclbin)
4. [O programa de servidor](#o-programa-de-servidor)
5. [Rodar e interpretar a saída](#rodar-e-interpretar-a-saida)
6. [Sem placa: emulação com três placas](#sem-placa-emulacao-com-tres-placas)

Arquivos desta pasta, em [`src/`](src/): [`krnl_mm.cpp`](src/krnl_mm.cpp), o kernel, que multiplica um bloco de linhas de A por B inteira; [`mm3.py`](src/mm3.py), o programa de servidor em pyxrt, que divide, roda nas placas, junta e confere. Não é preciso instalar nada: o exemplo só usa o que o `fpga0` já tem (Vitis, XRT e o Python do sistema), e o `mm3.py` é Python puro, sem numpy. Tudo o que está nesta página foi executado no `fpga0`.

## O que o exemplo faz

A é M × K, B é K × N e C é M × N, todas em `float` guardadas linha após linha. O programa divide as linhas de A em tantos blocos quantas são as placas; a placa `c` recebe o seu bloco de linhas de A e a matriz B inteira, e calcula o bloco correspondente de linhas de C. No fim, os blocos de C são copiados de volta na ordem das linhas. Como nenhuma placa precisa do resultado da outra, é o caso mais fácil de paralelizar, e serve para medir o que se ganha só por ter três placas: o mesmo `.xclbin` é carregado em todas, cada uma recebe um pedaço dos dados, o servidor dá a partida em todas antes de esperar qualquer uma e junta os resultados.

O exemplo não é uma boa forma de multiplicar matrizes: uma CPU de servidor com uma biblioteca BLAS é bem mais rápida que este kernel. O que ele ensina é o padrão de uso de várias placas, que vale para qualquer kernel.

## O kernel

O [`krnl_mm.cpp`](src/krnl_mm.cpp) produz C em blocos de 16 linhas × 64 colunas: para cada bloco de 64 colunas, copia essas colunas de B para dentro do chip (`Bt`, uma memória por coluna) e, para cada bloco de 16 linhas, copia as linhas de A (`At`), faz os 16 × 64 produtos escalares e devolve o bloco à memória da placa. O laço `calcula` faz 64 multiplicações e 64 somas por ciclo de relógio (`PIPELINE II = 1`), uma por coluna do bloco; como a soma em `float` leva vários ciclos, as 16 linhas se revezam, e cada acumulador `acc[i][j]` só volta a ser usado 16 ciclos depois, quando a soma anterior já terminou (é o que o pragma `DEPENDENCE ... distance = 16` declara). Os acessos à HBM são de 512 bits, 16 `float` por vez (`hls::vector<float, 16>`), daí as restrições: N múltiplo de 64, K múltiplo de 16 e no máximo 4096 (o tamanho das memórias `At` e `Bt`); M é livre, e o último bloco de linhas pode ser incompleto. Na síntese, os quatro laços saem com II = 1, relógio estimado de 411 MHz (alvo 300 MHz), 332 DSPs, 80 URAMs, 41 mil LUTs e 59 mil FFs, entre 10 % e 25 % de uma das duas SLRs do chip; o pico é de 38,4 GFLOP/s por placa.

## Gerar o `.xclbin`

São os dois comandos da [parte I](../parte-1-gerar-o-xclbin/README.md#compilar-no-npad), com os nomes trocados: `v++ -c` compila o kernel e `v++ -l` liga-o à plataforma da U50. No `fpga0`, a ligação vai para o segundo plano:

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-3-multiplicacao-de-matrizes/build_hw
cd ~/FPGA_test/parte-3-multiplicacao-de-matrizes/build_hw
v++ -c -t hw --platform $PLAT -k krnl_mm -o krnl_mm.xo ../src/krnl_mm.cpp
setsid nohup v++ -l -t hw --platform $PLAT --jobs 32 -o mm.xclbin krnl_mm.xo > link.log 2>&1 < /dev/null &
```

No `fpga0`, o `v++ -c` levou 1 min 30 s, e a ligação, 1 h 09 min; o relógio do kernel ficou em 300 MHz sem redução. A ligação deu certo se o `link.log` termina em *Total elapsed time*, sem nenhuma linha com `ERROR` (`grep -c ERROR link.log` dá 0), e o `mm.xclbin` existe. Na máquina pessoal, os comandos são os mesmos, com o `settings64.sh` da sua instalação e menos sínteses em paralelo (`--jobs 4`). O mesmo `mm.xclbin` serve para as três placas, porque as três têm o mesmo *shell*.

## O programa de servidor

O [`mm3.py`](src/mm3.py) usa o pyxrt como o `host_fib.py` da [parte II](../parte-2-programar-e-rodar-na-u50/README.md#rodar-o-kernel-e-capturar-a-saida-com-o-pyxrt), só que em várias placas ao mesmo tempo. A classe `Placa` abre uma placa, carrega o `.xclbin` e pega o kernel; com três placas são três objetos e um só `.xclbin`. A função `multiplica` é o coração do padrão: para cada placa, cria os buffers no banco de memória certo, copia só as linhas dela de A, B inteira, e zera C; depois dá a partida em **todas** as placas (a chamada do kernel volta na hora) e só então espera, porque esperar uma placa antes de dar a partida na seguinte as faria trabalhar uma de cada vez. A espera consulta `run.state()` em rodízio, em vez de `run.wait()`, para anotar quando cada placa terminou. A e B recebem inteiros pequenos guardados em `float`, para C sair exata, e a conferência usa o algoritmo de Freivalds (compara C·r com A·(B·r) para um vetor r sorteado), que custa n² contas em vez das n³ da multiplicação, inviáveis em Python puro; uma linha errada só escapa com chance de 1 em 2 milhões. O `main` roda primeiro tudo na primeira placa e depois dividido entre todas, para medir a aceleração.

<a id="rodar-e-interpretar-a-saida" name="rodar-e-interpretar-a-saida"></a>

## Rodar e interpretar a saída

No `fpga0`, depois do `setup.sh` do XRT:

```bash
source /opt/xilinx/xrt/setup.sh
cd ~/FPGA_test/parte-3-multiplicacao-de-matrizes
python3 src/mm3.py build_hw/mm.xclbin 2048 0000:81:00.1,0000:a1:00.1,0000:e2:00.1
```

Os argumentos são o `.xclbin`, o lado das matrizes (múltiplo de 64, até 4096) e as placas; sem a lista de placas, usa todas as que o XRT enxerga.

A saída nas três placas, com n = 2048:

```text
xclbin  : /home/<usuário>/FPGA_test/parte-3-multiplicacao-de-matrizes/build_hw/mm.xclbin, carregado em 3 placa(s) em 14.7 s
placas  : 0000:81:00.1, 0000:a1:00.1, 0000:e2:00.1
matrizes: 2048 x 2048 em float (16.0 MiB cada), inteiros de -8 a 7

1 placa: linhas 2048
  tempos (ms): envio 47.5 | kernel 495.1 (34.7 GFLOP/s) | retorno 16.4
  conferência: 2048 de 2048 linhas certas

3 placas: linhas 682 + 683 + 683
  tempos (ms): envio 63.4 | kernel 167.9 (102.3 GFLOP/s) | retorno 14.4
  cada placa terminou em (ms): 0000:81:00.1 167.4 | 0000:a1:00.1 167.7 | 0000:e2:00.1 167.7
  conferência: 2048 de 2048 linhas certas

aceleração do kernel com 3 placas: 2.95x
C[0][0:4] na placa: [176.0, 803.0, 521.0, 646.0], na CPU: [176.0, 803.0, 521.0, 646.0]
TESTE PASSOU
```

Como ler:

- **Carga do `.xclbin`**: 14,7 s para gravar nas três placas na primeira vez; 0,6 s quando já está carregado.
- **Linhas**: como as 2048 linhas foram divididas (682 + 683 + 683).
- **Tempos**: `envio` é a cópia de A e B para as placas, `kernel` é o cálculo (medido do primeiro `start` ao último fim) e `retorno` é a cópia de C de volta. Só o kernel entra na aceleração; o envio cresce com três placas porque B inteira vai para cada uma.
- **GFLOP/s**: 2n³ operações divididas pelo tempo de kernel; 34,7 numa placa é 90 % do pico de 38,4.
- **Cada placa terminou em**: as três acabam juntas (167,4 a 167,7 ms), sinal de que a divisão ficou equilibrada.
- **Conferência** e **TESTE PASSOU**: todas as linhas certas; o código de saída é 0. Uma linha errada seria listada com a placa a que pertence, e o código de saída seria 1.

Os dois tamanhos medidos:

| n | 1 placa | 3 placas | aceleração |
|---|---|---|---|
| 2048 | 495 ms (34,7 GFLOP/s) | 168 ms (102,3 GFLOP/s) | 2,95× |
| 4096 | 3,94 s (34,9 GFLOP/s) | 1,33 s (103,1 GFLOP/s) | 2,96× |

Em `xbutil examine -d <bdf> -r dynamic-regions`, o *Usage* do `krnl_mm` de cada placa aumenta de um a cada rodada.

<a id="sem-placa-emulacao-com-tres-placas" name="sem-placa-emulacao-com-tres-placas"></a>

## Sem placa: emulação com três placas

Os mesmos comandos com `-t sw_emu` geram o `.xclbin` de emulação, e o `emconfigutil --nd 3` descreve três placas emuladas, que o `mm3.py` enxerga como índices 0, 1 e 2. Para a `hw_emu`, troque `sw_emu` por `hw_emu` em todos os comandos.

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
source /opt/xilinx/xrt/setup.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-3-multiplicacao-de-matrizes/build_sw_emu
cd ~/FPGA_test/parte-3-multiplicacao-de-matrizes/build_sw_emu
v++ -c -t sw_emu --platform $PLAT -k krnl_mm -o krnl_mm.xo ../src/krnl_mm.cpp
v++ -l -t sw_emu --platform $PLAT -o mm.xclbin krnl_mm.xo
emconfigutil --platform $PLAT --nd 3 --od .
cd ..
export XCL_EMULATION_MODE=sw_emu
export EMCONFIG_PATH=$PWD/build_sw_emu
python3 src/mm3.py build_sw_emu/mm.xclbin 320
```

Na `sw_emu`, n = 320 (106 + 107 + 107 linhas, com blocos incompletos) e n = 512 passaram, e a conferência acusou corretamente um elemento errado e uma C zerada plantados de propósito. Na `hw_emu`, com o circuito do kernel simulado, n = 128 passou em três placas em 19 min. Os tempos da emulação não medem desempenho.
