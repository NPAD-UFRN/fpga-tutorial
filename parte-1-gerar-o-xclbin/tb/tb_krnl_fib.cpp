// tb_krnl_fib.cpp: testbench do krnl_fib para a simulação do Vitis HLS (C SIMULATION e C/RTL COSIMULATION).
// Chama o kernel como uma função comum, confere F(0) a F(n-1) contra a conta feita aqui e devolve 0 se passou
// (o Vitis usa esse valor para dizer se a simulação passou). Se mudar n, mude também o depth no pragma do krnl_fib.cpp.
// Na cossimulação com cosim.trace_level=all, a forma de onda mostra o kernel escrevendo esses números na
// memória pela porta m_axi_gmem0 (sinal WDATA), um por ciclo de relógio.
#include <cstdint>
#include <cstdio>

extern "C" void krnl_fib(uint64_t* out, int n);  // o kernel, em ../krnl_fib.cpp

int main() {
    const int n = 20;  // poucos números: a forma de onda fica curta e fácil de ler
    uint64_t out[n];
    for (int i = 0; i < n; i++)
        out[i] = 0xDEADBEEF;  // valor conhecido: se o kernel deixar de escrever alguma posição, ela aparece errada

    krnl_fib(out, n);

    int erros = 0;
    uint64_t a = 0, b = 1;  // a mesma conta, feita aqui
    for (int i = 0; i < n; i++) {
        const bool certo = out[i] == a;
        std::printf("F(%2d) = %5llu  (0x%llX)%s\n", i, (unsigned long long)out[i], (unsigned long long)out[i],
                    certo ? "" : "  <- ERRADO");
        erros += !certo;
        const uint64_t proximo = a + b;
        a = b;
        b = proximo;
    }
    std::printf("TESTE %s: %d de %d números errados\n", erros ? "FALHOU" : "PASSOU", erros, n);
    return erros ? 1 : 0;
}
