# ファームとの互換性

**この文書は、mgadump が MGA のファームのどの版まで追従を確かめたかと、次に
確かめるときの手順を持つ。** 読者は AI と開発者。判断と経緯は `doc/plan.md` に書き、
ここには確かめた結果だけを置く。

ハード側のリポジトリは [`v9938/MSXPLAYer_GameAdapter`](https://github.com/v9938/MSXPLAYer_GameAdapter)。
以下のコミット番号はそのリポジトリのもの。

## 確かめた範囲

| 項目 | 値 |
|---|---|
| 起点 | `f3082a8`（2026-05-09）。mgadump の最終コミット（2026-05-12）の直前にあたるハード側のコミット |
| 終点 | `bb58f7b`（2026-09-27、Firmware Version 2.10、REV_F 対応） |
| 確かめた日 | 2026-11-01 |
| 方法 | `com_command.md` の差分と、`FIRMWARE/main.c` の新旧の実装を読み比べた。実機で確かめたのは HVER と HINF の応答だけ（下の「実機で見た応答」）。**mgadump でのダンプは実機で確かめていない** |

## mgadump が使うコマンド

| コマンド | 起点からの変化 | mgadump への影響 |
|---|---|---|
| HVER | 出力が `HARDWARE NAME : …` / `HARDWARE VER : …` / `FIRMWARE VER : …` の3行に変わった（260531、V1.40） | 無し。中身を読まずにそのまま表示している。版を判定する処理を書くなら、新旧両方の書式を読む必要がある（下の「実機で見た応答」） |
| HINF | `MEMWAIT` / `RDWAIT` / `WRWAIT` / `P6MODDE` の4行が増えた | 無し。そのまま表示している |
| SPON / SPOFF | 内部のピン操作が変わった。応答は `OK` のまま | 無し |
| SCHK | 変化なし（1スロット機は `0000` / `0010`） | 無し |
| SMWR | 変化なし。`displayFlag` が真のとき `addr : data` の行を返してから `OK` | 無し。`OK` までの行は読み捨てている |
| SMTR | 実装は変化なし（応答は `OK` / `FAIL` だけ）。仕様書の記載だけが変わった（下記） | 無し |
| BSND | 送信キューの作りが変わった。送り出すのは今も「バイナリ ＋ `OK\n`」 | 無し |
| SMRD | 変化なし（`%04x : %02x`） | 無し（今の mgadump はダンプに使っていない） |
| 改行コード | 受け付ける終端に LFCR が増えた | 無し。mgadump は CRLF を送る |

### 実機で見た応答

2026-11-01、REV_B2 の実機で HVER と HINF を送って見た。

260418 の HVER（旧書式。日付は `__DATE__` の形）：

```
ILF ROM Cassette Reader V2
REV_B2
FIRMWARE DATE
Apr 18 2026
OK
```

260927 の HVER（新書式）：

```
HARDWARE NAME : ILF ROM Cassette Reader V2
HARDWARE VER : REV_B2
FIRMWARE VER : 202609271002
OK
```

- `FIRMWARE VER` は README の「Firmware Version: 2.10」のような版番号ではなく、
  12 桁の日時（`yyyyMMddHHmm`）だった。値はファームの `PROJECT_VERSION` で、
  `FIRMWARE/generate_build_timestamp.cmake` が、ソースファイルのうち更新日時が
  最も新しいものの日時から作る。ビルドした時刻ではない。版の新旧を比べるなら、
  この 12 桁を数として比べられる。旧書式の `Apr 18 2026` とは形が違う
- 260927 の HINF は、起点からある 11 行に続いて `MEMWAIT,0` / `RDWAIT,100` /
  `WRWAIT,18` / `P6MODDE,0` を返した。RDWAIT と WRWAIT の初期値は実装どおりで、
  仕様書の HINF の節（10）とは違う

### 送信キューの捨て方の変化

起点では、DTR / RTS の変化（`tud_cdc_line_state_cb`）で送信キューを捨てていた。
終点では、USB の切断（`tud_umount_cb`）と break（`tud_cdc_send_break_cb`）でだけ
捨てる。ポートを閉じて開き直しても、装置に残った送信データは捨てられない。
mgadump への影響は `doc/plan.md` の未決事項 3（推測、実機で未確認）。

## 起点より後に増えたコマンド

mgadump は使っていない。使うかどうかは `doc/plan.md` の未決事項 4〜6。

| コマンド | 追加 | 概要 |
|---|---|---|
| HSET | `1a2c1c9`（2026-05-24）で実装（それまではダミー） | 0:MEMWAIT、1:RDWAIT（初期値 100 = 1000ns）、2:WRWAIT（初期値 18）、3:P6MODE。値を省くと初期値に戻る |
| SMTH | 260520 | SMTR と同じ読み出しに加えて `<Length> : <HASH>` を返す |
| RMSET / RMRD | 260531（V1.40） | 切り替えアドレス・読み出し窓・バンクの大きさを設定し、指定数のバンクをバッファを使わずに一括送信する |
| SMMR / MDMP | `bb58f7b`（2026-09-27） | M1 サイクルでの読み出し |
| IOTR / IOTW の Mode 引数 | V1.41 | 1 で IO アドレスを1回ごとに加算する |

初期値の数字は `FIRMWARE/main.c` の `HSET_DEFNUM_*` から取った。仕様書の HINF の
節は RDWAIT / WRWAIT の初期値を 10 と書いており、実装と合わない。

## 仕様書の誤記

`com_command.md` が実装と食い違う箇所。mgadump は実装の側に合わせる。

| 箇所 | 仕様書 | 実装（`FIRMWARE/main.c`） |
|---|---|---|
| SMTR の応答 | Data + `OK/FAIL` | 何も出力せず `OK` / `FAIL` だけ（`cmd_slotReadTransfer`） |
| HINF の RDWAIT / WRWAIT の初期値 | 10 (180ns) | RDWAIT 100、WRWAIT 18 |
| HINF の項目名 | `P6MODE` の表記が混在 | 出力は `P6MODDE` |

## 次に確かめるときの手順

1. ハード側で `git fetch` し、上の「終点」から先のコミットを見る：
   `git log --format='%h %ad %s' --date=short <終点>..origin/main -- com_command.md FIRMWARE/`
2. `com_command.md` の差分を読み、mgadump が使うコマンド（上の表の行）に触れて
   いないかを見る
3. 触れていれば、**仕様書ではなく `FIRMWARE/main.c` の該当の `cmd_*` 関数を新旧で
   読み比べる。** 応答の終端は `core1_entry()` が付ける（`OK` / `FAIL` /
   `Bad Parameter` / `Unknow Error`、未登録のコマンドなら `Unknown command: [...]`）
4. 送信側（`cdc_task`、`cdc_bufOutput`）と受信側（`tud_cdc_rx_cb`）の差分も見る。
   バイナリ転送の形と改行の扱いはここで決まる
5. この文書の「確かめた範囲」の終点と表を書き換え、`doc/plan.md` の経緯に一行足す
