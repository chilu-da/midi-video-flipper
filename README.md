# 音MAD自動反転ツール

選んだMIDIのタイミングに合わせて、入力動画を左右反転する区間を切り替えるツールです。

## 制作状況

開発版。ファイル選択、区間の計算、FFmpeg出力と進捗表示を実装しています。

## 動作環境

Python 3.11 と Tkinter。Linuxで必要な場合はディストリビューションの Tkinter パッケージも導入してください。 FFmpeg と FFprobe をPATHに追加します。

## 実行方法

リポジトリ直下で実行します。Windowsではコマンド内の `.venv/bin/python` を `.venv\Scripts\python.exe` に読み替えてください。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

## 制約と残作業

使用するMIDIと動画のタイムラインは事前に揃えてください。FFmpegのコーデックを含む出力テストはこのMacで未実施です。
