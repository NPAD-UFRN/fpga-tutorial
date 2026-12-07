#!/usr/bin/env python3
"""pgm_para_png.py <entrada.pgm> <saida.png> [passo]: converte a imagem do onda3.py para PNG (tons de cinza),
pegando 1 pixel a cada 'passo', e marca com tracejado as fronteiras entre as faixas de 3 placas (claro/escuro)
e a interface entre as camadas (pontilhado)."""
import struct, sys, zlib
entrada, saida = sys.argv[1], sys.argv[2]
passo = int(sys.argv[3]) if len(sys.argv) > 3 else 2
dados = open(entrada, "rb").read()
cab = dados.split(b"\n", 3)
n = int(cab[1].split()[0])
pix = cab[3]
R = 4
fronteiras = [R + c * (n - 2 * R) // 3 for c in (1, 2)]  # primeira linha de cada faixa seguinte
interface = int(0.6 * n)
m = n // passo
linhas = []
for i in range(0, m * passo, passo):
    linha = bytearray(pix[i * n:(i + 1) * n:passo][:m])
    for f in fronteiras:
        if f - passo < i <= f:  # tracejado alternando claro e escuro
            for j in range(m):
                linha[j] = 255 if (j // 6) % 2 else 0
    if interface - passo < i <= interface:  # pontilhado
        for j in range(0, m, 4):
            linha[j] = 255
    linhas.append(b"\x00" + bytes(linha))
def bloco(tipo, conteudo):
    return struct.pack(">I", len(conteudo)) + tipo + conteudo + struct.pack(">I", zlib.crc32(tipo + conteudo) & 0xffffffff)
png = b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", m, m, 8, 0, 0, 0, 0)) \
      + bloco(b"IDAT", zlib.compress(b"".join(linhas), 9)) + bloco(b"IEND", b"")
open(saida, "wb").write(png)
print(f"{saida}: {m} x {m}; fronteiras das faixas nas linhas {fronteiras}, interface na linha {interface} (da grade de {n})")
