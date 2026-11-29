# AstraCas: ソフトカード化の調査記録

## 目的

CobaltCas（青色 B-CAS カードのソフト版）の ACAS 版を作る。
無料放送（NHK BS4K/BS8K、民放 BS4K）の ECM からスクランブル鍵を、
物理カードなしで取得できるようにするのが目標。

## 分かっていること

### ACAS の APDU

| コマンド | APDU | 備考 |
|---|---|---|
| INIT | `90 30 00 01 00` | 2K 互換モードは `P2=02` |
| CARD ID | `90 32 00 01 00` | |
| A0 相互認証 | `90 A0 00 01 10 <固定8B> <公開鍵8B> 00` | SW=9000 |
| ECM | `90 34 00 01 <Lc> <ECM> 00` | P2=01 |
| EMM | `90 36 00 01 <Lc> <EMM> 00` | P2=01 |

### 鍵の導出（公開実装で確認）

```
KCK = SHA256(master_key | pub_key | a0response)
key = SHA256(KCK | ECM[4:27]) XOR ecmResponse
```

マスターキーと公開鍵は `Xview4K/DumpTS-ACAS` の `a_cas_card.c` で公開されている。
この PC の ACAS チップで A0 認証が成功し、ハッシュが一致することを確認した。

### ATR

`3B F0 13 00 FF 91 81 B1 FE 46 1F 03 19`

## 障壁

`ecmResponse`（カードが返す 32 バイト）はチップ内部のワークキー（Kw）に依存する。
公開情報だけからの再現を試みたが、以下の導出候補はすべて不一致だった。

- `SHA256(KCK | ECM[0:4])`
- `SHA256(KCK | ECM[0:16])`
- `SHA256(KCK | ECM[4:8])`
- `SHA256(KCK | ECM[8:31])`
- `SHA256(KCK | ECM[27:50])`
- `SHA256(KCK | ECM)`
- `SHA256(master_key | ECM[4:27])`
- `SHA256(master_key | ECM)`

CobaltCas は `default_card_image.h` に青カードのワークキーを埋め込んでいるが、
ACAS のワークキーは公開されていない。

## 録画の解析結果

`Z:\4K\*.mmts` を TLV（type 0x03 / cid 0x61）→ MMTP（payload_type 2）→
M2 セクションとして解析した結果（例: 20260817-0000 BSテレ東4K, 352MB）:

| table_id | 種類 | セクション数 |
|---|---|---|
| 0x00 | PA | 322 |
| 0x82 | ECM | 160 |
| 0x8B〜0x8D, 0x94 など | EIT/SDT 系 | 若干 |
| **0x84** | **EMM** | **0** |
| **0x86** | **CAT** | **0** |

CAT が無いため EMM PID が特定できず、録画に EMM は含まれていない。
自チップの CAS モジュール ID `09 21 9E A5 79 5D` をファイル全体から探しても一致なし。

## ARIB STD-B61 英語版（v1.4-E1, 263 ページ）の確認

規格を入手して該当箇所を読んだ。

- 4.6.1.7 ECM Decryption:
  "The decryption algorithm is not defined in this standard Volume 1, Part 2."
- 4.6.3.7 EMM Decryption:
  "The decryption algorithm is not defined in this standard Volume 1, Part 2."
- Part 3 の 2.4.1 / 2.4.2 も「triple key system」と要件を述べるだけで、
  具体的なアルゴリズムや鍵導出は記載しない。

つまり **ECM 復号も EMM 復号も、規格では「定義しない」と明記されている**。
公開仕様を読んでも、カード内部の復号処理をソフトで再現することはできない。
CobaltCas が可能だったのは、B-CAS 青カードの鍵集合が公開されていたためで、
ACAS ではそれに相当する情報が公開されていない。

## 結論

この PC の録画と公開情報だけでは、ワークキーを取得できない。
完全なソフトカード版を作るには、少なくとも次のいずれかが必要。

1. EMM が含まれる生放送を、実チップで受信しながらキャプチャする
2. 実チップからワークキーを取り出す手段を見つける
3. ARIB STD-B61 の EMM 個別メッセージの暗号化方式を実装し、
   自チップ宛て EMM をマスターキーで復号する（仕様書の入手が必要）

## 公式ファームウェアの試み

Sharp は 4S-C00AS1 の更新ファイルを公式公開している。

```
https://jp.sharp/support/restricted/support/bd/usb_ud_data/HD30_BS1909122.zip
  → HD30_134.RVP (71,190,400 bytes) + HD30.SIG (256 bytes)
```

分解せずに入手できたが、RVP は全体が暗号化されている。
1MB ごとのエントロピーが全ブロックで 7.9998 前後（＝暗号文）。
`unixtract` の RVP/MVP 対応は「古い XOR 暗号化タイプのみ」で、
この 2019 年型は「Input format not recognized」で弾かれた。

新しい RVP の復号鍵／アルゴリズムは公開されていない。
鍵はチューナーのブートローダ側にあると推定され、
結局ハードウェアアクセス（UART／フラッシュダンプ）が必要になる。

当面は、物理カードを前提とした APDU 中継（`astracas_proxy.py`）と、
A0/KCK 導出を含む解析基盤を整備する。

## 範囲

有料放送の鍵を扱う機能は実装しない。CobaltCas と同じく無料放送のみを対象とする。
