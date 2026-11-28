# acasinfo

ACAS (A-CAS / 新CAS) チップの情報を PC/SC 経由で読み取るツールです。
`casinfo Mk-II` の ACAS 版に相当するコンソール版と GUI 版があります。

テスト環境: SCR3310 + Acasicカード（ACAS チップ）、ATR `3B F0 13 00 FF 91 81 B1 FE 46 1F 03 19`

## 機能

- ATR / カードID / 初期設定情報（system_key, init_cbc）/ 通電制御情報の表示
- 2K (B-CAS 互換モード) の契約確認 (`90 3c`)
  - bsi.txt から全サービスの契約状態と有効期限を一覧表示（casinfo 風）
  - リターンコードは ARIB TR-B15 Table 4.22-1 に準拠
- 2K ECM による視聴可否判定 (`90 34`, P2=02)
- 4K/8K (ARIB STD-B61) の A0 相互認証と ECM 復号
  - mmts 録画から ECM を自動抽出して契約状態を判定
- GUI 版: Information / Contract / 4K / Raw APDU タブ

## インストール

```sh
pip install pyscard
```

GUI 版は Python 標準の tkinter を使用します（Python 3.10 以推奨）。

## 使い方

```sh
# カード情報一式
python acasinfo.py

# リーダーを指定
python acasinfo.py --reader 1

# 2K 契約照会（CVI と MJD を指定）
python acasinfo.py --cvi 05020797ae50ca15e8e329 --mjd 60000

# 2K 契約一覧（casinfo Mk-II 同梱の bsi.txt）
python acasinfo.py --bsi bsi.txt

# 2K ECM で視聴可否を判定
python acasinfo.py --ecm "<ECM section body hex>"

# 4K A0 相互認証（KCK を導出）
python acasinfo.py --a0

# 4K ECM を復号して視聴可否を判定
python acasinfo.py --ecm4k "<ECM body hex>"

# mmts ファイルまたはディレクトリをスキャンして 4K 契約を判定
python acasinfo.py --mmts "Z:\\4K"

# 任意の APDU を送信
python acasinfo.py --raw "90 30 00 02 00"

# GUI
python acasinfo_gui.py
```

## ACAS のポイント

ACAS は B-CAS とコマンド体系を共有していますが、P2 バイトが異なります。

| コマンド | B-CAS | ACAS |
|---|---|---|
| INIT | `90 30 00 00 00` | `90 30 00 02 00` |
| CARD ID | `90 32 00 00 00` | `90 32 00 01 00` |
| POWER ON | `90 80 00 00 01 00 00` | `90 80 00 01 01 00 00` |
| CONTRACT | `90 3c 00 00 ...` | `90 3c 00 02 ...` |
| ECM (2K) | `90 34 00 00 ...` | `90 34 00 02 ...` |

P2=00 で送ると `6A86` が返ります。契約照会を P2=01 で送ると固定の `A104` が返るので P2=02 を使ってください。

### 2K 契約リターンコード

| コード | 意味 |
|---|---|
| `0800` / `0400` / `0200` | 契約あり |
| `8500` / `8300` | PPV 購入可 |
| `A103` | 未契約 (No Kw) |
| `8901` | 未契約 (契約範囲外) |
| `8902` | 未契約 (期限切れ) |
| `A101` | 該当なし |
| `A102` / `A1FE` / `A1FF` | 使用不可カード |
| `A104` | ACAS データ未認識 |

### 4K/8K について

4K は 2K と契約の仕組みが異なり、「契約期限一覧」というコマンドはありません。
A0 相互認証で KCK を導出し、ECM 応答の XOR を外してスクランブル鍵が取れるかが、
そのまま視聴可否（契約状態）を意味します。

```
A0: 90 A0 00 01 10 <固定8B> <公開鍵8B> 00
KCK = SHA256(master_key | pub_key | a0response)
SHA256(KCK | pub_key) == a0hash を検証
ECM: 90 34 00 01 <len> <ECM> 00
key = SHA256(KCK | ECM[4:27]) XOR ecmResponse
```

マスターキーは `Xview4K/DumpTS-ACAS` の `src/a_cas_card.c` で公開されている共通キーを使用しています。
このツールはカードへの書き込みを行いません（読み取り・調査専用）。

## 謝辞

- コマンド体系の解析は `casinfo Mk-II` のソースコードを参考にしました
- ACAS の B-CAS 互換モードは `libaribb25` (hendecarows fork) を参考にしました
- 4K の A0/ECM 処理は `Xview4K/DumpTS-ACAS` の `a_cas_card.c` を参考にしました

## ライセンス

MIT
