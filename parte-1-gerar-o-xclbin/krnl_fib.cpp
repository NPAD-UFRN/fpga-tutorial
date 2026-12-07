// krnl_fib.cpp: kernel para a U50 que escreve os n primeiros números de Fibonacci na memória da placa (HBM).
// F(0) = 0, F(1) = 1, F(i) = F(i-1) + F(i-2), em uint64_t: o valor é exato até F(93), o maior que cabe em
// 64 bits; a partir daí a soma estoura e segue módulo 2^64 (o host_fib.py confere com a mesma regra).
#include <stdint.h>

extern "C" {
void krnl_fib(uint64_t* out, int n) {
// out vira uma interface de memória (AXI) ligada à HBM; n vira um registrador que o servidor escreve.
// depth = 20 só vale para a cossimulação: é o tamanho do vetor do testbench (tb/tb_krnl_fib.cpp). Não muda o
// hardware nem limita n na placa.
#pragma HLS INTERFACE m_axi port = out bundle = gmem0 depth = 20
    uint64_t a = 0;  // F(i)
    uint64_t b = 1;  // F(i+1)
fib:
    for (int i = 0; i < n; i++) {
#pragma HLS PIPELINE II = 1
        out[i] = a;  // escritas em sequência: o HLS junta em rajadas para a HBM
        const uint64_t proximo = a + b;
        a = b;
        b = proximo;
    }
}
}
