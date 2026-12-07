// krnl_onda.cpp: um passo de tempo da equação da onda acústica 2D, por diferenças finitas de ordem 8 no
// espaço e 2 no tempo:
//     p_nov = 2 p_atu - p_ant + c * laplaciano(p_atu)   [+ fonte[t] no ponto (fi, fj)],   c = (v dt / h)^2
// As matrizes têm M linhas e N colunas, guardadas linha após linha. O kernel calcula as linhas R .. M-R-1;
// as R primeiras e as R últimas colunas são a borda fixa e saem zeradas. As R primeiras e as R últimas
// linhas não são calculadas: são as bordas que o servidor troca entre as placas (ou a borda fixa do
// domínio). A linha R-1 de p_nov sai zerada; as outras linhas de borda não são tocadas.
// Restrições: N de 2R+1 até 4096; M de 2R+1 em diante.
//
// Como o kernel trabalha: as linhas de p_atu entram uma vez cada, na ordem, e as últimas 9 ficam guardadas no
// chip (lb). Enquanto calcula a linha i, o kernel lê a linha i+R, uma coluna por ciclo de relógio, e
// monta uma janela de 9 x 9 pontos que desliza pela linha; o ponto calculado é o centro da janela,
// R colunas atrás da coluna lida. A linha calculada vai para a HBM durante o cálculo da linha seguinte.
#define R 4            // raio do estêncil: 4 vizinhos de cada lado (ordem 8)
#define NL (2 * R + 1) // linhas de p_atu guardadas no chip
#define NMAX 4096      // maior N

// coeficientes da segunda derivada de ordem 8 (o centro aparece nas duas direções)
#define C0 (-205.0f / 36.0f)
#define A1 (8.0f / 5.0f)
#define A2 (-1.0f / 5.0f)
#define A3 (8.0f / 315.0f)
#define A4 (-1.0f / 560.0f)

extern "C" void krnl_onda(const float* p_ant, const float* p_atu, const float* c, float* p_nov,
                          const float* fonte, int M, int N, int fi, int fj, int t) {
#pragma HLS INTERFACE m_axi port = p_ant bundle = gmem0
#pragma HLS INTERFACE m_axi port = p_atu bundle = gmem1
#pragma HLS INTERFACE m_axi port = c bundle = gmem2
#pragma HLS INTERFACE m_axi port = fonte bundle = gmem2
#pragma HLS INTERFACE m_axi port = p_nov bundle = gmem3

    static float lb[NL][NMAX];  // as últimas NL linhas de p_atu; a linha r fica em lb[r % NL]
#pragma HLS ARRAY_PARTITION variable = lb dim = 1 complete
    static float sai[2][NMAX];  // linha calculada, gravada na HBM durante a linha seguinte
#pragma HLS ARRAY_PARTITION variable = sai dim = 1 complete

    const float f = (fi >= 0) ? fonte[t] : 0.0f;  // amplitude da fonte neste passo (só na placa que a tem)

carrega:  // linhas 0 .. 2R-1 de p_atu; a linha 2R entra junto com o cálculo da linha R
    for (int r = 0; r < 2 * R; r++)
        for (int j = 0; j < N; j++) {
#pragma HLS PIPELINE II = 1
            lb[r][j] = p_atu[r * N + j];
        }
zera:  // a linha R-1, gravada junto com o cálculo da linha R, sai zerada
    for (int j = 0; j < N; j++) {
#pragma HLS PIPELINE II = 1
        sai[(R - 1) % 2][j] = 0.0f;
    }

    // Janela e atrasos: no começo de cada linha ainda têm valores da linha anterior, que só caem nas
    // colunas da borda fixa (j < R), zeradas abaixo. "static" só evita ler variável sem valor na emulação.
    static float jan[2 * R + 1][2 * R + 1];  // linhas i-R .. i+R, colunas jj-2R .. jj
#pragma HLS ARRAY_PARTITION variable = jan complete dim = 0
    static float ant[R + 1], cc[R + 1];  // p_ant e c das últimas R+1 colunas lidas
#pragma HLS ARRAY_PARTITION variable = ant complete
#pragma HLS ARRAY_PARTITION variable = cc complete
    int base = 0;  // posição de lb da linha i-R

linhas:
    for (int i = R; i < M - R; i++) {
        const int atual = i & 1, anterior = atual ^ 1;
        int pos[2 * R + 1];  // posição de lb de cada linha i-R .. i+R (conta sem divisão)
#pragma HLS ARRAY_PARTITION variable = pos complete
        for (int d = 0; d <= 2 * R; d++) {
#pragma HLS UNROLL
            pos[d] = (base + d < NL) ? base + d : base + d - NL;
        }
        const int novo = pos[2 * R];  // posição de lb que recebe a linha i+R
        base = (base + 1 == NL) ? 0 : base + 1;

    colunas:
        for (int jj = 0; jj < N; jj++) {
#pragma HLS PIPELINE II = 1
#pragma HLS DEPENDENCE variable = lb type = inter false
#pragma HLS DEPENDENCE variable = sai type = inter false
            // coluna jj das linhas i-R .. i+R; a linha i+R vem da HBM e fica guardada
            const float v = p_atu[(i + R) * N + jj];
            float col[NL];
            for (int s = 0; s < NL; s++)
                col[s] = (s == novo) ? v : lb[s][jj];
            lb[novo][jj] = v;
            // a janela anda uma coluna
            for (int d = 0; d <= 2 * R; d++) {
                for (int w = 0; w < 2 * R; w++)
                    jan[d][w] = jan[d][w + 1];
                jan[d][2 * R] = col[pos[d]];
            }
            // p_ant e c da coluna jj, guardados até chegar a vez dela (R colunas depois)
            for (int w = 0; w < R; w++) {
                ant[w] = ant[w + 1];
                cc[w] = cc[w + 1];
            }
            ant[R] = p_ant[i * N + jj];
            cc[R] = c[i * N + jj];

            // ponto (i, j), no centro da janela
            const int j = jj - R;
            const float pc = jan[R][R];
            const float s1 = (jan[R][R - 1] + jan[R][R + 1]) + (jan[R - 1][R] + jan[R + 1][R]);
            const float s2 = (jan[R][R - 2] + jan[R][R + 2]) + (jan[R - 2][R] + jan[R + 2][R]);
            const float s3 = (jan[R][R - 3] + jan[R][R + 3]) + (jan[R - 3][R] + jan[R + 3][R]);
            const float s4 = (jan[R][R - 4] + jan[R][R + 4]) + (jan[R - 4][R] + jan[R + 4][R]);
            const float lap = (((C0 * pc + A1 * s1) + A2 * s2) + A3 * s3) + A4 * s4;
            float pn = (2.0f * pc - ant[0]) + cc[0] * lap;
            if (i == fi && j == fj)
                pn += f;
            if (j < R)
                pn = 0.0f;  // borda fixa da esquerda
            if (j >= 0)
                sai[atual][j] = pn;

            // grava a linha anterior, já completa
            p_nov[(i - 1) * N + jj] = sai[anterior][jj];
        }
        for (int j = N - R; j < N; j++)  // borda fixa da direita
            sai[atual][j] = 0.0f;
    }

grava_ultima:
    for (int j = 0; j < N; j++) {
#pragma HLS PIPELINE II = 1
        p_nov[(M - R - 1) * N + j] = sai[(M - R - 1) & 1][j];
    }
}
