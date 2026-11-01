# 作業計画と設計判断

**この文書は、mgadump の設計判断・その前提・見送った案・未決事項・経緯を持つ。**
読者は、このリポジトリで作業する AI と開発者。経緯はこの文書にだけ書く。

## 文書の役割

| 文書 | 役割 | 読者 |
|---|---|---|
| `README.md` | 成果物（使い方、ビルド手順、プロファイルの書き方） | 利用者 |
| `mga_profiles.json` | 成果物（同梱のカートリッジプロファイル） | 利用者 |
| `doc/plan.md`（この文書） | 情報リソース（設計判断と経緯、残りの作業） | AI、開発者 |
| `doc/firmware-compat.md` | 情報リソース（ファームとの互換性の記録と、追従の手順） | AI、開発者 |
| `CLAUDE.md`（`.gitignore` で追跡の外） | AI の入口（読む順番と、手元の環境での手順） | AI |

**このリポジトリは GitHub で公開されている。ここに置くものは、この文書も含めて
すべて公開物になる。** 手元の環境に固有の情報（絶対パス、アカウント名、マシン名、
WSL のユーザー名）は、コード・文書・コミットメッセージのどこにも書かない。
ほかのリポジトリは、このリポジトリからの相対（`../MSXPLAYer_GameAdapter`）か
GitHub の URL で指す。

## 目的と範囲

MSXPLAYer Game Adapter（以下 MGA）を USB で PC につなぎ、MSX の ROM カートリッジを
ファイルに吸い出す Linux 用の CLI ツール。

- バンク切り替えの手順はプロファイル（JSON）で与える。マッパーの種類ごとの知識を
  コードに持たない
- 出力は bin / Intel HEX / テキストダンプ / Motorola S-Record
- **マッパーの自動判別と ROM データベースとの照合は、今は範囲外。**
  ハード側の公式ツール（下記）はこれを持つ。取り込むかは未決ではなく、まだ
  検討していない

## 情報リソースの所在と役割

このリポジトリにコピーは置かない。**参照するだけ**で、正は向こうにある。

| 場所 | 何の正か |
|---|---|
| [`v9938/MSXPLAYer_GameAdapter`](https://github.com/v9938/MSXPLAYer_GameAdapter)（手元では `../MSXPLAYer_GameAdapter` にクローンする） | ハードウェアとファーム。mgadump の持ち主ではなく、ハードの作者のリポジトリ |
| 同 `com_command.md` | シリアルコマンドの仕様書。**実装と食い違う箇所がある**（`doc/firmware-compat.md` の「仕様書の誤記」）。応答の形は `FIRMWARE/main.c` の各 `cmd_*` 関数と `core1_entry()` で確かめる |
| 同 `FIRMWARE/main.c`、`FIRMWARE/commands.c` | コマンドの実装とコマンド表。**仕様書が黙っている隅や、仕様書と食い違う箇所の答えはここを読む** |
| 同 `SOFTWARE/MSXCR_ROMDUMPER_FW260531/MSXCR_ROMDUMPER.cpp` | 作者による Windows 用ダンプツール。マッパーごとの読み方（どのレジスタに書き、どの窓を読むか）の参考 |

ハード側の README の「その他プログラム」の欄に、mgadump へのリンクが載っている。

## 開発環境

mgadump は POSIX の termios を使う。Windows のネイティブ環境ではビルドできない。

### Claude Code のセッションは Windows 側で開き、ビルドは `wsl.exe` に渡す

- 確認済み（2026-11-01）。Windows 側のセッションから `wsl.exe -d <ディストリ> sh <スクリプト> <リポジトリの /mnt パス>`
  の形で走らせた。ビルド先は WSL 内の `mktemp -d` にし、作業ツリーには何も書かない。
  GCC 10.2 / CMake 3.18 と GCC 15.2 / CMake 4.2 の2系統で、ビルドが通り警告 0 件、
  `--list-profiles` が動くことを確かめた。実機は使っていない
- `/mnt/d` 経由でも、ジャンクションの先のリポジトリが読めた（上の実行で確認）
- 前提：Claude Code の設定（グローバルの指示、フック）を Windows 側に置いて運用する
  限り成立する。WSL 側に同じ設定を置くなら見直す

### 作業ツリーの改行は LF

- 追跡しているファイルは、index も作業ツリーも LF。Git for Windows の既定
  （`core.autocrlf=true`）のままだと作業ツリーが CRLF になり、autocrlf を設定して
  いない WSL の git からは全ファイルが変更ありに見える（2026-11-01 に確認。追跡
  している 16 ファイルの 16 件）
- `.gitattributes` の `* text=auto eol=lf` で、どのクローンでも作業ツリーを LF に
  する（利用者の決定、2026-11-01）。`eol` の属性は `core.autocrlf` より優先される
- 入れる前に、手元のクローンではリポジトリのローカル設定を `core.autocrlf=false` に
  して（利用者の許可）、作業ツリーの 16 ファイルを CRLF から LF に直した。直した後の
  ハッシュは index と一致し、Windows 側と WSL 側のどちらの git からも変更なしに
  見えた。`.gitattributes` を入れた後の `git add --renormalize .` でも、改行のために
  変わるファイルは無かった
- 既に CRLF で取り出してある別のクローンは、`.gitattributes` を取り込んだ後も作業
  ツリーが CRLF のまま残りうる。そのときは作業ツリーを取り出し直す

### 実機での試験

- 実機は利用者の手元にある。MGA は USB CDC（TinyUSB）の装置で、VID:PID は
  `0b49:26d2`（ファームの `usb_descriptors.c` では 10 進で 2889 / 9938）
- WSL2 から使うには usbipd-win で USB を WSL に渡す（`usbipd bind` は管理者権限、
  続いて `usbipd attach --wsl`）。渡している間、Windows 側からは使えない
- **実機を WSL に渡す・試験で動かす前に、利用者に一声かける。** 装置を Windows から
  切り離す操作であり、カートリッジが挿さっているかもこちらからは分からない
  （AI の側で置いた運用。利用者の確認待ち）

## 現在の構成

コードから読み取った事実。Claude Code の導入前に書かれたもので、**選んだ理由は
記録されていない。** 理由が要る判断に当たったら、推測で埋めずに利用者に聞く。

| 項目 | 現状 |
|---|---|
| 言語・ビルド | C++17、CMake 3.16 以上 |
| JSON | nlohmann/json の single-header 版を `include/nlohmann/` に同梱 |
| 通信 | `src/mga.cpp`。termios の raw モード。コマンドは `CMD,引数…\r\n` で送り、`OK` / `FAIL` の行まで読む |
| ダンプ | `src/dumper.cpp`。バンクごとに SMWR（バンク切り替え）→ SMTR（スロット→MGA 内バッファ）→ BSND（バッファ→PC） |
| 出力 | `src/output.cpp` |
| 試験 | 無い |
| ライセンス | AGPL-3.0-or-later |

## 決定事項

### ファームの仕様書より実装を正とする

- 2026-11-01。`com_command.md` の SMTR の応答欄は「Data + OK/FAIL」だが、実装は
  何も出力しない。ほかにも食い違いがある（`doc/firmware-compat.md` の「仕様書の誤記」）。
  仕様書の記載だけを根拠に作りを変えない
- 前提：ハード側の仕様書と実装が食い違ったままである限り。仕様書が直ったら
  この項は消す

## 未決事項と残りの作業

番号は利用者とのやり取りで使う。消すときも番号を振り直さない。

1. **既定ポートが `/dev/ttyUSB0`。** MGA は USB CDC の装置なので、Linux では
   `/dev/ttyACM*` になると考えている（推測：ファームの USB 記述子が
   `TUD_CDC_DESCRIPTOR` であることを見た。Linux の cdc_acm が付ける名前は
   実機で見ていない）。直すなら `src/main.cpp` の既定値とヘルプ、`README.md` の
   数か所。既定値は外に出る値なので利用者が決める
2. **`OK` / `FAIL` 以外の終端応答でタイムアウトまで待つ。** ファームは
   `Bad Parameter`、`Unknow Error`、`Unknown command: [...]` も返す
   （`FIRMWARE/main.c` の `core1_entry()`）。`Mga::sendCommand` はこれを応答行として
   溜め、次の行を待って 5 秒のタイムアウトで落ちる。直すなら数行
3. **前の実行の残りが届くおそれ。** ファームは 2026-09 の版で、DTR の変化で送信
   キューを捨てるのをやめた（`doc/firmware-compat.md`）。BSND の途中で止めた後に
   開き直すと、古いバイトが届くおそれがある。`Mga::open()` の `tcflush` は PC 側
   しか捨てない。対策案は、開いた直後に break を送り（ファームの
   `tud_cdc_send_break_cb` がキューを捨てる）、しばらく空読みすること。未検証で、
   実機での再現も未確認
4. **RMSET / RMRD への対応。** ファーム 260531 以降は、バンク切り替えを装置の中で
   済ませて一括で読める。速くなる見込み。プロファイルの JSON 形式か CLI に手が入る
   （外に出る値）。ファームの版の判定に HVER の解析が要り、HVER の書式は 260531 で
   変わっている
5. **SMTH（読み出しと同時の 32 ビットハッシュ）で読み違いを検出する。** 読み直しの
   方針を決める必要がある
6. **HSET（/RD・/WR の幅、アクセス後の待ち）を CLI から設定する。** オプションが
   一つ増える（外に出る値）
7. **README の不整合。** ビルド手順は `json.hpp` を `third_party/nlohmann/` に置けと
   書くが、CMake は `include/` を見ており、`include/nlohmann/json.hpp` は既に
   同梱されている。ディレクトリ構成の図も `third_party/` を書いている
8. **`.gitignore` に `build/` が無い。** README の手順どおり `cmake -B build` を
   すると未追跡のディレクトリが残る
9. **試験が無い。** 出力形式（`writeIntelHex` など）とプロファイルの読み込みは、
   実機なしで試験できる
10. ~~実機試験の分担~~ 決着（2026-11-01）。実機は利用者の手元にあり、usbipd-win で
    WSL に渡せる。上の「実機での試験」
11. ~~リポジトリ直下の `CLAUDE.md`~~ 作った（2026-11-01）。`.gitignore` で追跡の外に
    置く（利用者の決定）。公開されないので、手元の環境に固有のパスを書いてよい。
    AI がこのリポジトリで作業するときの入口で、この文書を読む順番と手元の
    手順を持つ
12. ~~改行の設定をリポジトリに入れるか~~ 入れた（2026-11-01）。上の「作業ツリーの
    改行は LF」

## 見送った案

- **Claude Code のセッションを WSL から開く。** 2026-11-01 に比べて見送った。
  理由：(1) Claude Code の設定を Windows 側に置いて運用している (2) Windows 側から
  `wsl.exe` でビルドと実行ができることを確かめた。比べた時点では、WSL の git から
  作業ツリーの全ファイルが変更ありに見えることも理由だったが、改行を LF に揃えて
  解消した（上の「作業ツリーの改行は LF」）。WSL 側に Claude Code の設定を揃えたら
  見直す

- **ファームの更新に `msxcr_ffu.exe` を使う。** 2026-11-01 に見送った（利用者の選択）。
  理由：ソースが無く、埋め込みの文字列（`Failed to send _FFU command on all ports`、
  `Test failed on all ports`）から、USB シリアルを順に試す作りに見えた。手元には
  ほかの USB シリアル機器もつながっており、そこへ `_FFU` や `HVER` が届くおそれが
  あった（推測。ツールを動かして確かめてはいない）。また `Select Drive:` という対話の
  入力があるらしく、AI の側から走らせると止まるおそれがあった。ツールと同じ手順を、
  MGA のポートにだけ手で送って済ませた

## 経緯

### 2026-11-01

- ハード側の更新（mgadump の最終コミット 2026-05-12 の直前にあたる `f3082a8` から
  `bb58f7b` まで）を調べた。mgadump が使うコマンドの送受信の形は変わっておらず、
  必須の修正は無い（ソースを読んで判断。実機では確かめていない）。詳細は
  `doc/firmware-compat.md`
- この文書と `doc/firmware-compat.md` を作った。それまでこのリポジトリには AI 向けの
  文書が無かった
- 手元のクローンを `core.autocrlf=false` にし、作業ツリーの改行を LF に揃えた。
  続けて `.gitattributes` を入れた
- 直下に `CLAUDE.md` を作った（追跡の外）
- 実機（REV_B2）のファームを 260418 から 260927 に更新した。ハード側の
  `FIRMWARE/UF2/msxcr_ffu.exe` は使わず、同じ手順（`_FFU` を送って BOOT モードに
  入れ、現れた RP2350 のドライブに uf2 をコピー）を手で踏んだ。更新後の HVER と
  HINF は `doc/firmware-compat.md` の「実機で見た応答」
