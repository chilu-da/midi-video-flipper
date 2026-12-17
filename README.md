# 音MAD自動反転ツール

MIDIのノートが鳴るたびに動画の左右を切り替えるツールです。手作業で反転点を打たずに、曲に合わせた映像を作れます。

## 使い方

Python 3.11とTkinterが必要です。先に `ffmpeg` と `ffprobe` にPATHを通します。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

Windowsでは `.venv/bin/python` の代わりに `.venv\Scripts\python.exe` を使います。

同じタイミングから始まるMIDIと動画を選び、保存先を指定して書き出します。MIDIと動画のずれは事前に直してください。コーデックごとの書き出しは未検証です。
