# Tutoriais das FPGAs Alveo U50 do NPAD

Do código ao kernel rodando no nó `fpga0`: Vitis, XRT e pyxrt.

O NPAD tem três placas AMD Alveo U50 no nó `fpga0`. Estes tutoriais mostram o caminho completo para usá-las: instalar as ferramentas, escrever um kernel em C++, gerar o arquivo `.xclbin` que programa a placa, programar a placa pelo PCIe e rodar o kernel com um programa em Python, lendo o resultado de volta. Depois, três exemplos maiores usam as três placas e uma biblioteca de kernels prontos.

**Para quem é.** Para quem vai usar as placas em pesquisa, de qualquer área, e nunca programou uma FPGA. Supõe familiaridade com o terminal do Linux, `ssh` e Python; não supõe conhecimento de eletrônica digital nem de Verilog/VHDL: os exemplos são em C++, sintetizados pelo Vitis HLS.

## As partes

| Parte | Conteúdo |
|---|---|
| [I. Instalação, criação de projeto e compilação](parte-1-gerar-o-xclbin/README.md) | Instalar o Vitis na máquina pessoal, o kernel de exemplo (Fibonacci) e gerar o `.xclbin` pela interface gráfica, pela linha de comando ou no próprio NPAD. |
| [II. Programação com `.xclbin`](parte-2-programar-e-rodar-na-u50/README.md) | Acesso ao `fpga0`, cuidados com as placas, carregar o `.xclbin`, rodar o kernel com o pyxrt e conferir a saída; emulação sem placa. |
| [III. Multiplicação de matrizes em três placas](parte-3-multiplicacao-de-matrizes/README.md) | O mesmo kernel nas três placas, cada uma com um pedaço dos dados. |
| [IV. Modelagem sísmica 2D em três placas](parte-4-modelagem-sismica/README.md) | A grade dividida entre as placas, com troca de bordas pelo servidor a cada passo de tempo. |
| [V. Rastreamento de cantos em vídeo com o `cornertracker`](parte-5-cornertracker/README.md) | Um exemplo pronto da biblioteca Vitis Vision: quatro kernels num `.xclbin` e um programa de servidor em Python. |
| [Comandos úteis do XRT e do Vitis](comandos-uteis.md) | Para inspecionar as placas, os `.xclbin` e as plataformas. Não são necessários para seguir os tutoriais. |

As partes I e II são a base. As partes III, IV e V são independentes entre si e supõem as duas primeiras.

## Os arquivos

Cada parte é uma pasta com a página (`README.md`), os códigos que ela usa (kernels em C++ e programas de servidor em Python, comentados) e as figuras (`img/`). Os comandos supõem o repositório clonado em `~/FPGA_test`, na sua *home* do NPAD. O login do NPAD tem internet e compartilha a *home* com o `fpga0`, então o que for clonado pelo login aparece no `fpga0`:

```bash
ssh -p 4422 <usuário>@sc2.npad.ufrn.br
git -c index.threads=1 clone <url-deste-repositório> ~/FPGA_test
```

O `-c index.threads=1` evita o limite de *threads* por usuário do login. Na máquina pessoal, para gerar o `.xclbin` localmente, clone na mesma pasta. O que a compilação e os exemplos geram (`build_*/`, `.xclbin`, quadros de vídeo, resultados) fica nas pastas das partes e está no `.gitignore`.

Os `.xclbin` não vêm no repositório: cada usuário gera os seus, uma vez (1 a 2 h cada), e as *homes* do NPAD são privadas.

<a id="convencoes" name="convencoes"></a>

## Convenções

Comandos aparecem em blocos de código, um por linha; o que estiver entre `<...>` você substitui. `<usuário>` é o seu usuário no NPAD; `<destino>` é a pasta onde o Vitis foi instalado na sua máquina (por exemplo `/opt/Xilinx`); `<bdf>` é o endereço PCIe de uma placa (tabela na parte II). As notas destacadas (**Nota.**, **Atenção.**) marcam pontos de atenção.

**O que foi testado.** Tudo o que está marcado como *testado* foi executado no `fpga0` (Vitis 2024.2.2, XRT 2.18.179) e na máquina pessoal do autor (Vitis 2024.2). Os passos da interface gráfica foram conferidos no código da própria IDE, mas sem tela no `fpga0`; onde um rótulo puder variar, o texto diz.

Gustavo Carvalho, NPAD – UFRN. Versão de 6 de dezembro de 2026.
