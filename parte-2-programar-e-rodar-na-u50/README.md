# Utilizando a Alveo U50: programação com `.xclbin`

Esta parte descreve como acessar o nó `fpga0`, os cuidados com as placas, como carregar o `.xclbin` numa placa e rodar o kernel com o pyxrt, conferindo a saída; e como fazer o mesmo sem placa, na emulação.

Seções:

1. [Acesso ao NPAD e ao `fpga0`](#acesso-ao-npad-e-ao-fpga0)
2. [Cuidados com as placas](#cuidados-com-as-placas)
3. [Programar a placa com um `.xclbin`](#programar-a-placa-com-um-xclbin)
4. [Rodar o kernel e capturar a saída com o pyxrt](#rodar-o-kernel-e-capturar-a-saida-com-o-pyxrt)
5. [Sem placa: a emulação](#sem-placa-a-emulacao)

Arquivos desta pasta, em [`src/`](src/): [`host_fib.py`](src/host_fib.py), o programa de servidor em pyxrt que roda o kernel da [parte I](../parte-1-gerar-o-xclbin/README.md) e confere a saída; [`le_fib.py`](src/le_fib.py) e [`le_fib.cpp`](src/le_fib.cpp), o mesmo sem a conferência, em Python e em C++. O `.xclbin` é o gerado na parte I, em `~/FPGA_test/parte-1-gerar-o-xclbin/build_hw/fib.xclbin`.

## Acesso ao NPAD e ao `fpga0`

```bash
ssh -p 4422 <usuário>@sc2.npad.ufrn.br
ssh fpga0
source /opt/xilinx/xrt/setup.sh
```

O `setup.sh` põe as ferramentas do XRT no `PATH` e o pyxrt no `PYTHONPATH`; é preciso repeti-lo em cada nova sessão. Hoje o acesso ao `fpga0` é por `ssh` direto, sem fila; isso pode mudar. O nó não tem internet e o usuário comum não tem `sudo`.

O nó `fpga0` e as placas:

| Item | Valor |
|---|---|
| Máquina | Dell PowerEdge R7525, 256 núcleos, 503 GB de memória |
| Placas | 3 Alveo U50: `0000:81:00.1`, `0000:a1:00.1` e `0000:e2:00.1` (índices 0, 1 e 2 no XRT) |
| Funções PCIe | `.1` = função de usuário (driver `xocl`), a que os programas usam; `.0` = função de gestão (`xclmgmt`), da administração |
| Shell nas três | `xilinx_u50_gen3x16_xdma_base_5`, Logic UUID `44654095-25B4-...` |
| XRT | 2.18.179 (2024.2) em `/opt/xilinx/xrt` |
| Vitis | 2024.2.2 em `/tools/Xilinx` (`/tools/Xilinx/Vitis/2024.2/settings64.sh`) |
| Plataforma | `/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1` |
| Python | 3.10 do sistema, com pyxrt e sem numpy |

## Cuidados com as placas

As placas são compartilhadas e não têm fila nem reserva: o que um usuário faz numa placa afeta quem a estiver usando, e algumas operações podem inutilizá-la.

> **Atenção.**
>
> - **Só `.xclbin`, e só pelo XRT.** A única forma de programar as placas é carregar um `.xclbin` gerado para a plataforma `xilinx_u50_gen3x16_xdma_5_202210_1`, com o `xbutil program` ou pelo programa de servidor. Não tente carregar um *bitstream* completo do Vivado (`.bit`) nem uma imagem de flash (`.mcs`), não grave a flash (`xbmgmt program`, `xbflash2`) e não use JTAG (cabo USB, `hw_server`, *Hardware Manager* do Vivado) nas placas do `fpga0`: uma imagem errada na flash ou uma reconfiguração por JTAG pode tirar a placa do barramento PCIe, exigir o reinício do nó ou deixar a placa irrecuperável.
> - **Não há atribuição de pinos no fluxo Vitis.** O *shell* é dono de todos os pinos da FPGA (PCIe, HBM, relógios, sensores, QSFP), e o kernel só fala com ele por interfaces AXI dentro do chip. Se um tutorial ou uma ferramenta pedir restrições de pinos (`PACKAGE_PIN`, `IOSTANDARD`, um `.xdc` de pinos) ou um projeto de topo com os pinos do chip, é o fluxo errado para a Alveo: um projeto com pinos definidos pelo usuário pode danificar a placa (o guia da U50 cita o pino de temperatura da HBM, que, mal dirigido, faz a placa se desligar em ciclo).
> - **Confira se a placa está livre** antes de programar ou resetar (`xbutil examine -d <bdf> -r dynamic-regions`, abaixo). O `xbutil program` substitui o `.xclbin` carregado, e o `xbutil reset` derruba o que estiver rodando: só na placa que você está usando, e o reset só quando um kernel travar. O `xbutil validate` carrega os `.xclbin` de teste da AMD no lugar do que estava na placa.
> - **Não use os comandos de gestão** (`xbmgmt`, a função PCIe `.0`) nem tente contornar a falta de `root`: remover ou reiniciar dispositivos PCIe pelo `sysfs`, mudar relógios ou a configuração das placas (`xbutil configure`). Se uma placa parecer travada ou com *Device Status* diferente de *HEALTHY*, avise a equipe do NPAD em vez de resetar outras placas.
> - **A compilação não toca nas placas.** O `v++` no `fpga0` só usa CPU; o que toca nas placas são o `xbutil` e os programas de servidor.

## Programar a placa com um `.xclbin`

Programar é carregar o `.xclbin` na região dinâmica. Há dois jeitos equivalentes: o comando `xbutil program`, que só carrega, e o programa de servidor ([abaixo](#rodar-o-kernel-e-capturar-a-saida-com-o-pyxrt)), que carrega e em seguida roda o kernel. O primeiro é útil para deixar a placa pronta ou para conferir um `.xclbin` sem rodar nada.

Se o `.xclbin` foi gerado na máquina pessoal, envie-o antes para o mesmo lugar em que a compilação no NPAD o deixaria:

```bash
ssh -p 4422 <usuário>@sc2.npad.ufrn.br mkdir -p FPGA_test/parte-1-gerar-o-xclbin/build_hw
scp -P 4422 fib.xclbin <usuário>@sc2.npad.ufrn.br:FPGA_test/parte-1-gerar-o-xclbin/build_hw/
```

No `fpga0`, escolha uma placa livre e carregue o arquivo nela. As três placas são iguais; o XRT não tem fila, e dois usuários que tentem a mesma placa disputam-na: o segundo recebe erro ao carregar (*bitstream is locked*) ou espera o kernel do primeiro. No relatório `dynamic-regions`, o estado *(IDLE)* e um *Usage* que não muda entre duas consultas indicam placa livre.

```bash
xbutil examine -d 0000:81:00.1 -r dynamic-regions
xbutil program -d 0000:81:00.1 -u ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw/fib.xclbin
xbutil examine -d 0000:81:00.1 -r dynamic-regions
```

O segundo `examine` mostra o *Xclbin UUID* (o mesmo *UUID (xclbin)* que o `xclbinutil --info` imprime), o kernel como *compute unit* (`krnl_fib:krnl_fib_1`), quantas vezes já rodou (*Usage*) e o estado:

```text
Dynamic Regions
  Device Status: HEALTHY
  Hardware Context ID: 0
    Xclbin UUID: 071BC589-BE6B-DA30-7A74-3777F9286903
    PL Compute Units
      |Index  ||Name                 ||Base Address  ||Usage  ||Status  |
      |-------||---------------------||--------------||-------||--------|
      |0      ||krnl_fib:krnl_fib_1  ||0x1400000     ||7      ||(IDLE)  |
```

> **Nota.** O XRT recusa um `.xclbin` de outra plataforma ou de emulação. O mesmo `.xclbin` pode ser carregado nas três placas, uma de cada vez ou pelo mesmo programa (as três aparecem ao programa como `pyxrt.device(0)`, `(1)` e `(2)`).

<a id="rodar-o-kernel-e-capturar-a-saida-com-o-pyxrt" name="rodar-o-kernel-e-capturar-a-saida-com-o-pyxrt"></a>

## Rodar o kernel e capturar a saída com o pyxrt

Carregar o `.xclbin` não roda nada: um kernel Vitis espera o servidor escrever os argumentos e dar a partida. O XRT não tem comando de terminal para isso; é preciso um programa de servidor, e o pyxrt (XRT em Python) é o caminho com menos passos no `fpga0`: não compila nada, e o `.py` pode ser editado na máquina pessoal.

O [`host_fib.py`](src/host_fib.py) carrega o `.xclbin`, roda o kernel com `n` números, traz o resultado e o confere contra a mesma conta feita na CPU; as chamadas do pyxrt estão numeradas nos comentários. Elas são cinco: `pyxrt.device` abre a placa (pelo índice ou pelo BDF); `dev.load_xclbin` carrega o `.xclbin` e devolve o UUID; `pyxrt.kernel` liga-se ao kernel pelo nome da função em C; `pyxrt.bo` cria um buffer na memória da placa, no banco que `krnl.group_id` indica, com espelho no servidor (`bo.map` para ler e escrever, `bo.sync` para copiar nos dois sentidos); e a chamada `krnl(args...)` escreve os argumentos, na ordem da função em C, e dá a partida, devolvendo um `run` em que `wait()` espera o fim. Dois detalhes valem para qualquer programa de servidor: a saída é zerada antes de rodar, porque a memória da placa guarda o resultado anterior e um kernel que não rodou "passaria" com ele; e a conferência na CPU decide *PASSOU* ou *FALHOU*, com código de saída 0 ou 1, para uso em scripts.

<a id="como-rodar-e-verificar-a-saida" name="como-rodar-e-verificar-a-saida"></a>

### Como rodar e verificar a saída

No `fpga0`, depois do `setup.sh`:

```bash
cd ~/FPGA_test/parte-2-programar-e-rodar-na-u50
python3 src/host_fib.py ../parte-1-gerar-o-xclbin/build_hw/fib.xclbin 0000:81:00.1
echo $?
```

O terceiro argumento é opcional (`n`, padrão 1 048 576). A saída tem esta forma (esta é a da emulação no `fpga0`; na placa, a primeira linha traz o BDF):

```text
placa        : 0
xclbin       : build_sw_emu/fib.xclbin, carregado em 60 ms
F(0) a F(9)  : 0, 1, 1, 2, 3, 5, 8, 13, 21, 34
F(93)        : 12200160415121876738 (o maior que cabe em 64 bits)
números      : 1048576 (8.0 MiB)
tempos (ms)  : kernel 3.566 | retorno 24.15
TESTE PASSOU: 0 de 1048576 números diferem da CPU
```

Como verificar:

- A última linha diz *TESTE PASSOU* e `echo $?` imprime `0`. Se algum número diferir, o programa lista os cinco primeiros com o valor da CPU e o da placa, imprime *TESTE FALHOU* e devolve `1`.
- Os dez primeiros números são a sequência de Fibonacci e F(93) = 12 200 160 415 121 876 738.
- O tempo de kernel fica perto de 3,5 ms para 1 048 576 números (um por ciclo a 300 MHz). O tempo de carga do `.xclbin` é de alguns segundos na primeira vez e desprezível quando ele já está na placa.
- Em `xbutil examine -d 0000:81:00.1 -r dynamic-regions`, o *Usage* do `krnl_fib` aumentou de um.

> **Nota.** Os tempos acima são os da emulação, que reproduz a conta mas não o desempenho; na placa os números são os mesmos e o tempo de kernel é o do hardware.

<a id="so-ler-a-saida-le_fibpy-e-le_fibcpp" name="so-ler-a-saida-le_fibpy-e-le_fibcpp"></a>

### Só ler a saída: `le_fib.py` e `le_fib.cpp`

Para só mostrar a saída da placa, sem conferir na CPU, o [`le_fib.py`](src/le_fib.py) faz o mesmo que o `host_fib.py` sem a conferência, e o [`le_fib.cpp`](src/le_fib.cpp) faz o mesmo em C++, com a API nativa do XRT, para quem for escrever o programa de servidor em C++ (ele precisa ser compilado no próprio `fpga0`, contra o XRT de lá):

```bash
cd ~/FPGA_test/parte-2-programar-e-rodar-na-u50
python3 src/le_fib.py ../parte-1-gerar-o-xclbin/build_hw/fib.xclbin 0000:81:00.1
g++ -std=c++17 -O2 -I/opt/xilinx/xrt/include src/le_fib.cpp -L/opt/xilinx/xrt/lib -lxrt_coreutil -luuid -pthread -o le_fib
./le_fib ../parte-1-gerar-o-xclbin/build_hw/fib.xclbin 0000:81:00.1
```

<a id="sem-placa-a-emulacao" name="sem-placa-a-emulacao"></a>

## Sem placa: a emulação

O mesmo `host_fib.py` roda sem placa, contra um `.xclbin` de emulação gerado com `-t sw_emu` (o kernel compilado para a CPU) ou `-t hw_emu` (o circuito do kernel simulado, lento). Serve para testar o programa de servidor e o kernel antes da hora de compilação para hardware. Precisa do Vitis e do XRT na mesma máquina (no `fpga0`, os dois `setup`). O `.xclbin` de emulação é gerado na pasta da parte I, onde está o kernel, e o `emconfigutil` descreve a placa emulada (`emconfig.json`):

```bash
source /tools/Xilinx/Vitis/2024.2/settings64.sh
source /opt/xilinx/xrt/setup.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-1-gerar-o-xclbin/build_sw_emu
cd ~/FPGA_test/parte-1-gerar-o-xclbin/build_sw_emu
v++ -c -t sw_emu --platform $PLAT -k krnl_fib -o krnl_fib.xo ../src/krnl_fib.cpp
v++ -l -t sw_emu --platform $PLAT -o fib.xclbin krnl_fib.xo
emconfigutil --platform $PLAT --od .
cd ~/FPGA_test/parte-2-programar-e-rodar-na-u50
export XCL_EMULATION_MODE=sw_emu
export EMCONFIG_PATH=$HOME/FPGA_test/parte-1-gerar-o-xclbin/build_sw_emu
python3 src/host_fib.py ../parte-1-gerar-o-xclbin/build_sw_emu/fib.xclbin 0 1048576
```

`EMCONFIG_PATH` aponta para o `emconfig.json`; na emulação a placa é sempre o índice `0`. Para a `hw_emu`, troque `sw_emu` por `hw_emu` em todos os comandos.

> **Nota.** A emulação tem limites. A `sw_emu` não emula as cópias entre servidor e placa (a memória dos dois é a mesma): um programa com `bo.sync` faltando ou com tamanho errado passa na `sw_emu` e falha na placa. A `hw_emu` vê o circuito e as cópias, mas é lenta (minutos a horas). Nenhuma das duas mede desempenho: os tempos não têm relação com a placa. A `sw_emu` está marcada como obsoleta no Vitis 2024.2.
