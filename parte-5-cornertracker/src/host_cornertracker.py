#!/usr/bin/env python3
"""host_cornertracker.py: roda os quatro kernels do cornertracker (Vitis Vision) numa Alveo U50 com o pyxrt.

Detecta cantos (Harris) num quadro e os acompanha até o quadro seguinte pelo fluxo óptico denso em pirâmide,
par a par, como o programa em C++ do exemplo, mas em Python puro: sem numpy nem OpenCV, que o Python do fpga0
não tem. Lê os quadros em PGM (tons de cinza, 8 bits, até 1920 x 1080, todos do mesmo tamanho) e grava, para
cada par, um PNG do quadro de chegada com os cantos em vermelho e o deslocamento de cada um em amarelo, e um
arquivo de texto com a lista de cantos.

Uso (no fpga0, depois de "source /opt/xilinx/xrt/setup.sh"):
    python3 host_cornertracker.py <xclbin> <placa> <pasta_de_saida> <quadro0.pgm> <quadro1.pgm> [quadro2.pgm ...]
                                  [--limiar 20000] [--harris-a-cada 5] [--sem-rastro]
    placa: BDF (ex.: 0000:81:00.1) ou índice do XRT (0, 1, 2).
    Com Q quadros, processa Q-1 pares (quadro i -> quadro i+1). Os cantos são detectados no primeiro quadro
    e redetectados depois de cada --harris-a-cada pares; nos outros pares, vêm do rastreamento.
    --limiar: limiar do detector de Harris (o exemplo da AMD usa 20000); --sem-rastro: não desenha o deslocamento.
Saída: <pasta>/par_<i>.png e <pasta>/par_<i>.txt (uma linha por canto: x y x_anterior y_anterior).
Código de saída: 0 = rodou, 2 = uso errado.
"""
import argparse
import struct
import sys
import time
import zlib
from pathlib import Path

import pyxrt

# os mesmos valores de config/xf_config_params.h, fixados no .xclbin
ALTURA_MAX, LARGURA_MAX = 1080, 1920
NIVEIS = 5  # níveis da pirâmide
ITERACOES = 5  # iterações do fluxo óptico em cada nível
MAX_CANTOS = 10000
PARA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_TO_DEVICE
DA_PLACA = pyxrt.xclBOSyncDirection.XCL_BO_SYNC_BO_FROM_DEVICE
VERMELHO, AMARELO = (255, 0, 0), (255, 220, 0)


def bits_de_float(v):
    """Os 32 bits de um float, como int: o pyxrt só passa escalares inteiros, e o registrador é o mesmo."""
    return struct.unpack("<i", struct.pack("<f", v))[0]


def le_pgm(caminho):
    """Lê um PGM binário (P5) de 8 bits; devolve (largura, altura, bytes dos pixels, linha a linha)."""
    dados = Path(caminho).read_bytes()
    campos, pos = [], 0
    while len(campos) < 4:  # P5, largura, altura, valor máximo; comentários começam por #
        while dados[pos:pos + 1].isspace():
            pos += 1
        if dados[pos:pos + 1] == b"#":
            pos = dados.index(b"\n", pos) + 1
            continue
        fim = pos
        while not dados[fim:fim + 1].isspace():
            fim += 1
        campos.append(dados[pos:fim])
        pos = fim
    pos += 1  # o único espaço em branco depois do valor máximo
    if campos[0] != b"P5" or campos[3] != b"255":
        sys.exit(f"{caminho}: só PGM binário (P5) de 8 bits")
    largura, altura = int(campos[1]), int(campos[2])
    if largura > LARGURA_MAX or altura > ALTURA_MAX:
        sys.exit(f"{caminho}: {largura} x {altura} passa do máximo do kernel, {LARGURA_MAX} x {ALTURA_MAX}")
    return largura, altura, dados[pos:pos + largura * altura]


def grava_png(caminho, largura, altura, rgb):
    """Grava um PNG RGB de 8 bits a partir dos bytes dos pixels (3 por pixel, linha a linha)."""
    def bloco(tipo, conteudo):
        return struct.pack(">I", len(conteudo)) + tipo + conteudo + struct.pack(">I", zlib.crc32(tipo + conteudo))
    passo = 3 * largura
    linhas = b"".join(b"\x00" + rgb[i:i + passo] for i in range(0, altura * passo, passo))  # filtro 0 em cada linha
    Path(caminho).write_bytes(b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0))
                              + bloco(b"IDAT", zlib.compress(linhas, 6)) + bloco(b"IEND", b""))


def pinta(rgb, largura, altura, x, y, cor):
    if 0 <= x < largura and 0 <= y < altura:
        rgb[3 * (y * largura + x):3 * (y * largura + x) + 3] = bytes(cor)


def desenha_canto(rgb, largura, altura, x, y, cor):
    """O mesmo losango de 13 pixels que o cv::circle(raio 2, preenchido) do programa em C++ desenha."""
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if abs(dx) + abs(dy) <= 2:
                pinta(rgb, largura, altura, x + dx, y + dy, cor)


def desenha_segmento(rgb, largura, altura, x0, y0, x1, y1, cor):
    """Segmento de (x0, y0) a (x1, y1) pelo algoritmo de Bresenham."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    erro = dx + dy
    while True:
        pinta(rgb, largura, altura, x0, y0, cor)
        if x0 == x1 and y0 == y1:
            return
        e2 = 2 * erro
        if e2 >= dy:
            erro, x0 = erro + dy, x0 + sx
        if e2 <= dx:
            erro, y0 = erro + dx, y0 + sy


class Rastreador:
    """Os quatro kernels do cornertracker numa placa, com os buffers de um par de quadros."""

    def __init__(self, caminho_xclbin, placa, largura, altura, limiar):
        self.largura, self.altura, self.limiar = largura, altura, limiar
        # 1. A placa, o .xclbin e os quatro kernels, pelo nome de cada função em C.
        self.dev = pyxrt.device(placa if ":" in placa else int(placa))
        t0 = time.perf_counter()
        uuid = self.dev.load_xclbin(pyxrt.xclbin(caminho_xclbin))  # se já estiver na placa, não regrava
        self.t_carga = time.perf_counter() - t0
        k = lambda nome: pyxrt.kernel(self.dev, uuid, nome, pyxrt.kernel.shared)
        self.k_harris, self.k_piramide = k("cornerTracker"), k("pyr_down_accel")
        self.k_fluxo, self.k_atualiza = k("pyr_dense_optical_flow_accel"), k("cornerupdate_accel")
        # 2. Os tamanhos dos níveis da pirâmide: cada nível tem a metade (arredondada para cima) do anterior.
        self.tam = [(altura, largura)]
        for _ in range(NIVEIS - 1):
            h, w = self.tam[-1]
            self.tam.append(((h + 1) // 2, (w + 1) // 2))
        # 3. Os buffers na memória da placa (todos no banco HBM[0], que é o ligado a todos os argumentos).
        grupo = self.k_fluxo.group_id(0)
        bo = lambda nbytes: pyxrt.bo(self.dev, (nbytes + 63) // 64 * 64, pyxrt.bo.normal, grupo)
        self.piramide = [[bo(h * w) for h, w in self.tam] for _ in range(2)]  # [quadro][nível], 1 byte por pixel
        # O vetor (u, v) de cada pixel, 2 x 16 bits. Uma linha a mais, zerada: o kernel de atualização lê os
        # vizinhos de baixo de cada canto sem conferir a última linha.
        self.fluxo = [bo(4 * (altura + 1) * largura + 4) for _ in range(2)]
        self.fluxo_zero = bo(4 * self.tam[-1][0] * self.tam[-1][1])  # a entrada da primeira chamada: fluxo nulo
        self.lista = bo(4 * MAX_CANTOS)  # um canto por palavra de 32 bits: linha << 16 | coluna
        self.lista_fix = bo(8 * MAX_CANTOS)  # posição com 5 bits de fração (1/32 de pixel) e a marca de descarte
        self.params = bo(12)  # [número de cantos, limiar do Harris, redetectar?]
        for b in (*self.fluxo, self.fluxo_zero, self.lista, self.lista_fix):
            self.zera(b)
        self.posicao = []  # posição atual de cada canto (x, y), com fração; None = descartado

    @staticmethod
    def zera(b):
        b.map().cast("B")[:] = bytes(b.size())
        b.sync(PARA_PLACA)

    @staticmethod
    def roda(run):
        run.wait()

    def par(self, anterior, atual, redetecta, n_cantos):
        """Um par de quadros: devolve (n_cantos, lista de (x, y, x_anterior, y_anterior) dos cantos válidos,
        tempos por etapa em segundos)."""
        h0, w0 = self.tam[0]
        tempos = {}
        for q, pixels in ((0, anterior), (1, atual)):  # os dois quadros vão para o nível 0 da pirâmide
            self.piramide[q][0].map().cast("B")[:h0 * w0] = pixels
            self.piramide[q][0].sync(PARA_PLACA, h0 * w0, 0)

        # 4. Harris no quadro anterior: só quando a lista de cantos é (re)iniciada. O programa em C++ roda o
        #    kernel em todo par, mas só adota a lista nova quando redetecta.
        t0 = time.perf_counter()
        if redetecta:
            self.zera(self.lista)
            self.zera(self.lista_fix)
            self.params.map().cast("B")[:12] = struct.pack("<III", 0, self.limiar, 1)
            self.params.sync(PARA_PLACA, 12, 0)
            self.roda(self.k_harris(self.piramide[0][0], self.lista, self.params, h0, w0))
            self.params.sync(DA_PLACA, 12, 0)
            n_cantos = struct.unpack("<I", self.params.map().cast("B")[:4])[0]
            self.lista.sync(DA_PLACA, 4 * n_cantos, 0)
            vista = self.lista.map().cast("B").cast("I")
            self.posicao = [(vista[i] & 0xFFFF, vista[i] >> 16) for i in range(n_cantos)]  # (coluna, linha)
        tempos["harris"] = time.perf_counter() - t0

        # 5. Pirâmide: cada chamada reduz os dois quadros de um nível para o seguinte.
        t0 = time.perf_counter()
        for n in range(NIVEIS - 1):
            (h, w), (h2, w2) = self.tam[n], self.tam[n + 1]
            self.roda(self.k_piramide(self.piramide[0][n], self.piramide[0][n + 1],
                                      self.piramide[1][n], self.piramide[1][n + 1], h, w, h2, w2))
        tempos["piramide"] = time.perf_counter() - t0

        # 6. Fluxo óptico: do nível mais grosso ao original, ITERACOES chamadas por nível. Cada chamada lê o fluxo
        #    da anterior (no primeiro passo de um nível, o do nível de cima, que o kernel amplia) e grava o novo;
        #    os dois buffers se revezam. A primeira chamada de todas parte de um fluxo nulo: mesmo com init_flag,
        #    o kernel usa o que lê, e o resultado mudaria com o que sobrou do par anterior.
        t0 = time.perf_counter()
        entrada, saida = self.fluxo
        for n in range(NIVEIS - 1, -1, -1):
            h, w = self.tam[n]
            for it in range(ITERACOES):
                amplia = it == 0 and n != NIVEIS - 1
                h_ent, w_ent = self.tam[n + 1] if amplia else (h, w)
                escala = (h_ent - 1) / (h - 1)  # 0,5 ao ampliar, 1 nas outras
                inicia = it == 0 and n == NIVEIS - 1  # no topo, começa do fluxo zero
                origem = self.fluxo_zero if inicia else entrada
                self.roda(self.k_fluxo(self.piramide[0][n], self.piramide[1][n], origem, saida, n, int(amplia),
                                       bits_de_float(escala), int(inicia), h, w, h, w, h_ent, w_ent, h, w))
                entrada, saida = saida, entrada
        fluxo_final = entrada  # a saída da última chamada
        tempos["fluxo"] = time.perf_counter() - t0

        # 7. Atualização: move cada canto pelo fluxo interpolado na sua posição; quem sai da imagem é descartado.
        t0 = time.perf_counter()
        self.roda(self.k_atualiza(self.lista_fix, self.lista, n_cantos, fluxo_final, int(redetecta), h0, w0))
        self.lista.sync(DA_PLACA, 4 * n_cantos, 0)
        self.lista_fix.sync(DA_PLACA, 8 * n_cantos, 0)
        tempos["atualiza"] = time.perf_counter() - t0

        # 8. Lê a lista: a posição arredondada (para desenhar) e a posição com fração (para o próximo par).
        inteiros = self.lista.map().cast("B").cast("I")
        fixos = self.lista_fix.map().cast("B").cast("Q")
        cantos, nova = [], []
        for i in range(n_cantos):
            fix = fixos[i]
            if fix >> 42 or self.posicao[i] is None:  # bits 42 em diante: o canto saiu da imagem
                nova.append(None)
                continue
            x, y = inteiros[i] & 0xFFFF, inteiros[i] >> 16
            x_ant, y_ant = self.posicao[i]
            cantos.append((x, y, x_ant, y_ant))
            nova.append(((fix & 0x1FFFFF) / 32, ((fix >> 21) & 0x1FFFFF) / 32))
        self.posicao = nova
        return n_cantos, cantos, tempos


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("xclbin")
    p.add_argument("placa")
    p.add_argument("saida")
    p.add_argument("quadros", nargs="+")
    p.add_argument("--limiar", type=int, default=20000)
    p.add_argument("--harris-a-cada", type=int, default=5, metavar="N")
    p.add_argument("--sem-rastro", action="store_true")
    a = p.parse_args()
    if len(a.quadros) < 2:
        p.error("são precisos pelo menos dois quadros")
    quadros = [le_pgm(q) for q in a.quadros]
    largura, altura = quadros[0][:2]
    if any(q[:2] != (largura, altura) for q in quadros):
        p.error("todos os quadros precisam ter o mesmo tamanho")
    Path(a.saida).mkdir(parents=True, exist_ok=True)

    r = Rastreador(a.xclbin, a.placa, largura, altura, a.limiar)
    print(f"placa   : {a.placa}; xclbin carregado em {1e3 * r.t_carga:.0f} ms")
    print(f"quadros : {len(quadros)} de {largura} x {altura}; limiar do Harris {a.limiar}; "
          f"redetecção a cada {a.harris_a_cada} par(es)")
    redetecta, n_cantos = True, 0
    for i, (ant, atu) in enumerate(zip(quadros, quadros[1:])):
        t0 = time.perf_counter()
        n_cantos, cantos, tempos = r.par(ant[2], atu[2], redetecta, n_cantos)
        total = time.perf_counter() - t0
        # 9. O resultado: o quadro de chegada em tons de cinza, com cada canto e o seu deslocamento.
        rgb = bytearray(3 * largura * altura)
        for c in range(3):
            rgb[c::3] = atu[2]
        for x, y, x_ant, y_ant in cantos:
            if not a.sem_rastro:
                desenha_segmento(rgb, largura, altura, round(x_ant), round(y_ant), x, y, AMARELO)
            desenha_canto(rgb, largura, altura, x, y, VERMELHO)
        grava_png(Path(a.saida) / f"par_{i}.png", largura, altura, bytes(rgb))
        with open(Path(a.saida) / f"par_{i}.txt", "w") as f:
            f.write(f"# {a.quadros[i]} -> {a.quadros[i + 1]}: x y x_anterior y_anterior\n")
            f.writelines(f"{x} {y} {x_ant:.3f} {y_ant:.3f}\n" for x, y, x_ant, y_ant in cantos)
        desloc = [((x - x_ant) ** 2 + (y - y_ant) ** 2) ** 0.5 for x, y, x_ant, y_ant in cantos]
        print(f"par {i}: {'Harris no quadro ' + str(i) + ', ' if redetecta else ''}{n_cantos} cantos, "
              f"{len(cantos)} rastreados, {n_cantos - len(cantos)} descartados; deslocamento médio "
              f"{sum(desloc) / len(desloc) if desloc else 0:.1f} px, máximo {max(desloc, default=0):.1f} px")
        print(f"        tempos (ms): harris {1e3 * tempos['harris']:.1f} | pirâmide {1e3 * tempos['piramide']:.1f} | "
              f"fluxo {1e3 * tempos['fluxo']:.1f} | atualização {1e3 * tempos['atualiza']:.1f} | "
              f"par inteiro {1e3 * total:.0f}")
        redetecta = (i + 1) % a.harris_a_cada == 0
        if redetecta:
            n_cantos = 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
