#!/usr/bin/env python3
"""mm3.py: multiplica C = A x B (float, n x n) dividindo as linhas entre várias U50 e confere o resultado.

Cada placa recebe um bloco de linhas de A e a matriz B inteira, calcula o mesmo bloco de
linhas de C, e o programa junta os pedaços. Com mais de uma placa, roda primeiro tudo na
primeira placa e depois dividido entre todas, para mostrar a aceleração.

Uso (no fpga0, depois de "source /opt/xilinx/xrt/setup.sh"):
    python3 mm3.py <xclbin> [n] [placas]
    n: lado das matrizes, múltiplo de 64 entre 64 e 4096; padrão 2048.
    placas: BDFs ou índices separados por vírgula (ex.: 0000:81:00.1,0000:a1:00.1);
            padrão = todas as placas que o XRT enxerga.
Código de saída: 0 = passou, 1 = resultado errado, 2 = uso errado.
"""
import os
import random
import sys
import time
from array import array
from operator import mul

import pyxrt

PARA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_TO_DEVICE
DA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_FROM_DEVICE
TERMINOU = pyxrt.ert_cmd_state.ERT_CMD_STATE_COMPLETED
ERRO = {"ERT_CMD_STATE_ERROR", "ERT_CMD_STATE_ABORT", "ERT_CMD_STATE_TIMEOUT",
        "ERT_CMD_STATE_NORESPONSE", "ERT_CMD_STATE_SKERROR", "ERT_CMD_STATE_SKCRASHED"}
TABELA = [float((b & 15) - 8) for b in range(256)]  # byte sorteado -> inteiro de -8 a 7


def info(dev, campo):
    """Lê uma propriedade da placa; em emulação algumas não existem."""
    try:
        return dev.get_info(campo)
    except Exception:
        return "?"


class Placa:
    """Uma U50 com o xclbin carregado e o kernel pronto para rodar."""

    def __init__(self, ident, xclbin):
        self.dev = pyxrt.device(ident if ":" in ident else int(ident))
        uuid = self.dev.load_xclbin(xclbin)  # grava na placa (se já estiver lá, não regrava)
        self.krnl = pyxrt.kernel(self.dev, uuid, "krnl_mm", pyxrt.kernel.shared)
        self.nome = info(self.dev, pyxrt.xrt_info_device.bdf)


def floats(bo):
    """O buffer visto do servidor como uma lista de floats."""
    return bo.map().cast("B").cast("f")


def matriz_aleatoria(n, semente):
    """n x n com inteiros de -8 a 7 guardados em float: assim C sai exata (nenhuma soma
    passa de 2^24) e a conferência não precisa de tolerância."""
    return array("f", map(TABELA.__getitem__, random.Random(semente).randbytes(n * n)))


def espera_todas(runs, t0):
    """Espera os kernels de todas as placas e anota quando cada um terminou.
    Consulta o estado sem bloquear (run.state()): no pyxrt 2.18, run.wait(ms) ignora o prazo
    e só volta quando o kernel acaba, o que esconderia qual placa terminou primeiro."""
    limite = 6000 if os.environ.get("XCL_EMULATION_MODE") else 600  # segundos
    fim = [None] * len(runs)
    while None in fim:
        for c, run in enumerate(runs):
            if fim[c] is None:
                estado = run.state()  # "???" = rodando (esse estado não tem nome no pyxrt)
                if estado == TERMINOU:
                    fim[c] = time.perf_counter() - t0
                elif estado.name in ERRO:
                    raise RuntimeError(f"o kernel da placa {c} parou com {estado.name}")
        if time.perf_counter() - t0 > limite:
            raise RuntimeError(f"os kernels não terminaram em {limite} s")
        time.sleep(0.0002)
    for run in runs:
        run.wait()  # todas já terminaram: volta na hora e acusa erro, se houver
    return fim


def multiplica(placas, A, B, n):
    """Divide as linhas de A entre as placas, roda todas ao mesmo tempo e junta C."""
    p = len(placas)
    corte = [c * n // p for c in range(p + 1)]  # a placa c fica com as linhas corte[c] .. corte[c+1]-1
    t0 = time.perf_counter()
    partes = []
    for c, placa in enumerate(placas):
        l0, l1 = corte[c], corte[c + 1]
        m = l1 - l0
        grupo = placa.krnl.group_id  # em que memória da placa fica cada argumento
        bo_a = pyxrt.bo(placa.dev, 4 * m * n, pyxrt.bo.normal, grupo(0))
        bo_b = pyxrt.bo(placa.dev, 4 * n * n, pyxrt.bo.normal, grupo(1))
        bo_c = pyxrt.bo(placa.dev, 4 * m * n, pyxrt.bo.normal, grupo(2))
        floats(bo_a)[:] = A[l0 * n:l1 * n]  # só as linhas desta placa
        floats(bo_b)[:] = B  # B inteira
        bo_c.map().cast("B")[:] = bytes(4 * m * n)  # zera C: se o kernel não rodar, a conferência acusa
        for bo in (bo_a, bo_b, bo_c):
            bo.sync(PARA_PLACA)
        partes.append((placa, l0, l1, bo_a, bo_b, bo_c))
    t1 = time.perf_counter()
    # Dá a partida em todas as placas antes de esperar qualquer uma: elas calculam ao mesmo tempo.
    runs = [placa.krnl(bo_a, bo_b, bo_c, l1 - l0, n, n) for placa, l0, l1, bo_a, bo_b, bo_c in partes]
    fim = espera_todas(runs, t1)
    t2 = time.perf_counter()
    C = array("f")
    for *_, bo_c in partes:  # junta os blocos de C na ordem das linhas
        bo_c.sync(DA_PLACA)
        C.frombytes(bo_c.map().cast("B"))
    t3 = time.perf_counter()
    return C, corte, (t1 - t0, t2 - t1, t3 - t2), fim


def confere(A, B, C, n):
    """Confere C = A x B linha a linha sem refazer a multiplicação, que em Python puro levaria
    horas: sorteia um vetor r e compara C·r com A·(B·r) (algoritmo de Freivalds, n² contas em
    vez de n³). Como os valores são inteiros pequenos, as contas são exatas, e uma linha de C
    com qualquer elemento errado só escapa se o sorteio cair num caso de 1 em 2 milhões."""
    rng = random.Random(3)
    r = [rng.randint(-2**20, 2**20) for _ in range(n)]
    Br = [sum(map(mul, B[k * n:(k + 1) * n], r)) for k in range(n)]
    return [i for i in range(n)
            if sum(map(mul, C[i * n:(i + 1) * n], r)) != sum(map(mul, A[i * n:(i + 1) * n], Br))]


def main():
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    caminho = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2048
    if n % 64 or not 64 <= n <= 4096:
        print("n precisa ser múltiplo de 64, de 64 a 4096", file=sys.stderr)
        return 2
    ids = sys.argv[3].split(",") if len(sys.argv) > 3 else [str(i) for i in range(pyxrt.enumerate_devices())]

    t0 = time.perf_counter()
    xclbin = pyxrt.xclbin(caminho)
    placas = [Placa(i, xclbin) for i in ids]
    print(f"xclbin  : {caminho}, carregado em {len(placas)} placa(s) em {time.perf_counter() - t0:.1f} s")
    print(f"placas  : {', '.join(p.nome for p in placas)}")
    A, B = matriz_aleatoria(n, 1), matriz_aleatoria(n, 2)
    print(f"matrizes: {n} x {n} em float ({4 * n * n / 2**20:.1f} MiB cada), inteiros de -8 a 7")

    rodadas = [placas[:1], placas] if len(placas) > 1 else [placas]
    tempos, falhas = [], 0
    for grupo in rodadas:
        C, corte, (envio, kernel, retorno), fim = multiplica(grupo, A, B, n)
        p = len(grupo)
        print(f"\n{p} placa{'s' if p > 1 else ''}: linhas {' + '.join(str(corte[c + 1] - corte[c]) for c in range(p))}")
        print(f"  tempos (ms): envio {1e3 * envio:.1f} | kernel {1e3 * kernel:.1f}"
              f" ({2 * n**3 / kernel / 1e9:.1f} GFLOP/s) | retorno {1e3 * retorno:.1f}")
        if p > 1:
            print("  cada placa terminou em (ms): " + " | ".join(f"{g.nome} {1e3 * t:.1f}" for g, t in zip(grupo, fim)))
        erradas = confere(A, B, C, n)
        for c in range(p):
            ruins = [i for i in erradas if corte[c] <= i < corte[c + 1]]
            if ruins:
                print(f"  placa {grupo[c].nome}: {len(ruins)} linhas erradas, a primeira é a {ruins[0]}")
        print(f"  conferência: {n - len(erradas)} de {n} linhas certas")
        falhas += len(erradas)
        tempos.append(kernel)

    if len(tempos) == 2:
        print(f"\naceleração do kernel com {len(placas)} placas: {tempos[0] / tempos[1]:.2f}x")
    cpu = [sum(A[k] * B[k * n + j] for k in range(n)) for j in range(4)]  # 4 elementos refeitos na CPU
    print(f"C[0][0:4] na placa: {list(C[:4])}, na CPU: {cpu}")
    print(f"TESTE {'FALHOU' if falhas else 'PASSOU'}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
