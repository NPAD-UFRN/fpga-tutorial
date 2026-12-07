// le_fib.cpp: o mesmo que o le_fib.py, em C++ com a API nativa do XRT (sem Python).
// Compilar no fpga0:
//   g++ -std=c++17 -O2 -I/opt/xilinx/xrt/include le_fib.cpp -L/opt/xilinx/xrt/lib -lxrt_coreutil -luuid -pthread -o le_fib
//   (o -luuid é por causa do uuid.to_string(), que usa a libuuid do sistema)
// Uso: ./le_fib <xclbin> [placa] [n] [mostrar]   (mesmos argumentos do le_fib.py)
#include <xrt/xrt_bo.h>
#include <xrt/xrt_device.h>
#include <xrt/xrt_kernel.h>
#include <experimental/xrt_xclbin.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <string>

int main(int argc, char* argv[])
try {
    if (argc < 2) {
        std::fprintf(stderr, "uso: %s <xclbin> [placa] [n] [mostrar]\n", argv[0]);
        return 2;
    }
    std::setvbuf(stdout, nullptr, _IOLBF, 0);  // em emulação, evita linhas repetidas pelo processo filho
    const std::string placa = argc > 2 ? argv[2] : "0";
    const int n = argc > 3 ? std::stoi(argv[3]) : (1 << 20);
    int mostrar = argc > 4 ? std::stoi(argv[4]) : 20;
    if (mostrar > n)
        mostrar = n;

    auto dev = placa.find(':') != std::string::npos ? xrt::device(placa)  // abre a placa
                                                    : xrt::device(static_cast<unsigned>(std::stoul(placa)));
    const xrt::xclbin arquivo(argv[1]);                                 // lê o .xclbin do disco
    const std::string nome_kernel = arquivo.get_kernels().at(0).get_name();
    const auto uuid = dev.load_xclbin(arquivo);                        // grava na placa
    xrt::kernel krnl(dev, uuid, nome_kernel);

    std::string bdf = "?", nome = "?";
    try {
        bdf = dev.get_info<xrt::info::device::bdf>();
        nome = dev.get_info<xrt::info::device::name>();
    } catch (const std::exception&) {
        // em emulação essas informações podem não existir
    }
    std::printf("placa   : %s (%s)\n", bdf.c_str(), nome.c_str());
    std::printf("xclbin  : %s (UUID %s)\n", argv[1], uuid.to_string().c_str());
    std::printf("kernel  : %s\n", nome_kernel.c_str());

    xrt::bo bo(dev, sizeof(uint64_t) * n, krnl.group_id(0));  // buffer na HBM ligada ao argumento "out"
    auto* saida = bo.map<uint64_t*>();                        // espelho do buffer na memória do servidor
    for (int i = 0; i < mostrar; ++i)
        saida[i] = 0;  // zera o início na placa: se o kernel não rodar, aparecem zeros
    bo.sync(XCL_BO_SYNC_BO_TO_DEVICE, sizeof(uint64_t) * mostrar, 0);

    const auto t0 = std::chrono::steady_clock::now();
    auto run = krnl(bo, n);  // escreve os argumentos e dá a partida
    run.wait();              // espera o kernel terminar
    const auto t1 = std::chrono::steady_clock::now();
    bo.sync(XCL_BO_SYNC_BO_FROM_DEVICE, sizeof(uint64_t) * mostrar, 0);  // traz só o início

    std::printf("execução: %.3f ms para %d números\n", std::chrono::duration<double, std::milli>(t1 - t0).count(), n);
    std::printf("os %d primeiros:\n", mostrar);
    for (int i = 0; i < mostrar; ++i)
        std::printf("  F(%d) = %llu\n", i, static_cast<unsigned long long>(saida[i]));
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "ERRO: %s\n", e.what());
    return 3;
}
