# 公式ダンパーの Linux 移植に向けた知見

**この文書は、MGA を Linux から操作するときに必要になることと、ハードの作者による
Windows 用ダンプツール（以下「公式ダンパー」）を Linux へ移植するときの注意を持つ。**
読者は、移植に取りかかる開発者と AI。mgadump を作る中で確かめたことを、移植先で
使える形にまとめた。経緯は `doc/plan.md`、ファームとの互換性の記録は
`doc/firmware-compat.md` にある。

## 出所と確度

- ファーム：[`v9938/MSXPLAYer_GameAdapter`](https://github.com/v9938/MSXPLAYer_GameAdapter)
  の `bb58f7b`（260927）の `FIRMWARE/main.c`
- 公式ダンパー：同じリポジトリの `SOFTWARE/MSXCR_ROMDUMPER_FW260531/MSXCR_ROMDUMPER.cpp`
  （最終変更 `aa297b3`、3528 行）。`SOFTWARE/` にある 3 つの版のうち、これが最新
- 実機：REV_B2 の**試作版**、ファーム 260927。試作版は電気的な挙動が製品版と違う
  可能性がある

各項目に確度を添える。

- **確認済み** — 動かして確かめた。何で確かめたかを添える
- **未検証** — コードを読んで分かったことで、動かしてはいない
- **推測** — 根拠を一行添える

## 1. Linux で MGA をつなぐ

- MGA は USB CDC（TinyUSB）の装置で、VID:PID は `0b49:26d2`。Linux では cdc_acm が
  `/dev/ttyACM*` を `root:dialout` の 660 で作る。使うユーザーを `dialout` に入れる。
  個体ごとに変わらない名前として
  `/dev/serial/by-id/usb-MSX_Association_MSXPLAYer_Game_Cartridge_Adapter_<シリアル>-if00`
  もある — **確認済み**（WSL2 の Ubuntu で）
- WSL2 から使うときは usbipd-win で渡す。`usbipd bind --busid <BUSID>` は管理者権限で
  一度だけ、`usbipd attach --wsl --busid <BUSID>` は権限なしで毎回。WSL を起動し直すと
  渡した状態は外れる。渡している間、Windows からは使えない — **確認済み**
- 装置の探し方：公式ダンパーは、ハードウェア ID が `USB\` で始まる COM ポートを
  `SetupDiGetClassDevs` で列挙し、順に開いて HVER を送り、版の確認が通ったものを使う
  （FTDI のように `FTDIBUS\` で始まるものは対象外）— **未検証**。Linux では、HVER を
  送って探るより、sysfs か by-id で VID:PID を見て選ぶ方が、ほかの機器に文字列を送らずに済む
- DTR：ファームは CDC の接続判定に DTR を見ない（`cdc_task` が `tud_ready()` を使う）—
  **未検証**。公式ダンパーは DTR・RTS を下げて開くが、Linux で DTR を立てたまま開いて
  問題なく動いた — **確認済み**

## 2. 通信の作法

- コマンドは `CMD,引数…` を `\r\n` で終える。引数は 16 進 — **確認済み**
- 応答の終端は 5 種類：`OK`、`FAIL`、`Bad Parameter`、`Unknow Error`（ファームの
  綴りのまま）、`Unknown command: [CMD]`。`OK` と `FAIL` しか見ないと、残りの 3 つで
  タイムアウトまで待つ — **確認済み**（偽の装置で。実機にエラーを返させてはいない）
- **応答は行単位で読む。** 公式ダンパーの `RecvResponse` は、受信の流れのどこかに
  `OK\n` が現れた時点で完了とみなす（`strstr`）— **未検証**。この作りは、前回の残り
  （下記）の末尾の `OK\n` でも完了してしまい、応答が 1 つずつずれる — **推測**（残りが
  バイナリ ＋ `OK\n` の形であることは実機で見ている）
- **前回の実行の残りが届く。** BSND などの途中でポートを閉じると、装置の送信キューに
  残りが溜まり、開き直して `tcflush` した後に届く。ファーム 260927 は DTR の変化でも
  これを捨てない — **確認済み**（実機で 59,010 バイト）。開いた直後に、受信が 300ms
  途切れるまで読み捨て、HVER を送ってその `OK` まで読み、もう一度読み捨てる（読み捨てた
  分があれば HVER からやり直す）。mgadump の `Mga::resync()` がこの形 — **確認済み**
  （実機で中断の直後に 57,858 バイトを捨てて正しく読めた）
- **break を送らない。** 残りを捨てさせるつもりで break を送ったら、試作機が何にも応答
  しなくなり、USB の抜き差しが要った。break なしで中断と開き直しを繰り返しても、固まる
  ことがあった — **確認済み**（試作機で。条件は分かっていない）。原因の候補は
  `doc/firmware-compat.md`
- SMWR は `addr : data` の行を返してから `OK` を返す — **確認済み**
- 公式ダンパーは `SMTR,…\r\nBSND,0,…` を 1 回の書き込みで送り、SMTR の `OK`、BSND の
  バイナリ、BSND の `OK` の順に読む — **未検証**（mgadump は 1 コマンドずつ送っている）

## 3. ファームの版の判定

- HVER は書式が 2 通りある — **確認済み**（実機で 260418 と 260927 を見た）
  - 260531 より前：`ILF ROM Cassette Reader V2` / `REV_B2` / `FIRMWARE DATE` / `Apr 18 2026`
  - 260531 以降：`HARDWARE NAME : …` / `HARDWARE VER : REV_B2` / `FIRMWARE VER : 202609271002`
- `FIRMWARE VER` の 12 桁は、ファームのソースファイルのうち最も新しい更新日時
  （`yyyyMMddHHmm`）で、版番号でもビルドした時刻でもない — **未検証**
  （`FIRMWARE/generate_build_timestamp.cmake` を読んだ）
- 公式ダンパーの `GetFirmwareVersionDate` は両方の書式を読み、旧書式は `yyyymmdd0000` に
  直す。260531 より古いと止まる（`MIN_FIRMWARE_DATE`）— **未検証**
- 版を見ずに済む手もある：知らないコマンドには `Unknown command` が返るので、それを見て
  古い手順に切り替える。mgadump の SMTH がこの形 — **確認済み**（偽の装置で）

## 4. コマンドごとの注意

- **SMTH**（260520 以降）：応答は `llll : hhhhhhhh`（実際に読んだ長さとハッシュ）。
  ハッシュは `h = 0x5381; h = (h * 33) ^ byte` を 32 ビットで桁あふれさせたもの。
  PC が BSND で受け取ったデータから同じ計算をして比べれば、転送の化けが分かる。
  カートリッジの接触不良で装置が読み違えた値は、同じ値からハッシュを作るので分からない
  — **確認済み**（実機で 16 バンクすべて一致）。公式ダンパーは SMTH を、マッパーの判別で
  ハッシュを取るのに使っていて、ダンプの照合には使っていない — **未検証**（呼び出し元を
数えた。`Detect*` と `ReadHash5Match` からだけ呼ばれ、`Read*` からは呼ばれない）
- **SMTR / SMTH の長さ**：ファームはバッファ（64KB）の末尾を越える長さを黙って切り詰める
  — **未検証**
- **HSET**（260524 以降）：項目 0=MEMWAIT、1=RDWAIT、2=WRWAIT、3=P6MODE。値は 16 進で
  送る。値を省くと初期値（0 / 100 / 18 / 0）に戻る。設定は装置に残り、次の実行やほかの
  ツールにも効く — **確認済み**（実機）。260524 より前のファームの HSET は何もせずに
  `OK` を返すので、効いたかは HINF の `RDWAIT,<n>` などの行で確かめる — **確認済み**
  （偽の装置で）。仕様書の HINF の節は RDWAIT・WRWAIT の初期値を 10 と書いているが誤り
- **RMSET / RMRD**（260531 以降。バンク長の不具合が 260603 で直った）：RMRD の第 2 引数は
  「読むバンクの数」。公式ダンパーの `slotMegaROMdump` は引数名を `endBank` としていて、
  開始バンクを 0 でしか呼ばないので今は同じ値になる。開始を 0 以外にするとずれる —
  **未検証**。切り替えレジスタは 1 つしか指定できない — **未検証**。実測では 128KB を
  0.80 秒で読んだ（SMWR+SMTR+BSND では約 1.3 秒）— **確認済み**
- **SCHK**：1 スロット機は、カートリッジ無しで `0000`、SLOT1 に挿すと `0010` — **確認済み**
- 仕様書（`com_command.md`）と実装の食い違いは `doc/firmware-compat.md` の「仕様書の誤記」

## 5. 公式ダンパーの移植の範囲

公式ダンパーは 1 ファイルの C++ で、Win32 に依存する部分と、そうでない部分に分かれる
— **未検証**（API の出現を数え、関数の一覧を見た）。

- **書き換えが要る部分**
  - シリアル通信：`CreateFileW`、`ReadFile`、`WriteFile`、`SetCommState`、
    `SetCommTimeouts`（受信の区切りをこのタイムアウトで作っている）、`PurgeComm`、
    `SetupComm`、`FlushFileBuffers`。関数では `ConfigureSerialPort`・`SendCommand`・
    `RecvResponse`・`RecvBinaryBlock`・`SendBinary`。mgadump の `src/mga.cpp`
    （termios、行単位の受信、開いた直後の同期）に置き換えられる
  - 装置の探し方：`SetupDi*` とレジストリ（`ProcessROMRead` の冒頭）
  - ワイド文字：`wmain`、`wprintf`（27 か所）、`_wcsicmp`、`GetFileAttributesW`、
    `MultiByteToWideChar` など。`wchar_t` か `std::wstring` を含む行が 61 行。ファイル名と
    表示を UTF-8 の `char` に寄せる
  - MS の CRT：`sprintf_s`、`sscanf_s`、`_stricmp`、`_strtoui64`、`GetTickCount`、`Sleep`
- **そのまま持っていける見込みの部分**：マッパーの判別（`Detect*`）、読み出し
  （`Read*`）、SHA1、ROM データベース（`softwaredb.xml` / `msxromdb.xml`）の照合、
  自動ファイル名

## 6. 試験と確かめ方

- **pty で MGA の偽物を立てる**と、実機なしで通信の癖を再現できる。mgadump の
  `tests/fake_mga.py` が、前回の残り、エラーの終端、転送の化け、古いファーム、仮の HSET、
  応答しない装置を作れる
- 期待値は、試験される側のコードではなく、プロファイルの値と偽物の ROM から作る
- 試験を足したら、**変更前のコミットにも当てて落ちることを見る**。mgadump では、最初の
  「残り」の試験が変更前でも通り、残りの形（末尾の `OK` の前に改行が無いと独立した行に
  ならない）を見落としていたことが分かった
- 実機のダンプは 2 回読んで比べ、SHA1 を openMSX の `share/softwaredb.xml` で引く。
  一致すれば題名とマッパーの種類も分かる
