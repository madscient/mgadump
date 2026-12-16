# MGA が、BSND の途中で閉じて開き直すことを繰り返すと送信を止める現象の再現

MSXPLAYer Game Cartridge Adapter (MGA) に `BSND,0,FFFF` を送り、途中でポートを閉じて開き直すことを
繰り返すと、MGA からホストへの送信が止まる。WSL2 + usbipd-win を通したときに起き、Windows に
直接つないだとき、Linux に直接つないだときは起きなかった。

- `mga_reopen_repro.py`：Linux 用。Python 3 の標準ライブラリだけを使う
- `mga_reopen_repro.cpp`：Windows 用。同じ手順を Windows の API で行う（比べるため）

スロットの電源は入れない（`SPON` を送らない）。送るのは `BSND` と `HVER` だけで、カートリッジの
バスには触らない。break は送らない。

## 現象

- 開き直しても、`BSND` の残りが 1 バイトも届かず、`HVER` にも答えない
- 同じポートのまま 10 秒待っても、閉じて開き直しても戻らない
- 止まっている間も、MGA はコマンドを受け取って実行している。USB ケーブルを抜き差しせずに
  usbipd-win で Windows に戻すと（`usbipd detach`）、Windows で開いた時点で 16,384 バイト
  （すべて 00h）が届き、続いて `HVER` の応答が 4 つ届いた。止まっている間に WSL2 から送った
  `HVER` は 3 つ、Windows から送ったのが 1 つ（1 回の観測）
- USB ケーブルの抜き差しでも戻る

## 確かめた環境

- MGA：`HARDWARE VER : REV_B2`、`FIRMWARE VER : 202612161614`（Firmware 2.11）。カートリッジは
  挿したまま、スロットの電源は入れていない
- WSL2：Windows 10 Pro（10.0.19045）上の WSL2（カーネル 6.18.58.1-microsoft-standard-WSL2、
  Ubuntu 26.04.1 LTS、Python 3.14.4）。usbipd-win 5.3.0 で MGA を渡し、cdc_acm の
  `/dev/ttyACM0` を使った
- Windows：同じ PC から直接。ドライバは標準の usbser.sys
- Linux：別の PC に直接（xHCI のルートハブ）。Rocky Linux 8.6（カーネル 4.18.0-372.16.1.el8_6）、
  Python 3.6.8、cdc_acm

## 使い方

Linux：

```
python3 mga_reopen_repro.py /dev/ttyACM0 [回数 (既定 20)]
```

Windows（Visual Studio の開発者コマンドプロンプトで組む）：

```
cl /std:c++17 /EHsc /O2 /utf-8 mga_reopen_repro.cpp setupapi.lib advapi32.lib
mga_reopen_repro COM3 [回数 (既定 20)]
```

USB の ID（VID:PID = 0B49:26D2）が MGA でないポートには何も送らない。Linux では、使うユーザーが
`dialout` グループに入っている必要がある。

## 送るもの

1. 開いて、届いているものを読み捨て、`HVER` に答えることを確かめて閉じる
2. 次を指定の回数まで繰り返す
   - 開いて `BSND,0,FFFF` を送り、256 バイトだけ読んで閉じる
   - 1 秒待って開き直し、受信が 300ms 途切れるまで読み捨てる（10 秒で打ち切る）
   - `HVER` を送り、`FIRMWARE VER` の行の後に `OK` が 3 秒以内に来れば、答えたとみなす
3. 答えなかったら：同じポートのまま 10 秒待って届いたバイト数を数え、`HVER` を送る。閉じて
   1 秒待ち、開き直して届いたバイト数を数え、`HVER` を送る

開き方は、Linux では raw・115200・8N1 にしてから `tcflush`、Windows では DTR・RTS を立てて
`PurgeComm`。行の終わりは CR LF。

## 結果（2026-12-17）

| ホスト | 回 | 止まったか |
|---|---|---|
| WSL2 | 1 | 9 回目で止まった |
| WSL2 | 2 | 11 回目で止まった |
| WSL2 | 3 | 1 回目で止まった |
| Windows | 1 | 20 回止まらなかった |
| Windows | 2 | 100 回止まらなかった |
| Linux（直結） | 1 | 100 回止まらなかった |

止まらなかった回は、開き直すたびに `BSND` の残りが届いた（WSL2 は 58,434〜61,058 バイト、
Windows は 45,058〜61,442 バイト、Linux（直結）は 65,090 か 65,154 バイト）。

このプログラムの前に、同じ手順の別の道具でも、WSL2 で 2.11 が 5 回目に止まった。
Firmware 260927 でも、WSL2 で同じ手順の 1 回目で止まったことがある（2026-11-01）。

## 分かっていないこと

- 止まるのが WSL2 + usbipd-win のどこによるのか（usbipd-win、WSL2 の Linux の vhci、それらに
  対する MGA の振る舞い）
- REV_F の基板、カートリッジを抜いた状態で起きるか
- 何回目で止まるかを決める条件
