# Utilizando a Alveo U50: Instalação, criação de projeto e compilação

Esta parte descreve o uso das FPGAs Alveo U50, disponíveis no nó `fpga0`, partindo da instalação do Vitis até a criação de um kernel e a geração do `.xclbin` que programa a placa. A programação da placa e a execução do kernel estão na [parte II](../parte-2-programar-e-rodar-na-u50/README.md).

Seções:

1. [Visão geral do fluxo](#visao-geral-do-fluxo)
2. [Instalar o Vitis na máquina pessoal](#instalar-o-vitis-na-maquina-pessoal)
3. [O exemplo: um kernel de Fibonacci](#o-exemplo-um-kernel-de-fibonacci)
4. [Gerar o `.xclbin` pela interface gráfica](#gerar-o-xclbin-pela-interface-grafica)
5. [Gerar o `.xclbin` pela linha de comando](#gerar-o-xclbin-pela-linha-de-comando)
6. [Compilar no NPAD](#compilar-no-npad)

Arquivos desta pasta, em [`src/`](src/): [`krnl_fib.cpp`](src/krnl_fib.cpp), o kernel de exemplo; em [`src/tb/`](src/tb/), o *testbench* da simulação ([`tb_krnl_fib.cpp`](src/tb/tb_krnl_fib.cpp)) e a configuração da síntese e da simulação ([`hls_config.cfg`](src/tb/hls_config.cfg)). Os comandos supõem o repositório clonado em `~/FPGA_test` (veja o [README](../README.md)).

<a id="visao-geral-do-fluxo" name="visao-geral-do-fluxo"></a>

## Visão geral do fluxo

Uma Alveo U50 não é programada como uma FPGA de bancada. A placa tem uma parte fixa, o *shell* (`xilinx_u50_gen3x16_xdma_base_5`), gravada na memória flash, que traz o PCIe, o acesso à memória HBM e a gestão da placa. O usuário só programa a *região dinâmica*, com um arquivo `.xclbin` gerado pelo Vitis e carregado pelo XRT (o *runtime* da AMD) através do PCIe. Esse carregamento não precisa de cabo JTAG, não precisa de `root`, não toca na flash e é volátil: um `.xclbin` substitui o anterior, e um reinício da placa a deixa vazia.

![O caminho do código até a placa](img/fluxo.png)

*O caminho do código até a placa. O `.xclbin` pode ser gerado em qualquer máquina com o Vitis 2024.2 e a plataforma da U50; a programação e a execução são sempre no `fpga0`.*

Os nomes que aparecem o tempo todo:

| Nome | O que é |
|---|---|
| Kernel | A função que roda na FPGA. Em C/C++ (ou OpenCL C), sintetizada pelo Vitis HLS; ou em Verilog/VHDL, empacotada pelo Vivado. |
| `.xo` | O kernel compilado (*Xilinx object*), saída do `v++ -c`. |
| `.xclbin` | O kernel ligado à plataforma, pronto para a placa; saída do `v++ -l`. Contém o *bitstream* parcial da região dinâmica e os metadados que o XRT lê. |
| Plataforma | O pacote de desenvolvimento `xilinx_u50_gen3x16_xdma_5_202210_1` (`.xpfm` + `hw.xsa`): descreve o shell que está nas placas. O `.xclbin` precisa ser gerado para a mesma plataforma que está gravada na placa. |
| Shell | A parte fixa que está na flash da placa (`xilinx_u50_gen3x16_xdma_base_5`). Não é alterada pelo usuário. |
| XRT | *Xilinx Runtime*: drivers (`xocl`, `xclmgmt`), biblioteca e ferramentas (`xbutil`, `xbmgmt`) que carregam o `.xclbin` e falam com a placa. |
| pyxrt | O XRT em Python: carrega o `.xclbin`, cria buffers na memória da placa e dá a partida nos kernels. |
| Vitis | O conjunto de ferramentas da AMD (inclui o Vivado e o Vitis HLS). O compilador é o `v++`; a interface gráfica é a Vitis Unified IDE. |
| HBM | A memória da placa: 8 GB em 32 bancos de 256 MB, que os kernels acessam por interfaces AXI. |
| BDF | O endereço PCIe da placa, como `0000:81:00.1`. |

<a id="instalar-o-vitis-na-maquina-pessoal" name="instalar-o-vitis-na-maquina-pessoal"></a>

## Instalar o Vitis na máquina pessoal

Instalar o Vitis na máquina pessoal permite usar a interface gráfica e gerar o `.xclbin` sem ocupar o `fpga0`. Quem preferir compilar só no NPAD pode pular para [Compilar no NPAD](#compilar-no-npad).

### Requisitos

A versão tem de ser a **2024.2**: é a do XRT e do Vitis instalados no `fpga0`, e um `.xclbin` gerado por outra versão pode ser recusado pela placa. A tabela abaixo resume os requisitos oficiais (*Vitis Release Notes* UG1742, versão 2024.2, tabela do fluxo de aceleração).

| Item | Requisito |
|---|---|
| Sistema operacional | Linux de 64 bits: Ubuntu 22.04.1 a 22.04.4 ou 24.04 LTS; Ubuntu 20.04.5/20.04.6; RHEL 8.8 a 8.10 ou 9.2 a 9.4; AlmaLinux 8.7, 8.10, 9.1, 9.4; Amazon Linux 2. |
| Memória | 64 GB (80 GB recomendados). Com menos, a compilação ainda funciona com poucas sínteses em paralelo (veja [Gerar o .xclbin pela linha de comando](#gerar-o-xclbin-pela-linha-de-comando)); o teste com linha de comando compilou com 16 GB. |
| Disco | 150 GB para o fluxo de aceleração; a instalação completa do Vitis pede 200 GB. Escolhendo só a família da U50 no instalador, a instalação fica em torno de 60 GB (no `fpga0`, com todos os dispositivos, são 165 GB). |
| Internet | Necessária para o instalador, que baixa os componentes. |
| Conta | Uma conta no site da AMD, para baixar o instalador. Não é preciso licença: o fluxo Vitis para Alveo compila sem licença (confirmado no `fpga0`). |

### Baixar e instalar o Vitis 2024.2

1. No site da AMD, em *Downloads* → *Vivado/Vitis*, escolha a versão **2024.2** e baixe o instalador unificado para Linux (*AMD Unified Installer for FPGAs & Adaptive SoCs 2024.2: Linux Self Extracting Web Installer*, um arquivo `.bin` de cerca de 300 MB). Ele baixa o resto durante a instalação.

2. Dê permissão de execução e rode o instalador. Com `sudo`, a instalação fica do `root` e os atalhos vão para a área de trabalho do `root`; sem `sudo`, instale numa pasta que o seu usuário possa escrever.

   ```bash
   chmod +x FPGAs_AdaptiveSoCs_Unified_2024.2_*_Lin64.bin
   ./FPGAs_AdaptiveSoCs_Unified_2024.2_*_Lin64.bin
   ```

3. Entre com a conta da AMD. Na tela de produto, escolha **Vitis**. O produto Vitis já inclui o Vivado e o Vitis HLS; o produto *Vivado* sozinho não traz o compilador `v++` nem o fluxo de aceleração, e o menu *Help > Add Design Tools or Devices* do Vivado não serve para acrescentá-los depois.

4. Na seleção de dispositivos, deixe marcados os de *Alveo* e da família *Virtex UltraScale+ HBM* (é a família do chip da U50). Desmarque o Versal e o resto do que não for usar: economiza espaço.

5. Escolha a pasta de destino (`<destino>`). Ela precisa ser nova: o instalador recusa uma pasta que já tenha outra instalação (*DESTINATION_ALREADY_INUSE_ERROR*). Se já houver um Vivado 2024.2 na máquina, instale o Vitis em outra pasta e, se quiser, desinstale o Vivado antigo depois, porque o novo vem junto.

6. Ao final, a janela diz *"Tool installation completed"* e pede para rodar, como `root`, o script que instala os pacotes do sistema que faltam:

   ```bash
   sudo <destino>/Vitis/2024.2/scripts/installLibs.sh
   ```

> **Nota.** O instalador é um programa Java e demora horas, conforme a internet. O registro fica em `~/.Xilinx/xinstall/xinstall-<data>.log` (em `/root/.Xilinx` se rodou com `sudo`). Uma linha *ERROR* de download pode aparecer e ser repetida pelo próprio instalador; o que vale é a mensagem final.

### Instalar o XRT 2024.2

O XRT **não é necessário para gerar o `.xclbin`** (o Vitis traz o próprio `xclbinutil`). Ele faz falta para três coisas na máquina pessoal: instalar o pacote da plataforma pelo `apt` (que depende dele), rodar a emulação (veja [Sem placa: a emulação](../parte-2-programar-e-rodar-na-u50/README.md#sem-placa-a-emulacao)) e compilar um programa de servidor em C++. Se for usar só o Python no `fpga0`, pode pular esta seção e instalar a plataforma pelo `dpkg-deb` (seção seguinte).

A versão é a mesma do `fpga0`: **2.18.179** (ramo 2024.2). O pacote para Ubuntu 22.04 chama-se `xrt_202420.2.18.179_22.04-amd64-xrt.deb` (há também o de 24.04) e está na página de downloads anteriores da Alveo no site da AMD (*Alveo Previous Downloads*, placa U50 ou U55C, seção *Xilinx Runtime*). Se o *link* estiver quebrado, o XRT pode ser compilado a partir do código no GitHub (`github.com/Xilinx/XRT`, *tag* `202420.2.18.179`; os scripts `src/runtime_src/tools/scripts/xrtdeps.sh` e `build/build.sh` geram o `.deb`).

```bash
sudo apt install ./xrt_202420.2.18.179_22.04-amd64-xrt.deb
source /opt/xilinx/xrt/setup.sh
xbutil --version
```

> **Nota.** Os pacotes `xrt` dos repositórios do Ubuntu e do Debian são de outras versões (2.21 e 2.25), feitos para placas mais novas; não servem para gerar nem rodar um `.xclbin` do XRT 2.18.

### Instalar a plataforma da U50

O Vitis não vem com plataformas Alveo: a instalação só traz as de placas embarcadas (ZCU102, VCK190 etc.). A plataforma da U50 é um pacote à parte, `xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb` (159 MB). O *download* desse pacote no site da AMD estava quebrado (*link* para `download.amd.com` devolvendo 404). Uma cópia está guardada no `fpga0`, em `/tools/Xilinx/`, com os seis arquivos idênticos aos instalados lá. Para trazê-la para a máquina pessoal, passando pelo login do NPAD:

```bash
ssh -p 4422 <usuário>@sc2.npad.ufrn.br 'ssh fpga0 cat /tools/Xilinx/xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb' > xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb
sha256sum xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb
```

O `sha256sum` tem de imprimir:

```text
48b50603af1d1c7e2a7f26e7ea8215ee18a1600f55df0e330a65e8728626d18c  xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb
```

Depois, instale de um dos dois jeitos:

- **Com o XRT instalado:**

  ```bash
  sudo apt install ./xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb
  ```

- **Sem o XRT:** o pacote não tem scripts, só arquivos, então extrair e copiar equivale a instalar:

  ```bash
  dpkg-deb -x xilinx-u50-gen3x16-xdma-5-202210-1-dev_1-3499627_all.deb u50dev
  sudo mkdir -p /opt/xilinx/platforms
  sudo cp -r u50dev/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1 /opt/xilinx/platforms/
  ```

A pasta `/opt/xilinx/platforms` é onde o `v++`, o `platforminfo` e a IDE procuram plataformas sem nenhuma configuração. Instalada uma vez por máquina, serve para todos os projetos: cada projeto só a referencia pelo nome ou pelo caminho do `.xpfm`. Se preferir outra pasta, aponte a variável `PLATFORM_REPO_PATHS` para ela ou acrescente-a nos repositórios de plataforma da IDE.

> **Nota.** O *board file* da U50 para o Vivado (`board.xml` e `part0_pins.xml`) é outra coisa: só é usado por projetos RTL no Vivado e não é necessário no fluxo deste tutorial. Ele também não está no site da AMD; a fonte é a própria plataforma (`hw/hw.xsa` → `board/1.1/`).

<a id="conferir-a-instalacao" name="conferir-a-instalacao"></a>

### Conferir a instalação

```bash
source <destino>/Vitis/2024.2/settings64.sh
v++ --version
platforminfo -l
```

O `v++ --version` deve mostrar `v2024.2` (o `fpga0` tem a atualização 2024.2.2; as duas geram `.xclbin` compatíveis, testado). O `platforminfo -l` deve listar `/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm`.

## O exemplo: um kernel de Fibonacci

O exemplo é propositalmente pequeno: o kernel [`krnl_fib.cpp`](src/krnl_fib.cpp) recebe um ponteiro para a memória da placa e um inteiro `n`, e escreve os `n` primeiros números da sequência de Fibonacci, um por ciclo de relógio. O arquivo é comentado e mostra os três elementos de qualquer kernel Vitis: o `extern "C"`, que faz do nome da função o nome do kernel que o `v++` e o pyxrt usam; o pragma `INTERFACE m_axi`, que transforma o ponteiro `out` numa porta de memória AXI ligada à HBM (os escalares, como `n`, viram registradores que o servidor escreve antes de dar a partida, numa interface que o `v++` cria sozinho); e o pragma `PIPELINE II = 1` no laço, que faz uma iteração começar a cada ciclo, com as escritas consecutivas juntadas em rajadas para a HBM. Os números são `uint64_t`, exatos até F(93), o maior que cabe em 64 bits; depois a soma segue módulo 2⁶⁴, e o programa de servidor confere com a mesma regra. Na síntese (testado no `fpga0`), o laço sai com II = 1, 71 estágios de *pipeline* e relógio estimado de 411 MHz para o alvo de 300 MHz; na placa, 1 048 576 números levam cerca de 3,5 ms, um por ciclo.

<a id="gerar-o-xclbin-pela-interface-grafica" name="gerar-o-xclbin-pela-interface-grafica"></a>

## Gerar o `.xclbin` pela interface gráfica

A Vitis Unified IDE 2024.2 trabalha com *componentes* (um componente HLS é um kernel) e *projetos de sistema* (que ligam os componentes a uma plataforma e geram o `.xclbin`). Os rótulos abaixo são os da versão 2024.2, conferidos no código da IDE.

### Abrir a IDE e definir o workspace

1. Abra um terminal, carregue o ambiente e inicie a IDE:

   ```bash
   source <destino>/Vitis/2024.2/settings64.sh
   vitis
   ```

2. Na página *Welcome*, em *Get Started*, clique em **Set Workspace** (também em *File > Set Workspace...*) e escolha uma pasta vazia, por exemplo `~/vitis_ws`. O *workspace* é onde a IDE guarda os componentes e os projetos.

### Criar o componente HLS (o kernel)

1. *File > New Component > HLS* (na página *Welcome*: *HLS Development > Create Empty HLS Component*).
2. Página *Name and Location*: *Component name* `krnl_fib`; *Component location* é o *workspace*. **Next**.
3. Página *Configuration File*: **Empty File**. (A opção **Existing File** serve para reaproveitar um arquivo pronto, como o [`src/tb/hls_config.cfg`](src/tb/hls_config.cfg) desta pasta.) **Next**.
4. Página *Source Files*: em *Design Files*, **Add Files** e escolha `~/FPGA_test/parte-1-gerar-o-xclbin/src/krnl_fib.cpp`; em *Top Function*, **Browse** e escolha `krnl_fib`. Os *Test Bench Files* podem ficar vazios por enquanto: um *testbench* só é preciso para a simulação C e a cossimulação, e há um pronto em [`src/tb/`](src/tb/). **Next**.
5. Página *Hardware*: **Select Platform** e escolha `xilinx_u50_gen3x16_xdma_5_202210_1` (se a lista estiver vazia, a plataforma não está em `/opt/xilinx/platforms`; veja [Instalar a plataforma da U50](#instalar-a-plataforma-da-u50)). Alternativa: **Select Part** com `xcu50-fsvh2104-2-e`. **Next**.
6. Página *Settings*: três campos importam, porque os padrões do formulário são os do fluxo Vivado, não do Vitis:
   - `flow_target` = **Vitis Kernel Flow Target** (o padrão é *Vivado IP Flow Target*);
   - `package.output.format` = **xo** (*Generate a Vitis XO*; o padrão é *ip_catalog*);
   - `clock` = **300MHz**, o relógio de kernel da plataforma (sem valor, o formulário usa 10 ns, isto é, 100 MHz). `package.output.syn` fica ligado: assim o `.xo` sai junto com a síntese. **Next**.
7. Página *Summary*: confira e **Finish**. O componente aparece no explorador, com o arquivo `hls_config.cfg`, onde essas opções podem ser editadas depois.

### Sintetizar o kernel

No painel *FLOW* (à esquerda), com o componente `krnl_fib` selecionado:

1. *C SYNTHESIS* → **Run**. Leva cerca de um minuto. Ao terminar, em *Reports*, o *Synthesis Summary* mostra o relógio alcançado, o II do laço e os recursos (LUT, FF, DSP, BRAM). Procure *Final II = 1* e o relógio estimado abaixo de 3,33 ns.
2. *C SIMULATION* e *C/RTL COSIMULATION* só funcionam com um *testbench*; o de [`src/tb/`](src/tb/) (`tb_krnl_fib.cpp`, com o `hls_config.cfg`) serve para os dois. *PACKAGE* gera o `krnl_fib.xo` se ele ainda não tiver saído da síntese.

> **Nota.** Os mesmos passos rodam pelo terminal, sem a IDE: simulação C, síntese e cossimulação, nesta ordem (a cossimulação usa o resultado da síntese). O [`src/tb/hls_config.cfg`](src/tb/hls_config.cfg) aponta para o kernel (`../krnl_fib.cpp`; os caminhos do `.cfg` são relativos a ele) e para o *testbench*, e fixa o alvo Vitis, o relógio de 300 MHz e o chip da U50. Os comandos rodam da pasta da parte, e a pasta de trabalho `fib_tb/` fica nela. Com `cosim.wave_debug=1`, como está no arquivo, a cossimulação abre o visualizador de formas de onda e só termina quando ele é fechado; num terminal sem tela, como o do `fpga0` pelo `ssh`, use `cosim.wave_debug=0`, que grava a forma de onda num arquivo `.wdb`.

```bash
cd ~/FPGA_test/parte-1-gerar-o-xclbin
vitis-run --mode hls --csim --config src/tb/hls_config.cfg --work_dir fib_tb
v++ -c --mode hls --config src/tb/hls_config.cfg --work_dir fib_tb
vitis-run --mode hls --cosim --config src/tb/hls_config.cfg --work_dir fib_tb
```

<a id="criar-o-projeto-de-sistema-e-o-conteiner" name="criar-o-projeto-de-sistema-e-o-conteiner"></a>

### Criar o projeto de sistema e o contêiner

1. *File > New Component > System Project* (na página *Welcome*: *System Development > Create System Project*).
2. *Name and Location*: nome `fib_sistema`. **Next**.
3. *Hardware*: **Select Platform** → `xilinx_u50_gen3x16_xdma_5_202210_1`. **Next** até *Summary* e **Finish**.
4. Abre-se o editor do projeto (`vitis-sys.json`, *System Project Settings*). Clique em **Add Existing Component**, escolha o tipo HLS e o componente `krnl_fib`. No campo **Container Name**, escreva `binary_container_1`: o contêiner é o que vira o `.xclbin`, e pode reunir mais de um kernel.

> **Nota.** Sem contêiner, o painel *FLOW* do projeto de sistema mostra apenas **Build All**, **Run** e **Debug**. O item de ligação (*LINK*) só aparece depois que um contêiner com um kernel existe.

### Compilar para o hardware

1. No painel *FLOW*, selecione o componente `fib_sistema` e o alvo *Hardware* (os outros alvos, *Software Emulation* e *Hardware Emulation*, geram um `.xclbin` de emulação; veja [Sem placa: a emulação](../parte-2-programar-e-rodar-na-u50/README.md#sem-placa-a-emulacao)).
2. Em *HARDWARE*, no grupo *LINK – binary_container_1*, clique em **Build Binary Container**.
3. A ligação leva cerca de uma hora, qualquer que seja o tamanho do kernel: quase todo o tempo é da parte fixa da plataforma em volta dele. O progresso aparece no *Output*; as etapas são síntese dos blocos, otimização, posicionamento, roteamento e geração do *bitstream*.

Os itens **Run** e **Debug** do projeto de sistema esperam um programa de servidor em C++ dentro do projeto; neste tutorial o programa de servidor é em Python e roda à parte, no `fpga0`.

### Onde fica o `.xclbin`

O arquivo fica dentro da pasta do projeto de sistema, no *workspace*:

```bash
find ~/vitis_ws -name '*.xclbin'
```

Para conferir o conteúdo, `xclbinutil --info --input <caminho>/binary_container_1.xclbin` (veja os [comandos úteis](../comandos-uteis.md)) deve mostrar `Kernels: krnl_fib`, `Content: Bitstream` (um `.xclbin` de emulação diz *Software emulation* ou *Hardware emulation*, e a placa o recusa) e `Platform VBNV: xilinx_u50_gen3x16_xdma_5_202210_1`.

### Se a IDE fechar sozinha

A ligação roda dezenas de sínteses em paralelo, cada uma com pico de 3 a 4 GB de memória, e a implementação final chega a 13 GB. Numa máquina com pouca memória, a IDE (um programa Electron, que também ocupa memória) pode ser encerrada pelo sistema no meio da compilação. Os sintomas são a IDE desaparecer sem mensagem ou a ligação parar com erro de processo morto. Nesse caso, feche a IDE e compile pelo terminal, limitando as sínteses em paralelo ([Gerar o .xclbin pela linha de comando](#gerar-o-xclbin-pela-linha-de-comando)), ou compile no NPAD ([Compilar no NPAD](#compilar-no-npad)). O componente HLS e o projeto criados na IDE continuam válidos; o `.xclbin` gerado por qualquer um dos caminhos é equivalente.

## Gerar o `.xclbin` pela linha de comando

Tudo o que a IDE faz é chamar o `v++`. Pela linha de comando, são dois comandos: compilar o kernel (`v++ -c`) e ligar com a plataforma (`v++ -l`). Testado no `fpga0` e na máquina pessoal.

### Preparar o ambiente

Os comandos rodam numa pasta `build_hw/` dentro da pasta da parte, que separa o que a compilação gera (o `.xo`, o `.xclbin`, os relatórios em `_x/` e os registros do `v++`) dos arquivos do tutorial. A variável `PLAT` só encurta os comandos seguintes; vale nessa janela do terminal.

```bash
source <destino>/Vitis/2024.2/settings64.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw
cd ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw
```

### Compilar o kernel

```bash
v++ -c -t hw --platform $PLAT -k krnl_fib -o krnl_fib.xo ../src/krnl_fib.cpp
```

`-c` compila; `-t hw` é o alvo (hardware; `sw_emu` e `hw_emu` são os de emulação); `-k` é o nome da função do kernel; `-o` é o `.xo` de saída. Leva cerca de um minuto e cria a pasta `_x/` com os relatórios da síntese (`_x/reports/krnl_fib/hls_reports/krnl_fib_csynth.rpt`).

### Ligar com a plataforma

```bash
v++ -l -t hw --platform $PLAT --jobs 4 -o fib.xclbin krnl_fib.xo
```

`-l` liga; `--jobs` limita as sínteses em paralelo. Cada uma usa até 4 GB, então uma regra prática é `--jobs` ≈ (memória livre − 4 GB) / 4 GB; com 32 GB, 4 ou 6. O `v++` 2024.2 avisa que `--jobs` na linha de comando está obsoleto, mas a opção funciona; a alternativa é um arquivo de configuração com `[vivado]` e `synth.jobs=4`, passado com `--config`. A ligação leva cerca de uma hora, mesmo para um kernel pequeno: quase todo o tempo é da parte fixa da plataforma em volta dele. Ao final, `fib.xclbin` está em `build_hw/`.

> **Nota.** Se o terminal puder ser fechado durante a hora de compilação, rode em segundo plano, com a saída num arquivo: `nohup v++ -l ... > link.log 2>&1 &`. O comando `tail -f link.log` acompanha.

> **Nota.** Há um terceiro caminho, sem IDE e sem `v++` direto: a API Python do Vitis (`vitis -s script.py`), que cria o componente, o projeto e o contêiner como a IDE faria e deixa um *workspace* que a IDE abre depois para ver os relatórios. O pyxrt não compila nada: quem gera o `.xclbin` é sempre o `v++`.

## Compilar no NPAD

O `fpga0` tem o Vitis 2024.2.2 em `/tools/Xilinx`, a plataforma em `/opt/xilinx/platforms`, 256 núcleos e 503 GB de memória. Compilar lá dispensa instalar qualquer coisa na máquina pessoal e permite muitas sínteses em paralelo. A compilação só usa CPU e não toca nas placas. O `fpga0` não tem internet, mas a *home* é a mesma do login: o repositório clonado pelo login (veja o [README](../README.md)) já está lá.

### Compilar em segundo plano

No NPAD, entre no `fpga0` e rode os dois comandos da [linha de comando](#gerar-o-xclbin-pela-linha-de-comando), com o Vitis e a plataforma do `fpga0`. A compilação do kernel leva cerca de um minuto; a ligação leva uma hora e vai para o segundo plano com `setsid nohup`, para sobreviver à queda da conexão `ssh`:

```bash
ssh -p 4422 <usuário>@sc2.npad.ufrn.br
ssh fpga0
source /tools/Xilinx/Vitis/2024.2/settings64.sh
PLAT=/opt/xilinx/platforms/xilinx_u50_gen3x16_xdma_5_202210_1/xilinx_u50_gen3x16_xdma_5_202210_1.xpfm
mkdir -p ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw
cd ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw
v++ -c -t hw --platform $PLAT -k krnl_fib -o krnl_fib.xo ../src/krnl_fib.cpp
setsid nohup v++ -l -t hw --platform $PLAT --jobs 32 -o fib.xclbin krnl_fib.xo > link.log 2>&1 < /dev/null &
```

`--jobs 32` roda 32 sínteses em paralelo (até 128 GB de memória), o que o `fpga0` comporta.

### Acompanhar e pegar o resultado

```bash
tail -f ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw/link.log
grep -c ERROR ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw/link.log
ls -l ~/FPGA_test/parte-1-gerar-o-xclbin/build_hw/fib.xclbin
```

O `tail` mostra as etapas (*Block-level synthesis in progress*, *FPGA logic placement*, *FPGA routing*, *FPGA bitstream generation*) e termina com *Total elapsed time* e *Closing dispatch client*; `Ctrl+C` sai do `tail` sem interromper a ligação. A ligação deu certo se o `grep` contar 0 linhas com `ERROR` e o `fib.xclbin` existir. O `.xclbin` já está no lugar certo para a [programação](../parte-2-programar-e-rodar-na-u50/README.md#programar-a-placa-com-um-xclbin).
