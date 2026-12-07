# Comandos úteis do XRT e do Vitis

Comandos para inspecionar as placas, os `.xclbin` e as plataformas, e para resolver problemas. Nenhum deles é necessário para seguir os tutoriais: as partes mostram só os comandos de cada passo. No `fpga0`, os comandos do XRT precisam do `source /opt/xilinx/xrt/setup.sh` e os do Vitis, do `source /tools/Xilinx/Vitis/2024.2/settings64.sh`.

Seções:

1. [Ler o estado das placas](#ler-o-estado-das-placas)
2. [Comandos que alteram a placa](#comandos-que-alteram-a-placa)
3. [Vitis: plataformas, `.xclbin` e relatórios](#vitis-plataformas-xclbin-e-relatorios)
4. [pyxrt pela linha de comando](#pyxrt-pela-linha-de-comando)
5. [No NPAD](#no-npad)

## Ler o estado das placas

Os comandos desta tabela só leem; nenhum altera a placa. O `xbutil` do XRT 2.18 avisa que foi renomeado para `xrt-smi`; os dois nomes funcionam. Com `-f JSON -o arquivo.json`, qualquer relatório sai em JSON, útil para registrar o estado antes e depois de um experimento. `<bdf>` é a função de usuário da placa (`.1`): `0000:81:00.1`, `0000:a1:00.1` ou `0000:e2:00.1`.

| Comando | O que mostra |
|---|---|
| `xbutil examine` | Sistema, versão do XRT e dos drivers, e a lista das placas com shell, UUID e *Device Ready*. |
| `xbutil examine -d <bdf> -r dynamic-regions` | O `.xclbin` carregado, os kernels, quantas vezes rodaram (*Usage*) e se estão ociosos (*IDLE*) ou ocupados. É o relatório mais usado: um *Usage* que não muda entre duas consultas e o estado *IDLE* indicam placa livre. |
| `xbutil examine -d <bdf> -r thermal` | Temperaturas: placa (frente e trás), FPGA, regulador interno e HBM. Em repouso, a FPGA fica em torno de 50 °C. |
| `xbutil examine -d <bdf> -r electrical` | Potência total e máxima (75 W), tensões e correntes dos trilhos. |
| `xbutil examine -d <bdf> -r memory` | Os 32 bancos HBM de 256 MB com temperatura e endereço base, e os contadores de DMA (bytes movidos nos dois sentidos). |
| `xbutil examine -d <bdf> -r platform` | Nome e UUID do shell, estado do P2P e calibração da memória. A linha *ERROR: No such node (description)* aparece em todas as placas; é do relatório do XRT, não da placa. |
| `xbutil examine -d <bdf> -r firewall` | O *firewall* AXI entre o kernel e o shell: *GOOD* é o normal; disparado indica um kernel que acessou endereço inválido. |
| `xbutil examine -d <bdf> -r all` | Todos os relatórios de uma vez. |
| `xbtop -d <bdf>` | Painel ao vivo: processos ligados à placa, memória, potência e temperatura (precisa de terminal interativo, `ssh -t`; sai com `q`). |

## Comandos que alteram a placa

Para usar com critério, e só na placa que você está usando (veja os [cuidados com as placas](parte-2-programar-e-rodar-na-u50/README.md#cuidados-com-as-placas)):

| Comando | Efeito |
|---|---|
| `xbutil program -d <bdf> -u <xclbin>` | Carrega o `.xclbin` na região dinâmica, no lugar do anterior. Não precisa de `root`. |
| `xbutil validate -d <bdf> -r verify` | Carrega o `verify.xclbin` da AMD e roda um "Hello World": prova que o caminho PCIe → kernel funciona. **Substitui** o `.xclbin` que estava carregado. Outros testes: `-r dma`, `-r mem-bw` (banda da HBM), `-r iops`, `-r pcie-link`; `-r all` roda todos. |
| `xbutil reset -d <bdf>` | Reset da placa pelo driver: apaga o `.xclbin` e derruba o que estiver rodando nela. Só quando um kernel travar. |

Os comandos de gestão (`xbmgmt program`, `xbmgmt reset`, `xbflash2`, que gravam a flash ou resetam pela função `.0`) são da administração e exigem `root`; não os use.

<a id="vitis-plataformas-xclbin-e-relatorios" name="vitis-plataformas-xclbin-e-relatorios"></a>

## Vitis: plataformas, `.xclbin` e relatórios

| Comando | O que faz |
|---|---|
| `v++ --version` | A versão do compilador; tem de ser `v2024.2`. |
| `platforminfo -l` | As plataformas que o Vitis enxerga (em `/opt/xilinx/platforms` ou em `PLATFORM_REPO_PATHS`). |
| `platforminfo -p <arquivo.xpfm>` | Os detalhes de uma plataforma: relógios, bancos de memória, interfaces. |
| `xclbinutil --info --input <arquivo.xclbin>` | O conteúdo de um `.xclbin`: kernels, tipo (*Bitstream* ou emulação), plataforma, UUIDs, relógios e o banco de memória de cada argumento. Não toca na placa. |
| `emconfigutil --platform <xpfm> --nd 3 --od <pasta>` | Gera o `emconfig.json` com três placas emuladas, para a emulação (`XCL_EMULATION_MODE` e `EMCONFIG_PATH`). |
| `vitis -a <arquivo>.link_summary` | Abre o Vitis Analyzer com os relatórios da ligação (tempos, recursos, *timing*); o `v++ -l` grava o `.link_summary` ao lado do `.xclbin`. Para a compilação do kernel, o `.compile_summary`. |
| `vitis-run --mode hls --csim --config <cfg> --work_dir <pasta>` | Simulação C de um kernel com o *testbench* do arquivo de configuração; `--cosim` faz a cossimulação C/RTL (depois de `v++ -c --mode hls --config <cfg>`). |
| `vitis -s <script.py>` | A API Python do Vitis: cria componentes e projetos e compila como a IDE faria, sem interface gráfica. |

Para abrir a IDE pelo menu do sistema, sem passar pelo `settings64.sh`, crie um atalho em `~/.local/share/applications/vitis.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=Vitis 2024.2
Exec=bash -c "source <destino>/Vitis/2024.2/settings64.sh && vitis"
Icon=<destino>/Vitis/2024.2/doc/images/ide_icon.png
Terminal=false
```

## pyxrt pela linha de comando

Depois do `setup.sh` do XRT, o Python do `fpga0` enxerga o pyxrt. Duas consultas rápidas:

```bash
python3 -c "import pyxrt; print(pyxrt.enumerate_devices(), 'placa(s)')"
python3 -c "import pyxrt; d = pyxrt.device(0); print(d.get_info(pyxrt.xrt_info_device.bdf), d.get_info(pyxrt.xrt_info_device.name))"
```

Dois detalhes do pyxrt 2.18: `run.wait(ms)` ignora o prazo e bloqueia até o kernel terminar (para saber se acabou sem bloquear, consulte `run.state()`); e os argumentos escalares só podem ser inteiros (um `float` tem de ir num buffer ou como os seus 32 bits num inteiro, como fazem os exemplos das partes IV e V).

## No NPAD

**Rodar de uma vez a partir da máquina pessoal.** Como a *home* é compartilhada entre o login e o `fpga0`, um programa de servidor pode ser enviado e executado num só comando, inclusive dentro de um script (aqui, o `host_fib.py` da parte II, a partir da pasta `parte-2-programar-e-rodar-na-u50` do clone na máquina pessoal):

```bash
scp -P 4422 src/host_fib.py <usuário>@sc2.npad.ufrn.br:FPGA_test/parte-2-programar-e-rodar-na-u50/src/
ssh -p 4422 <usuário>@sc2.npad.ufrn.br 'ssh fpga0 "cd FPGA_test/parte-2-programar-e-rodar-na-u50 && source /opt/xilinx/xrt/setup.sh && python3 src/host_fib.py ../parte-1-gerar-o-xclbin/build_hw/fib.xclbin 0000:81:00.1"'
```

**Código próprio.** Para levar uma pasta sua para o NPAD: `scp -P 4422 -r <pasta> <usuário>@sc2.npad.ufrn.br:FPGA_test/`.

**Python com numpy no `fpga0`.** Os programas dos tutoriais não precisam de numpy, mas quem for além deles vai querer: o `bo.read()` do pyxrt, por exemplo, devolve um vetor numpy. O `fpga0` não tem `pip` nem internet; o caminho é um ambiente conda criado no login, com o **Python 3.10**, a mesma versão do `fpga0`, porque o módulo `pyxrt` é compilado para ela. O Python 3.6 do login não serve: o que for instalado nele com `pip install --user` não aparece para o Python do `fpga0`. No login (o nome `fpga` é uma sugestão; o `--override-channels -c conda-forge` evita o canal `defaults`, cujos termos de uso o `conda` do NPAD não tem aceitos):

```bash
conda create -y -n fpga --override-channels -c conda-forge python=3.10 numpy
```

No `fpga0`, não há o comando `conda`; chame o Python do ambiente pelo caminho, depois do `setup.sh`, que põe o pyxrt no `PYTHONPATH`:

```bash
source /opt/xilinx/xrt/setup.sh
~/.conda/envs/fpga/bin/python -c "import pyxrt, numpy; print(pyxrt.enumerate_devices(), numpy.__version__)"
```

Testado no `fpga0`: o ambiente (267 MB) importa o pyxrt, enxerga as três placas e o `bo.read()` devolve um `ndarray`. Outros pacotes (OpenCV em Python, `scipy`, `pillow`) entram no mesmo `conda create`. Os programas de servidor dos tutoriais rodam igual nesse Python.
