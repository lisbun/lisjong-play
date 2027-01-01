# lisjong-play

CLI・GUI、人間の入力と表示、牌譜再生、観戦、live viewerを担当する。

**作業の前に[開発の共通ルール](https://github.com/lisbun/lisjong-project/blob/main/docs/development-rules.md)を読む。** 要点: 予測に相手の手牌や未来を入れない。課金・ランク戦・公開・新しい牌譜や依存の追加は事前承認。秘密情報・牌譜・モデルをcommitしない。mainへ直接pushせず、自動テストの成功後にmergeする。

**live viewer（GUI / browser）はランク戦への参加を伴い得る。** 起動前に[README](README.md)を読み、実際に使う版・設定・Policy・棋譜の公開条件がユーザーの承認と合うことを確かめる。不明なら起動しない。認証情報を表示・記録しない。

## 固有の決まり

- 対局の状態、合法手、応答の優先順位、点数、進行、終了は `lisjong-engine` に従う。ここにルール、Policy、評価の手順を足さない。
- 人間の選択は、engineの公開 `SeatObservation` と `ActionDescriptor` を直接使う。`PolicyInput`・`DecisionContext`・`InternalAction`・`execute_policy()` を通さない。
- engineの内部状態（`MatchState`・`RoundState`・物理牌のID・山・王牌・相手の手牌）を読まず、復元もしない。過去の行動をsnapshotの差から推測せず、engineが渡す順序付きの進行を使う。
- AIの席は `lisjong-arena` の既存の接続を再利用し、変換を重複して作らない。
- 未知の `ActionDescriptor` はエラーにする。Pass・先頭の選択肢・打牌で代用しない。立直の2段階など、engineの判断の単位を保つ。
- `KeyboardInterrupt` はCLIの最上位まで伝える。入出力は差し替えられるようにし、CIで本物の標準入力を使わない。
- 旧 `python-study` のHuman CLIは、動作と使い勝手の参考だけにする。

## 確認

通常版CPython 3.14を使う。変更に関係するテストと、`python -m ruff format --check .`・`python -m ruff check .` を手元で実行する。全件（`python -m unittest discover -s tests -v`）はGitHub Actionsで確認する。
