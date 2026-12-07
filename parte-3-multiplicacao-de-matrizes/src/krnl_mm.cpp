// krnl_mm.cpp: C = A x B em float (precisão simples), matrizes guardadas linha após linha.
// A é M x K, B é K x N e C é M x N. O programa do servidor (mm3.py) divide as linhas
// de A e de C entre as placas; cada placa recebe B inteira.
// Restrições: N múltiplo de 64, K múltiplo de 16 e no máximo 4096; M qualquer.
//
// Como o kernel trabalha: C sai em blocos de 16 linhas x 64 colunas. Para cada bloco,
// 64 multiplicadores-somadores funcionam em paralelo, um por coluna. As 16 linhas se
// revezam a cada ciclo de relógio: a soma em float leva vários ciclos, e assim cada
// acumulador só é usado de novo 16 ciclos depois, quando a soma anterior já terminou.
#include <hls_vector.h>

#define TM 16      // linhas de C por bloco (precisa ser maior que a latência da soma)
#define TN 64      // colunas de C por bloco = multiplicações por ciclo de relógio
#define KMAX 4096  // maior K aceito (tamanho das memórias internas)
#define W 16       // floats lidos por acesso à memória: 16 x 32 bits = 512 bits

typedef hls::vector<float, W> float16;

extern "C" void krnl_mm(const float16* A, const float16* B, float16* C, int M, int N, int K) {
#pragma HLS INTERFACE m_axi port = A bundle = gmem0
#pragma HLS INTERFACE m_axi port = B bundle = gmem1
#pragma HLS INTERFACE m_axi port = C bundle = gmem2

    static float Bt[KMAX][TN];  // 64 colunas de B, uma memória por coluna
#pragma HLS ARRAY_PARTITION variable = Bt dim = 2 complete
    static float At[TM][KMAX];  // 16 linhas de A
#pragma HLS ARRAY_PARTITION variable = At dim = 2 cyclic factor = W
    float acc[TM][TN];  // o bloco de C sendo somado
#pragma HLS ARRAY_PARTITION variable = acc dim = 2 complete

    const int kw = K / W;  // tamanho de uma linha de A, em grupos de 16 floats
    const int nw = N / W;  // tamanho de uma linha de B e de C, em grupos de 16 floats

colunas:
    for (int j0 = 0; j0 < N; j0 += TN) {
    le_B:  // copia as colunas j0 .. j0+63 de B para dentro do chip
        for (int k = 0; k < K; k++)
            for (int jw = 0; jw < TN / W; jw++) {
#pragma HLS PIPELINE II = 1
                const float16 v = B[k * nw + j0 / W + jw];
                for (int u = 0; u < W; u++)
                    Bt[k][jw * W + u] = v[u];
            }
    linhas:
        for (int i0 = 0; i0 < M; i0 += TM) {
            const int nl = (M - i0 < TM) ? M - i0 : TM;  // linhas válidas neste bloco
        le_A:  // copia as linhas i0 .. i0+nl-1 de A
            for (int i = 0; i < nl; i++)
                for (int kk = 0; kk < kw; kk++) {
#pragma HLS PIPELINE II = 1
                    const float16 v = A[(i0 + i) * kw + kk];
                    for (int u = 0; u < W; u++)
                        At[i][kk * W + u] = v[u];
                }
        calcula:  // 16 x 64 produtos escalares de tamanho K, 64 multiplicações por ciclo
            for (int k = 0; k < K; k++)
                for (int i = 0; i < TM; i++) {
#pragma HLS PIPELINE II = 1
#ifndef SEM_DEPENDENCIA
#pragma HLS DEPENDENCE variable = acc type = inter direction = RAW distance = 16 dependent = true
#endif
                    const float a = At[i][k];
                    for (int j = 0; j < TN; j++) {
                        const float anterior = (k == 0) ? 0.0f : acc[i][j];
                        acc[i][j] = anterior + a * Bt[k][j];
                    }
                }
        grava_C:  // devolve o bloco de C para a memória da placa
            for (int i = 0; i < nl; i++)
                for (int jw = 0; jw < TN / W; jw++) {
#pragma HLS PIPELINE II = 1
                    float16 v;
                    for (int u = 0; u < W; u++)
                        v[u] = acc[i][jw * W + u];
                    C[(i0 + i) * nw + j0 / W + jw] = v;
                }
        }
    }
}
