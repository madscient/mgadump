#include "dumper.hpp"
#include <cstdio>
#include <cstring>
#include <sstream>
#include <iomanip>

// SMTH のハッシュが PC で計算した値と合わないとき、そのバンクを読み直す回数
static constexpr int kHashRetries = 2;

std::vector<uint8_t> dumpByProfile(Mga& mga,
                                   const CartProfile& profile,
                                   int slot,
                                   ProgressCallback onProgress) {
    // 出力バッファを 0xFF で初期化（未読領域はFFが残る）
    std::vector<uint8_t> rom(profile.totalSize, 0xFF);

    mga.slotPowerOn();

    try {
        size_t totalBanks = profile.banks.size();
        size_t bytesRead  = 0;
        bool   useSmth    = true;

        for (size_t i = 0; i < totalBanks; ++i) {
            const BankRegion& bank = profile.banks[i];

            // バンクスイッチ（SMWR で各レジスタに値を書き込む）
            for (auto& sw : bank.switches) {
                mga.writeSlotByte(sw.regAddr, sw.value, slot);
            }

            // スロット→内部バッファ転送（SMTH、古いファームでは SMTR）→ PC へ受信（BSND）
            std::vector<uint8_t> chunk;
            for (int attempt = 0; ; ++attempt) {
                uint32_t devHash = 0;
                if (useSmth) {
                    try {
                        devHash = mga.slotToBufferWithHash(bank.slotAddr, bank.length, 0x0000, slot);
                    } catch (const MgaUnknownCommand&) {
                        useSmth = false;
                        fprintf(stderr, "\n[mgadump] Warning: firmware does not support SMTH; "
                                        "transfer is not verified\n");
                    }
                }
                if (!useSmth)
                    mga.slotToBuffer(bank.slotAddr, bank.length, 0x0000, slot);

                chunk = mga.bufferReceive(0x0000, bank.length);

                if (!useSmth || Mga::smthHash(chunk) == devHash)
                    break;
                if (attempt >= kHashRetries) {
                    std::ostringstream msg;
                    msg << "Hash mismatch at bank " << i << " (slot 0x" << std::hex
                        << bank.slotAddr << ", " << std::dec << attempt + 1 << " attempts)";
                    throw MgaError(msg.str());
                }
                fprintf(stderr, "\n[mgadump] Warning: hash mismatch at bank %zu, retrying\n", i);
            }

            // 出力バッファの正しいオフセットへコピー
            if (bank.outputOffset + chunk.size() > rom.size()) {
                // プロファイル設定ミスの場合はトリム
                size_t copyLen = rom.size() - bank.outputOffset;
                std::memcpy(rom.data() + bank.outputOffset, chunk.data(), copyLen);
            } else {
                std::memcpy(rom.data() + bank.outputOffset, chunk.data(), chunk.size());
            }

            bytesRead += chunk.size();

            if (onProgress) {
                onProgress(i + 1, totalBanks, bytesRead, profile.totalSize);
            }
        }

        mga.slotPowerOff();

    } catch (...) {
        mga.slotPowerOff();
        throw;
    }

    return rom;
}
