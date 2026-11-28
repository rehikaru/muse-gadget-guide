# ble-firmware（USB の Bluetooth 用のファームウェアの置き場所）

- ここには、ファームウェアを**同梱していません**。Windows は `deploy\windows\get-firmware.ps1`（手順書 docs/windows.md の 3-6）、Mac は `deploy/macos/get-firmware.sh`（手順書 docs/macos.md の 3-7）が、Linux カーネルの公式の linux-firmware から取って置きます。
- 取る物（Realtek 8761B 系。TP-Link UB500 など）:
  - https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt/rtl8761bu_fw.bin
  - https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt/rtl8761bu_config.bin
- 照合値（sha256。get-firmware.ps1 は、これと合う物だけを置きます）:
  - rtl8761bu_fw.bin     `1d7a9597349ad89344fa16c1913d3e39e9a12e966e417ca16871bc79bbe59edb`（44484 バイト）
  - rtl8761bu_config.bin `6c28a3f07c6a30ed208c4b64862a23f02b7d93543ea980edd24df16bab45095f`（6 バイト）
- 照合値は 2026-11-27 に取った版の物です。linux-firmware の側が新しくなると合わなくなります。そのときは手順書 7 章を見ます。
- ファームウェアは、USB の Bluetooth の中の部品に、使うたびに読み込ませる物です。PC には何も入れません。
- `*.bin` は `.gitignore` で GitHub に上げない設定です（ファームウェアには別の使用許諾があるため）。
