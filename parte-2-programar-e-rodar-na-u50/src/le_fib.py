#!/usr/bin/env python3
"""le_fib.py: roda o krnl_fib numa U50 e mostra a saída da placa, sem conferir na CPU.

Uso (no fpga0, depois de "source /opt/xilinx/xrt/setup.sh"):
    python3 le_fib.py <xclbin> [placa] [n] [mostrar]
    placa: BDF da função de usuário (ex.: 0000:81:00.1) ou índice do XRT; padrão 0.
    n: quantos números o kernel calcula; padrão 1048576.
    mostrar: quantos números iniciais imprimir; padrão 20.
"""
import sys
import time

import pyxrt


def info(dev, campo):
    """Lê uma propriedade da placa; em emulação algumas não existem."""
    try:
        return dev.get_info(campo)
    except Exception:
        return "?"


def main():
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    caminho = sys.argv[1]
    placa = sys.argv[2] if len(sys.argv) > 2 else "0"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 1 << 20
    mostrar = min(n, int(sys.argv[4]) if len(sys.argv) > 4 else 20)

    dev = pyxrt.device(placa if ":" in placa else int(placa))  # abre a placa
    arquivo = pyxrt.xclbin(caminho)                              # lê o .xclbin do disco
    nome_kernel = arquivo.get_kernels()[0].get_name()            # o kernel que está dentro dele
    uuid = dev.load_xclbin(arquivo)                              # grava na placa (se já estiver lá, não regrava)
    krnl = pyxrt.kernel(dev, uuid, nome_kernel, pyxrt.kernel.shared)

    print(f"placa   : {info(dev, pyxrt.xrt_info_device.bdf)} ({info(dev, pyxrt.xrt_info_device.name)})")
    print(f"xclbin  : {caminho} (UUID {uuid.to_string()})")
    print(f"kernel  : {nome_kernel}")

    tamanho = 8 * n                                              # n números de 64 bits
    bo = pyxrt.bo(dev, tamanho, pyxrt.bo.normal, krnl.group_id(0))  # buffer na HBM ligada ao argumento "out"
    saida = bo.map().cast("B").cast("Q")                         # espelho do buffer na memória do servidor
    for i in range(mostrar):
        saida[i] = 0  # zera o início: se o kernel não rodar, aparecem zeros em vez de restos de outra execução
    bo.sync(pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_TO_DEVICE, 8 * mostrar, 0)

    t0 = time.perf_counter()
    run = krnl(bo, n)                                            # escreve os argumentos e dá a partida
    estado = run.wait()                                          # espera o kernel terminar
    t1 = time.perf_counter()
    bo.sync(pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_FROM_DEVICE, 8 * mostrar, 0)  # traz só o início

    print(f"execução: {estado}, {1e3 * (t1 - t0):.3f} ms para {n} números")
    print(f"os {mostrar} primeiros:")
    for i in range(mostrar):
        print(f"  F({i}) = {saida[i]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
