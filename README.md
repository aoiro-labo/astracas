# AstraCas

ACAS（新CAS）チップを PC/SC 経由で調べるためのプロジェクトです。
`CobaltCas`（青色 B-CAS カードのソフト版）にあやかり、
星（Astra）と ISDB-S3 の衛星放送から名前を取りました。

現在は物理カードを使う解析ツールと、APDU 中継の土台を揃えています。
ソフトカード化の調査状況は [docs/softcard-research.md](docs/softcard-research.md) にまとめています。

## 収録ツール

- `acasinfo.py` / `acasinfo_gui.py` — `casinfo Mk-II` の ACAS 版（コンソール / GUI）
- `astracas_proxy.py` — 物理 ACAS チップを TCP で共有する APDU 中継


動作確認環境は SCR3310 ＋ Acasicカード（ACAS チップ）で、ATR は
`3B F0 13 00 FF 91 81 B1 FE 46 1F 03 19` です。

## できること

- ATR、カード ID、初期設定情報（system_key / init_cbc）、通電制御情報の表示
- 2K（B-CAS 互換モード）の契約確認（`90 3c`）
  - bsi.txt から全サービスの契約状況と有効期限を casinfo Mk-II と同じ形式で一覧表示できます
  - リターンコードは ARIB TR-B15 の Table 4.22-1 に準拠
- 2K の ECM を使った視聴可否の判定（`90 34`, P2=02）
- 4K/8K（ARIB STD-B61）の A0 相互認証と ECM 復号
  - mmts 録画から ECM を取り出して契約状態を判定できます
- GUI 版には Information / Contract / 4K / Raw APDU のタブがあります

カードへの書き込みは行わず、読み取りと調査に使うツールです。

## インストール

```sh
pip install pyscard
```

GUI 版は Python 標準の tkinter を使います（Python 3.10 以降を推奨します）。

## 使い方

```sh
# カード情報まとめて表示
python acasinfo.py

# リーダーを指定する
python acasinfo.py --reader 1

# 2K の契約を照会する（CVI と MJD を指定）
python acasinfo.py --cvi 05020797ae50ca15e8e329 --mjd 60000

# 2K の契約一覧を表示する（casinfo Mk-II 同梱の bsi.txt を使用）
python acasinfo.py --bsi bsi.txt

# 2K の ECM で視聴できるか判定する
python acasinfo.py --ecm "<ECM セクション本体の hex>"

# 4K の A0 相互認証を行い、KCK を導出する
python acasinfo.py --a0

# 4K の ECM を復号して視聴可否を判定する
python acasinfo.py --ecm4k "<ECM 本体の hex>"

# mmts ファイル、またはその入ったフォルダをスキャンして 4K の契約を判定する
python acasinfo.py --mmts "Z:\\4K"

# 任意の APDU を送る
python acasinfo.py --raw "90 30 00 02 00"

# GUI を起動する
python acasinfo_gui.py

# APDU 中継を起動する（既定は 127.0.0.1:40773）
python astracas_proxy.py --port 40773 --reader 0
```

## ACAS のコマンドの特徴

ACAS は B-CAS とコマンド体系を共有していますが、P2 バイトが違います。

| コマンド | B-CAS | ACAS |
|---|---|---|
| INIT | `90 30 00 00 00` | `90 30 00 02 00` |
| CARD ID | `90 32 00 00 00` | `90 32 00 01 00` |
| POWER ON | `90 80 00 00 01 00 00` | `90 80 00 01 01 00 00` |
| CONTRACT | `90 3c 00 00 ...` | `90 3c 00 02 ...` |
| ECM (2K) | `90 34 00 00 ...` | `90 34 00 02 ...` |

P2 を 00 のまま送ると `6A86` が返ります。契約照会を P2=01 で送ると固定の
`A104` が返るので、P2=02 を使ってください。

### 2K のリターンコード

| コード | 意味 |
|---|---|
| `0800` / `0400` / `0200` | 契約あり |
| `8500` / `8300` | PPV 購入可 |
| `A103` | 未契約（Kw なし） |
| `8901` | 未契約（契約範囲外） |
| `8902` | 未契約（期限切れ） |
| `A101` | 該当なし |
| `A102` / `A1FE` / `A1FF` | 使用不可のカード |
| `A104` | ACAS データを認識できない |

### 4K/8K について

4K は 2K と仕組みが異なるため、「契約期限の一覧」を返すコマンドはありません。
A0 相互認証で KCK を導出し、ECM の応答から XOR を外してスクランブル鍵が
取り出せるかどうかがそのまま視聴可否（契約状態）を表します。

```
A0 : 90 A0 00 01 10 <固定 8 バイト> <公開鍵 8 バイト> 00
KCK = SHA256(master_key | pub_key | a0response)
SHA256(KCK | pub_key) == a0hash で検証
ECM: 90 34 00 01 <長さ> <ECM> 00
key = SHA256(KCK | ECM[4:27]) XOR ecmResponse
```

マスターキーは `Xview4K/DumpTS-ACAS` の `src/a_cas_card.c` で公開されている
共通のキーを使っています。

## 参考にしたもの

- コマンド体系の解析に `casinfo Mk-II` のソースコードを参照しました
- ACAS の B-CAS 互換モードの解析に `libaribb25`（hendecarows 版）を参照しました
- 4K の A0 / ECM 処理の解析に `Xview4K/DumpTS-ACAS` の `a_cas_card.c` を参照しました

## ライセンス

MIT
