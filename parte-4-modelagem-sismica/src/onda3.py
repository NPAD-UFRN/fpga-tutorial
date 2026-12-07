#!/usr/bin/env python3
"""onda3.py: equação da onda acústica 2D dividida em faixas entre várias U50, com troca de bordas pelo servidor.

Cada placa calcula uma faixa horizontal da grade. A cada passo de tempo, o kernel de cada placa
atualiza a sua faixa; depois o servidor copia as linhas da beirada de cada faixa para a borda da faixa
vizinha (o estêncil de ordem 8 usa 4 vizinhos de cada lado). Essa troca é a comunicação entre as
placas: elas não se falam diretamente, então tudo passa pela memória do servidor, pelo PCIe.
Com k > 1, a troca acontece só a cada k passos, com bordas de 4k linhas: menos trocas, mas cada placa
refaz contas na borda (a parte válida da borda encolhe 4 linhas por passo até a troca seguinte).

Uso (no fpga0, depois de "source /opt/xilinx/xrt/setup.sh"):
    python3 onda3.py <xclbin> [n] [passos] [k] [placas]
    n: lado da grade (n x n pontos, 10 m entre pontos), de 64 a 3072; padrão 2048.
    passos: passos de tempo de 2 ms; padrão 0,75 n (mínimo 200): a onda atravessa as fronteiras das faixas.
    k: com mais de uma placa, roda também trocando a cada k passos; padrão 1 (só a troca a cada passo).
    placas: BDFs ou índices separados por vírgula; padrão = todas as placas que o XRT enxerga.
Roda tudo na primeira placa, depois dividido entre todas, e confere se o campo final é idêntico bit a bit.
Em grades pequenas, também refaz a conta na CPU. Grava o campo final em onda_<n>.pgm (tons de cinza).
Código de saída: 0 = passou, 1 = resultado diferente, 2 = uso errado.
"""
import math
import sys
import time
from array import array

import pyxrt

R = 4  # raio do estêncil, o mesmo do kernel
H, DT, F0 = 10.0, 0.002, 10.0  # espaçamento (m), passo de tempo (s), frequência da fonte Ricker (Hz)
V1, V2 = 1500.0, 2250.0  # velocidade acima e abaixo da interface (m/s), que fica a 60 % da altura
COEF = (-205.0 / 36.0, 8.0 / 5.0, -1.0 / 5.0, 8.0 / 315.0, -1.0 / 560.0)  # os mesmos do kernel
PARA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_TO_DEVICE
DA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_FROM_DEVICE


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
        uuid = self.dev.load_xclbin(xclbin)
        self.krnl = pyxrt.kernel(self.dev, uuid, "krnl_onda", pyxrt.kernel.shared)
        self.nome = info(self.dev, pyxrt.xrt_info_device.bdf)


def bytes_de(bo):
    """O buffer visto do servidor, byte a byte."""
    return bo.map().cast("B")


def modelo(n):
    """c = (v dt / h)^2 em cada ponto: duas camadas, com a interface a 60 % da altura."""
    c1, c2 = (V1 * DT / H) ** 2, (V2 * DT / H) ** 2
    interface = int(0.6 * n)
    return array("f", [c1]) * (interface * n) + array("f", [c2]) * ((n - interface) * n)


def ricker(passos):
    """Amplitude da fonte em cada passo: pulso de Ricker de F0 Hz, com pico em 1,2 / F0 s."""
    serie = array("f")
    for t in range(passos):
        a = (math.pi * F0 * (t * DT - 1.2 / F0)) ** 2
        serie.append((1 - 2 * a) * math.exp(-a))
    return serie


class Faixa:
    """A parte da grade que fica numa placa: as linhas internas g0 .. g1-1 e as bordas de cima (ht linhas)
    e de baixo (hb linhas). Guarda três campos que se revezam (anterior, atual, novo), c e a fonte."""

    def __init__(self, placa, n, g0, g1, ht, hb, cmod, serie, fonte):
        self.placa, self.n, self.g0, self.g1, self.ht, self.hb = placa, n, g0, g1, ht, hb
        self.M = (g1 - g0) + ht + hb
        self.l0 = g0 - ht  # linha da grade que é a linha 0 desta faixa
        tam = 4 * self.M * n
        grupo = placa.krnl.group_id  # em que memória da placa fica cada argumento
        self.p = [pyxrt.bo(placa.dev, tam, pyxrt.bo.normal, grupo(0)) for _ in range(3)]  # anterior, atual, novo
        self.c = pyxrt.bo(placa.dev, tam, pyxrt.bo.normal, grupo(2))
        self.f = pyxrt.bo(placa.dev, 4 * len(serie), pyxrt.bo.normal, grupo(4))
        bytes_de(self.c)[:] = memoryview(cmod).cast("B")[4 * self.l0 * n:4 * (self.l0 + self.M) * n]
        bytes_de(self.f)[:] = memoryview(serie).cast("B")
        for bo in self.p:
            bytes_de(bo)[:] = bytes(tam)  # campo inicial zero, bordas incluídas
        for bo in (*self.p, self.c, self.f):
            bo.sync(PARA_PLACA)
        si, sj = fonte  # a faixa injeta a fonte se a calcula, mesmo que seja na borda larga
        self.fi = si - self.l0 if R <= si - self.l0 < self.M - R else -1
        self.fj = sj

    def passo(self, t):
        """Dá a partida no kernel deste passo (não espera)."""
        ant, atu, nov = self.p
        return self.placa.krnl(ant, atu, self.c, nov, self.f, self.M, self.n, self.fi, self.fj, t)

    def gira(self):
        """Depois do passo: o atual vira anterior, o novo vira atual e o anterior vira o próximo novo."""
        self.p = [self.p[1], self.p[2], self.p[0]]


def sync_parcial(bo, sentido, tam, o):
    """bo.sync de tam bytes a partir do byte o, dividido na fronteira de 4 KB. Na emulação hw_emu do XRT 2.18,
    um sync parcial de até 4 KB que começa no meio de uma página de 4 KB e passa para a seguinte só copia o
    pedaço da primeira página, sem aviso. Dividido, cada pedaço cabe numa página ou começa no início de uma."""
    fronteira = (o // 4096 + 1) * 4096
    if o % 4096 and o + tam > fronteira:
        bo.sync(sentido, fronteira - o, o)
        bo.sync(sentido, o + tam - fronteira, fronteira)
    else:
        bo.sync(sentido, tam, o)


def copia(orig, l_orig, dest, l_dest, linhas, n):
    """Copia linhas de uma placa para outra, passando pela memória do servidor."""
    tam, o, d = 4 * linhas * n, 4 * l_orig * n, 4 * l_dest * n
    sync_parcial(orig, DA_PLACA, tam, o)  # placa de origem -> servidor
    bytes_de(dest)[d:d + tam] = bytes_de(orig)[o:o + tam]
    sync_parcial(dest, PARA_PLACA, tam, d)  # servidor -> placa de destino


def troca(faixas, campos, h):
    """Copia as h linhas internas da beirada de cada faixa para a borda da faixa vizinha."""
    for a, b in zip(faixas, faixas[1:]):  # a fica logo acima de b
        for q in campos:  # 1 = campo atual, 0 = anterior
            copia(a.p[q], a.M - 2 * h, b.p[q], 0, h, a.n)  # fim do interior de a -> borda de cima de b
            copia(b.p[q], h, a.p[q], a.M - h, h, a.n)  # começo do interior de b -> borda de baixo de a


def simula(placas, n, passos, k, cmod, serie, fonte):
    """Roda a simulação com a grade dividida entre as placas; devolve o campo final e os tempos."""
    p, h = len(placas), k * R
    corte = [R + c * (n - 2 * R) // p for c in range(p + 1)]  # linhas internas de cada faixa
    if p > 1 and min(b - a for a, b in zip(corte, corte[1:])) < h:
        raise ValueError(f"faixas de menos de {h} linhas: diminua k ou aumente n")
    faixas = [Faixa(pl, n, corte[c], corte[c + 1], R if c == 0 else h, R if c == p - 1 else h, cmod, serie, fonte)
              for c, pl in enumerate(placas)]
    t_kernel = t_troca = 0.0
    trocas = 0
    for t in range(passos):
        a = time.perf_counter()
        runs = [fx.passo(t) for fx in faixas]  # partida em todas antes de esperar qualquer uma
        for run in runs:
            run.wait()
        b = time.perf_counter()
        for fx in faixas:
            fx.gira()
        if p > 1 and (t + 1) % k == 0:
            troca(faixas, (1,) if k == 1 else (1, 0), h)  # com k = 1 basta o campo atual
            trocas += 1
        t_kernel += b - a
        t_troca += time.perf_counter() - b
    campo = array("f", bytes(4 * n * n))  # junta as faixas; a borda fixa do domínio fica zero
    vista = memoryview(campo).cast("B")
    for fx in faixas:
        atu, o, tam = fx.p[1], 4 * fx.ht * n, 4 * (fx.g1 - fx.g0) * n
        sync_parcial(atu, DA_PLACA, tam, o)
        vista[4 * fx.g0 * n:4 * fx.g0 * n + tam] = bytes_de(atu)[o:o + tam]
    return campo, [b - a for a, b in zip(corte, corte[1:])], t_kernel, t_troca, trocas


def referencia_cpu(n, passos, cmod, serie, fonte):
    """A mesma conta na CPU, em Python puro e precisão dupla. Lenta: só para grades pequenas."""
    C0, A1, A2, A3, A4 = COEF
    c = list(cmod)
    n2, n3, n4 = 2 * n, 3 * n, 4 * n
    ant, atu = [0.0] * (n * n), [0.0] * (n * n)
    for t in range(passos):
        nov = [0.0] * (n * n)
        for i in range(R, n - R):
            for q in range(i * n + R, i * n + n - R):
                pc = atu[q]
                s1 = (atu[q - 1] + atu[q + 1]) + (atu[q - n] + atu[q + n])
                s2 = (atu[q - 2] + atu[q + 2]) + (atu[q - n2] + atu[q + n2])
                s3 = (atu[q - 3] + atu[q + 3]) + (atu[q - n3] + atu[q + n3])
                s4 = (atu[q - 4] + atu[q + 4]) + (atu[q - n4] + atu[q + n4])
                nov[q] = (2 * pc - ant[q]) + c[q] * ((((C0 * pc + A1 * s1) + A2 * s2) + A3 * s3) + A4 * s4)
        nov[fonte[0] * n + fonte[1]] += serie[t]
        ant, atu = atu, nov
    return atu


def grava_pgm(caminho, campo, n):
    """Imagem em tons de cinza: 128 = zero, claro = positivo, escuro = negativo (satura em 1/3 do máximo)."""
    escala = max(map(abs, campo)) / 3 or 1.0
    with open(caminho, "wb") as arq:
        arq.write(f"P5\n{n} {n}\n255\n".encode())
        arq.write(bytes(int(128 + 127 * max(-1.0, min(1.0, x / escala))) for x in campo))


def main():
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    caminho = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2048
    passos = int(sys.argv[3]) if len(sys.argv) > 3 else max(200, int(0.75 * n))
    k = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    if not 64 <= n <= 3072 or passos < 1 or k < 1:
        print("n precisa estar entre 64 e 3072, e passos e k precisam ser positivos", file=sys.stderr)
        return 2
    ids = sys.argv[5].split(",") if len(sys.argv) > 5 else [str(i) for i in range(pyxrt.enumerate_devices())]

    t0 = time.perf_counter()
    xclbin = pyxrt.xclbin(caminho)
    placas = [Placa(i, xclbin) for i in ids]
    print(f"xclbin  : {caminho}, carregado em {len(placas)} placa(s) em {time.perf_counter() - t0:.1f} s")
    print(f"placas  : {', '.join(p.nome for p in placas)}")
    cmod, serie, fonte = modelo(n), ricker(passos), (n // 2, n // 2)
    print(f"grade   : {n} x {n} pontos de {H:.0f} m, {passos} passos de {1e3 * DT:.0f} ms, fonte de {F0:.0f} Hz"
          f" em {fonte}, {V1:.0f} m/s acima da linha {int(0.6 * n)} e {V2:.0f} m/s abaixo")

    rodadas = [(placas[:1], 1)]
    if len(placas) > 1:
        rodadas.append((placas, 1))
        if k > 1:
            rodadas.append((placas, k))
    ref = t_ref = None
    falhas = 0
    for grupo, kk in rodadas:
        t0 = time.perf_counter()
        campo, linhas, t_kernel, t_troca, trocas = simula(grupo, n, passos, kk, cmod, serie, fonte)
        total = time.perf_counter() - t0
        p = len(grupo)
        modo = "" if p == 1 else (", troca a cada passo" if kk == 1 else f", troca a cada {kk} passos")
        print(f"\n{p} placa{'s' if p > 1 else ''}{modo} (linhas {' + '.join(map(str, linhas))})")
        print(f"  {total:.2f} s no total: kernel {t_kernel:.2f} s"
              f" ({(n - 2 * R) ** 2 * passos / t_kernel / 1e6:.0f} Mpontos/s)"
              + (f", trocas {t_troca:.2f} s ({trocas} trocas, {1e3 * t_troca / trocas:.2f} ms cada)" if trocas else ""))
        if ref is None:
            ref, t_ref = campo, total
            continue
        iguais = campo.tobytes() == ref.tobytes()
        if not iguais:
            difs = sum(1 for x, y in zip(campo, ref) if x != y)
            print(f"  DIFERENTE do campo de 1 placa em {difs} de {n * n} pontos")
            falhas += 1
        print(f"  aceleração {t_ref / total:.2f}x; campo final {'idêntico ao' if iguais else 'diferente do'} de 1 placa")

    print(f"\nmaior |p| no fim: {max(map(abs, ref)):.4g}")
    if (n - 2 * R) ** 2 * passos <= 3e6:  # na CPU, só grades pequenas (alguns segundos)
        cpu = referencia_cpu(n, passos, cmod, serie, fonte)
        dif = max(abs(x - y) for x, y in zip(ref, cpu)) / (max(map(abs, cpu)) or 1.0)
        print(f"CPU (Python, precisão dupla): diferença máxima relativa {dif:.1e}")
        if dif > 1e-3:
            falhas += 1
    nome = f"onda_{n}.pgm"
    grava_pgm(nome, ref, n)
    print(f"imagem  : {nome}")
    print(f"TESTE {'FALHOU' if falhas else 'PASSOU'}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
