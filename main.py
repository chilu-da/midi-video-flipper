"""
音MAD自動反転ツール
MIDIファイルのノートイベントに合わせて、動画の左右反転状態を切り替えた映像を自動生成する。

pip install pretty_midi
※ ffmpeg / ffprobe が PATH に通っている必要があります
"""

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from tkinter import (BOTH, DISABLED, END, NORMAL, Text, Tk, filedialog,
                     messagebox, ttk)

import pretty_midi


# ---------------------------------------------------------------------------
# MidiParser: MIDIファイルからノートオン時刻リストを取得
# ---------------------------------------------------------------------------
class MidiParser:
    @staticmethod
    def parse(midi_path: str) -> list[float]:
        """MIDIファイルを読み込み、全ノートオンの開始時刻(秒)をソート済みで返す。"""
        try:
            pm = pretty_midi.PrettyMIDI(midi_path)
        except Exception as e:
            raise RuntimeError(f"MIDI読み込みに失敗しました: {e}")

        times: list[float] = []
        for inst in pm.instruments:
            for note in inst.notes:
                times.append(float(note.start))

        # 重複除去してソート
        times = sorted(set(times))
        return times


# ---------------------------------------------------------------------------
# VideoProbe: ffprobe で動画情報を取得
# ---------------------------------------------------------------------------
class VideoProbe:
    @staticmethod
    def probe(path: str) -> dict:
        """ffprobe で動画の長さ・fps・音声有無などを取得する。"""
        if shutil.which('ffprobe') is None:
            raise FileNotFoundError('ffprobe が見つかりません。PATH を確認してください。')

        try:
            result = subprocess.run(
                ['ffprobe', '-v', 'quiet', '-print_format', 'json',
                 '-show_format', '-show_streams', path],
                capture_output=True, text=True, encoding='utf-8', errors='ignore',
            )
            info = json.loads(result.stdout)
        except Exception as e:
            raise RuntimeError(f"ffprobe に失敗しました: {e}")

        vstream = None
        astream = None
        for s in info.get('streams', []):
            if s.get('codec_type') == 'video' and vstream is None:
                vstream = s
            elif s.get('codec_type') == 'audio' and astream is None:
                astream = s

        duration = float(info.get('format', {}).get('duration', 0.0))

        fps = None
        if vstream and 'r_frame_rate' in vstream:
            rate = vstream['r_frame_rate']
            if rate != '0/0':
                num, den = map(int, rate.split('/'))
                if den != 0:
                    fps = float(num) / float(den)

        return {
            'duration': duration,
            'fps': fps,
            'has_video': vstream is not None,
            'has_audio': astream is not None,
        }


# ---------------------------------------------------------------------------
# SegmentBuilder: 時刻リストと動画尺から区間と反転状態を計算
# ---------------------------------------------------------------------------
class SegmentBuilder:
    @staticmethod
    def build(times: list[float], duration: float) -> tuple[list[tuple[float, float]], list[bool]]:
        """
        times: ノートオン時刻のリスト
        duration: 動画全体の長さ(秒)

        戻り値: (区間リスト, 反転フラグリスト)
          区間リスト: [(start, end), ...]
          反転フラグリスト: [True/False, ...]  True=hflip適用
        """
        # 0秒未満・動画尺超えを除外
        times = [t for t in times if 0.0 <= t < duration]
        times = sorted(times)

        # 区間を作る
        seg_starts = [0.0] + times
        seg_ends = times + [duration]
        segments = list(zip(seg_starts, seg_ends))

        # 反転状態をトグルで決める (最初は通常=False)
        flips: list[bool] = []
        state = False
        for i in range(len(segments)):
            flips.append(state)
            if i < len(times):
                state = not state

        return segments, flips


# ---------------------------------------------------------------------------
# VideoProcessor: ffmpeg で区間ごとに反転/通常を切り替えて結合
# ---------------------------------------------------------------------------
class VideoProcessor:
    @staticmethod
    def process(
        input_path: str,
        times: list[float],
        output_path: str,
        progress_callback=None,
        log_callback=None,
    ):
        """MIDIタイミングに基づいて左右反転を交互に適用した動画を生成する。"""

        if shutil.which('ffmpeg') is None:
            raise FileNotFoundError('ffmpeg が見つかりません。PATH を確認してください。')

        # 動画情報を取得
        probe = VideoProbe.probe(input_path)
        duration = probe['duration']
        if duration <= 0:
            raise RuntimeError('動画の長さを取得できませんでした。')

        if log_callback:
            log_callback(f'動画の長さ: {duration:.2f} 秒')

        # 区間を建てる
        segments, flips = SegmentBuilder.build(times, duration)

        if log_callback:
            log_callback(f'区間数: {len(segments)}')
            flip_count = sum(flips)
            log_callback(f'反転する区間: {flip_count} / {len(segments)}')

        # ---- filter_complex を組み立てる ----
        filter_parts: list[str] = []
        concat_inputs: list[str] = []

        for idx, ((s, e), do_flip) in enumerate(zip(segments, flips)):
            vl = f'v{idx}'
            al = f'a{idx}'

            # 映像: 切り出し → 時刻リセット → 必要なら左右反転
            vf = f'[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS'
            if do_flip:
                vf += ',hflip'
            vf += f'[{vl}]'

            # 音声: 切り出し → 時刻リセット
            af = f'[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[{al}]'

            filter_parts.append(vf)
            filter_parts.append(af)
            concat_inputs.append(f'[{vl}][{al}]')

        # 全区間をつなげる
        concat_str = ''.join(concat_inputs)
        filter_parts.append(
            f'{concat_str}concat=n={len(segments)}:v=1:a=1[outv][outa]'
        )

        filtergraph = ';'.join(filter_parts)

        # ログに filter_complex の要点を出す (長すぎる場合は先頭と末尾)
        if log_callback:
            if len(filtergraph) > 500:
                log_callback('filter_complex (先頭): ' + filtergraph[:200] + ' ...')
                log_callback('filter_complex (末尾): ... ' + filtergraph[-200:])
            else:
                log_callback('filter_complex: ' + filtergraph)

        # 反転区間をログに出す
        if log_callback:
            for idx, ((s, e), do_flip) in enumerate(zip(segments, flips)):
                label = '【反転】' if do_flip else '【通常】'
                log_callback(f'  区間{idx}: {s:.3f}s ～ {e:.3f}s {label}')

        # ---- ffmpeg コマンドを組み立てる ----
        cmd = [
            'ffmpeg', '-y',
            '-i', input_path,
            '-filter_complex', filtergraph,
            '-map', '[outv]', '-map', '[outa]',
            '-c:v', 'libx264', '-c:a', 'aac',
            '-movflags', '+faststart',
            output_path,
        ]

        if log_callback:
            log_callback('ffmpeg を実行中...')

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        # stderr から進捗を読み取る
        time_re = re.compile(r'time=(\d+):(\d+):(\d+\.\d+)')

        while True:
            line = proc.stderr.readline()
            if not line:
                break
            try:
                line = line.decode('utf-8', errors='ignore') if isinstance(line, bytes) else line
            except Exception:
                line = str(line)

            m = time_re.search(line)
            if m:
                hh, mm, ss_val = m.group(1), m.group(2), m.group(3)
                secs = int(hh) * 3600 + int(mm) * 60 + float(ss_val)
                progress = min(max(secs / duration, 0.0), 1.0)
                if progress_callback:
                    progress_callback(progress)

        rc = proc.wait()
        if rc != 0:
            # stderr の残りを読んでエラー内容を取得
            remaining = proc.stderr.read()
            err_detail = ''
            if remaining:
                err_detail = remaining.decode('utf-8', errors='ignore').strip()
                err_detail = err_detail[-500:]  # 末尾500文字だけ
            raise RuntimeError(f'ffmpeg が異常終了しました (終了コード {rc})\n{err_detail}')

        if progress_callback:
            progress_callback(1.0)

        if log_callback:
            log_callback('ffmpeg 完了')


# ---------------------------------------------------------------------------
# App: tkinter GUI
# ---------------------------------------------------------------------------
class App:
    def __init__(self, root: Tk):
        self.root = root
        root.title('音MAD自動反転ツール')

        self.midi_path: str | None = None
        self.video_path: str | None = None
        self.output_dir: str | None = None

        frm = ttk.Frame(root, padding=8)
        frm.pack(fill=BOTH, expand=True)

        # MIDI選択
        btn_midi = ttk.Button(frm, text='MIDI選択', command=self.select_midi)
        btn_midi.grid(row=0, column=0, sticky='ew', padx=4, pady=4)
        self.lbl_midi = ttk.Label(frm, text='未選択')
        self.lbl_midi.grid(row=0, column=1, sticky='w', padx=4)

        # 動画選択
        btn_video = ttk.Button(frm, text='動画選択', command=self.select_video)
        btn_video.grid(row=1, column=0, sticky='ew', padx=4, pady=4)
        self.lbl_video = ttk.Label(frm, text='未選択')
        self.lbl_video.grid(row=1, column=1, sticky='w', padx=4)

        # 出力フォルダ選択
        btn_out = ttk.Button(frm, text='出力フォルダ', command=self.select_output)
        btn_out.grid(row=2, column=0, sticky='ew', padx=4, pady=4)
        self.lbl_out = ttk.Label(frm, text='未選択')
        self.lbl_out.grid(row=2, column=1, sticky='w', padx=4)

        # 実行ボタン
        self.run_btn = ttk.Button(frm, text='実行', command=self.on_run)
        self.run_btn.grid(row=3, column=0, sticky='ew', padx=4, pady=8)

        # 進捗バー
        self.progress = ttk.Progressbar(
            frm, orient='horizontal', length=400, mode='determinate'
        )
        self.progress.grid(row=3, column=1, sticky='ew', padx=4)

        # ログ欄
        self.log = Text(frm, height=14, state=DISABLED)
        self.log.grid(row=4, column=0, columnspan=2, pady=8, sticky='nsew')

        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(4, weight=1)

        # ボタン一覧 (有効/無効切替用)
        self.buttons = [btn_midi, btn_video, btn_out, self.run_btn]

    # ---- ログ操作 ----
    def append_log(self, msg: str):
        self.log.config(state=NORMAL)
        self.log.insert(END, msg + '\n')
        self.log.see(END)
        self.log.config(state=DISABLED)

    # ---- 進捗更新 ----
    def update_progress(self, value: float):
        self.progress['value'] = value * 100

    # ---- ファイル選択 ----
    def select_midi(self):
        p = filedialog.askopenfilename(
            title='MIDIファイルを選択',
            filetypes=[('MIDI', '*.mid;*.midi')],
        )
        if p:
            self.midi_path = p
            self.lbl_midi.config(text=os.path.basename(p))

    def select_video(self):
        p = filedialog.askopenfilename(
            title='動画ファイルを選択',
            filetypes=[('動画', '*.mp4;*.mov;*.mkv;*.avi')],
        )
        if p:
            self.video_path = p
            self.lbl_video.config(text=os.path.basename(p))

    def select_output(self):
        p = filedialog.askdirectory(title='出力フォルダを選択')
        if p:
            self.output_dir = p
            self.lbl_out.config(text=p)

    # ---- ボタン有効/無効 ----
    def set_buttons_state(self, enabled: bool):
        state = NORMAL if enabled else DISABLED
        for b in self.buttons:
            b.config(state=state)

    # ---- 実行 ----
    def on_run(self):
        if not self.midi_path or not self.video_path or not self.output_dir:
            messagebox.showerror(
                'エラー', 'MIDI, 動画, 出力フォルダをすべて選択してください'
            )
            return

        base = Path(self.video_path).stem
        out_path = os.path.join(self.output_dir, f'{base}_flip.mp4')

        # 上書き確認
        if os.path.exists(out_path):
            if not messagebox.askyesno(
                '上書き確認',
                f'{out_path}\nは既に存在します。上書きしますか？',
            ):
                return

        self.set_buttons_state(False)
        self.progress['value'] = 0
        self.append_log('=' * 50)
        self.append_log('処理を開始します...')

        def worker():
            try:
                # MIDI解析
                times = MidiParser.parse(self.midi_path)
                self.root.after(0, lambda: self.append_log(
                    f'MIDIイベント数: {len(times)}'
                ))

                # 進捗・ログのコールバック (画面の本流で安全に実行)
                def on_progress(val):
                    self.root.after(0, lambda v=val: self.update_progress(v))

                def on_log(msg):
                    self.root.after(0, lambda m=msg: self.append_log(m))

                # 動画処理
                VideoProcessor.process(
                    self.video_path,
                    times,
                    out_path,
                    progress_callback=on_progress,
                    log_callback=on_log,
                )

                self.root.after(0, lambda: self.append_log(
                    f'処理が完了しました: {out_path}'
                ))
                self.root.after(0, lambda: messagebox.showinfo(
                    '完了', '変換が完了しました'
                ))

            except FileNotFoundError as e:
                err_msg = str(e)
                self.root.after(0, lambda: self.append_log('エラー: ' + err_msg))
                self.root.after(0, lambda: messagebox.showerror('エラー', err_msg))

            except Exception as e:
                err_msg = str(e)
                self.root.after(0, lambda: self.append_log('エラー: ' + err_msg))
                self.root.after(0, lambda: messagebox.showerror('エラー', err_msg))

            finally:
                self.root.after(0, lambda: self.set_buttons_state(True))

        t = threading.Thread(target=worker, daemon=True)
        t.start()


# ---------------------------------------------------------------------------
# エントリポイント
# ---------------------------------------------------------------------------
def main():
    root = Tk()
    root.geometry('900x560')
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
