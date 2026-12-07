#!/usr/bin/env python3
"""host_fib.py: roda o krnl_fib numa Alveo U50 com o pyxrt e confere a sequência na CPU.

Uso (no fpga0, depois de "source /opt/xilinx/xrt/setup.sh"):
    python3 host_fib.py <xclbin> [placa] [n]
    placa: BDF da função de usuário (ex.: 0000:81:00.1) ou índice do XRT (0, 1, 2); padrão 0.
    n: quantos números da sequência calcular; padrão 1048576.
Em emulação (XCL_EMULATION_MODE=sw_emu ou hw_emu), a placa é o índice 0 do dispositivo emulado.
Código de saída: 0 = passou, 1 = resultado difere da CPU, 2 = uso errado.
"""
import sys
import time
from array import array

import pyxrt  # o XRT em Python; vem com o XRT (/opt/xilinx/xrt/python, que o setup.sh põe no PYTHONPATH)

MASCARA_64 = (1 << 64) - 1  # o kernel soma em uint64_t: depois de F(93) o valor segue módulo 2^64


def main():
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    caminho = sys.argv[1]
    placa = sys.argv[2] if len(sys.argv) > 2 else "0"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 1 << 20
    if n < 1:
        print("n precisa ser pelo menos 1", file=sys.stderr)
        return 2
    nbytes = 8 * n  # cada número ocupa 8 bytes (uint64_t)

    # 1. Abre a placa: pyxrt.device aceita o índice (0, 1, 2, na ordem do "xbutil examine") ou o BDF.
    dev = pyxrt.device(placa if ":" in placa else int(placa))
    t0 = time.perf_counter()
    # 2. Carrega o .xclbin na região do usuário da placa. Se ele já estiver carregado, o XRT não regrava.
    #    Devolve o UUID do .xclbin, que identifica o que está na placa.
    uuid = dev.load_xclbin(pyxrt.xclbin(caminho))
    t1 = time.perf_counter()
    # 3. Pega o kernel pelo nome da função em C (o mesmo do -k do v++). "shared": outros processos
    #    também podem abrir o mesmo kernel.
    krnl = pyxrt.kernel(dev, uuid, "krnl_fib", pyxrt.kernel.shared)
    print(f"placa        : {placa}")
    print(f"xclbin       : {caminho}, carregado em {1e3 * (t1 - t0):.0f} ms")

    # 4. Buffer na memória da placa (HBM) para o argumento 0 do kernel (out). krnl.group_id(0) diz em
    #    qual banco de memória o argumento 0 foi ligado no .xclbin (HBM[0], por padrão).
    #    bo.normal = buffer comum, com um espelho na memória do servidor.
    bo = pyxrt.bo(dev, nbytes, pyxrt.bo.normal, krnl.group_id(0))
    # 5. bo.map() dá acesso ao espelho no servidor (um memoryview); aqui ele é visto como inteiros
    #    de 64 bits sem sinal ("Q"). (bo.read() devolve numpy, que o Python do fpga0 não tem.)
    saida = bo.map().cast("B").cast("Q")
    saida[:] = array("Q", bytes(nbytes))  # zera a saída também na placa: um resultado velho não passa por novo
    # 6. sync copia o espelho para a placa (TO_DEVICE) ou da placa para o espelho (FROM_DEVICE):
    #    tamanho em bytes e deslocamento.
    bo.sync(pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_TO_DEVICE, nbytes, 0)

    t2 = time.perf_counter()
    # 7. Chama o kernel como uma função, com os argumentos na ordem da assinatura em C: krnl_fib(out, n).
    #    A chamada volta na hora com um objeto "run"; run.wait() espera o kernel terminar.
    run = krnl(bo, n)
    run.wait()
    t3 = time.perf_counter()
    # 8. Traz o resultado da placa para o espelho; a partir daqui, "saida" tem os números calculados.
    bo.sync(pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_FROM_DEVICE, nbytes, 0)
    t4 = time.perf_counter()

    # 9. Confere na CPU: a mesma conta, em Python, com a mesma regra de 64 bits.
    n_erros, primeiros = 0, []
    a, b = 0, 1  # F(i) e F(i+1)
    for i in range(n):
        if saida[i] != a:
            n_erros += 1
            if len(primeiros) < 5:
                primeiros.append((i, a))
        a, b = b, (a + b) & MASCARA_64
    for i, esperado in primeiros:
        print(f"diferença em F({i}): CPU {esperado}, placa {saida[i]}")

    print(f"F(0) a F(9)  : {', '.join(str(v) for v in saida[:10])}")
    if n > 93:
        print(f"F(93)        : {saida[93]} (o maior que cabe em 64 bits)")
    print(f"números      : {n} ({nbytes / 2**20:.1f} MiB)")
    print(f"tempos (ms)  : kernel {1e3 * (t3 - t2):.3f} | retorno {1e3 * (t4 - t3):.2f}")
    print(f"TESTE {'FALHOU' if n_erros else 'PASSOU'}: {n_erros} de {n} números diferem da CPU")
    return 1 if n_erros else 0


if __name__ == "__main__":
    sys.exit(main())
