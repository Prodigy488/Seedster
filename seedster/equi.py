"""The equalizer's two Qt halves: the audio path (EqOutput) and the little EQ panel (EqPopup).

While the equalizer is on and music is playing, the player's own speaker output is muted and the same audio - already
decoded and tapped by the player - is run through the filters and sent to the speakers by Seedster instead. When it is
off, or for video, nothing changes at all: the player plays by itself exactly as before."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from . import config
from .eq import BANDS, LABELS, PRESETS, RANGE_DB, Equalizer

_SAMPLE = {"h": QAudioFormat.SampleFormat.Int16, "i": QAudioFormat.SampleFormat.Int32, "f": QAudioFormat.SampleFormat.Float}


class EqOutput(QObject):
    def __init__(self, ctl):
        super().__init__(ctl)
        self.ctl = ctl
        saved = ctl.win.cfg.get("eq") or {}
        self.on = bool(saved.get("on", False))
        self.preset = saved.get("preset", "Flat")
        self.eq = Equalizer()
        self.eq.set_gains(saved.get("gains") or PRESETS["Flat"])
        self.engaged = False
        self.sink: QAudioSink | None = None
        self.io = None
        self._key = None
        self._pending = b""
        self._bpf = 4
        self._rate = 44100
        self._pump = QTimer(self)
        self._pump.setInterval(15)
        self._pump.timeout.connect(self._drain)
        ctl.audio_chunk.connect(self._chunk)
        ctl.player.playbackStateChanged.connect(self._state)
        ctl.track_changed.connect(self._refresh)
        ctl.closed.connect(self._refresh)

    # -- settings
    @property
    def gains(self) -> list[float]:
        return list(self.eq.gains)

    def save(self) -> None:
        self.ctl.win.cfg["eq"] = {"on": self.on, "gains": self.gains, "preset": self.preset}
        config.save(self.ctl.win.cfg)

    def set_on(self, on: bool) -> None:
        self.on = bool(on)
        self.save()
        self._refresh()
        self.ctl.changed.emit()

    def set_gains(self, gains, preset: str = "Custom") -> None:
        self.eq.set_gains(gains)
        self.preset = preset
        self.save()
        self._refresh()

    def set_volume(self, v: float) -> None:
        if self.sink is not None:
            self.sink.setVolume(max(0.0, min(1.0, v)))

    # -- whether the equalizer is the one making the sound right now
    def wanted(self) -> bool:
        c = self.ctl
        return bool(self.on and self.eq.active() and c.current and not c.is_video)

    def _refresh(self, *_a) -> None:
        w = self.wanted()
        if w != self.engaged:
            self.engaged = w
            self.ctl.audio.setMuted(w)
            if not w:
                self._stop_sink()
            else:
                self.flush()

    def _state(self, state) -> None:
        if self.sink is None:
            return
        if state == QMediaPlayer.PausedState:
            self.sink.suspend()
        elif state == QMediaPlayer.PlayingState:
            self.sink.resume()
        else:
            self._stop_sink()

    # -- audio path
    def _chunk(self, raw, fmt: str, channels: int, rate: int) -> None:
        self._refresh()
        if not self.engaged:
            return
        out = None
        try:
            out = self.eq.process(raw, fmt, channels, rate)
        except Exception:  # noqa: BLE001   never let a filter problem silence the music
            out = None
        data = out if out is not None else bytes(raw)
        if fmt not in _SAMPLE:                       # a format we cannot send on: give the sound back to the player
            self.on = False
            self._refresh()
            return
        self._write(data, fmt, channels, rate)

    def _make_sink(self, fmt: str, channels: int, rate: int) -> None:
        self._stop_sink()
        f = QAudioFormat()
        f.setSampleRate(rate)
        f.setChannelCount(channels)
        f.setSampleFormat(_SAMPLE[fmt])
        dev = QMediaDevices.defaultAudioOutput()
        self.sink = QAudioSink(dev, f)
        self._bpf = f.bytesPerFrame()
        self._rate = rate
        self.sink.setBufferSize(int(rate * self._bpf * 0.35))
        self.sink.setVolume(float(self.ctl.audio.volume()))
        self.io = self.sink.start()
        self._key = (fmt, channels, rate)
        self._pending = b""
        self._pump.start()

    def _write(self, data: bytes, fmt: str, channels: int, rate: int) -> None:
        if self.sink is None or self._key != (fmt, channels, rate):
            self._make_sink(fmt, channels, rate)
        self._pending += data
        if len(self._pending) > self._rate * self._bpf * 2:          # far behind: drop the oldest instead of lagging
            self._pending = self._pending[-self._rate * self._bpf:]
        self._drain()

    def _drain(self) -> None:
        if self.io is None or not self._pending:
            return
        room = self.sink.bytesFree()
        if room <= 0:
            return
        room -= room % self._bpf
        n = self.io.write(self._pending[:room])
        if n > 0:
            self._pending = self._pending[n:]

    def flush(self) -> None:
        """After a seek or a new track: throw away what is queued so the old sound does not play on."""
        self._pending = b""
        self.eq.reset()
        if self.sink is not None and self._key:
            fmt, ch, rate = self._key
            self._make_sink(fmt, ch, rate)

    def _stop_sink(self) -> None:
        self._pump.stop()
        if self.sink is not None:
            self.sink.stop()
        self.sink, self.io, self._key, self._pending = None, None, None, b""


class EqPopup(QFrame):
    """The panel that opens from the EQ button: on/off, a preset list and ten sliders."""

    def __init__(self, out: EqOutput, parent: QWidget):
        super().__init__(parent, Qt.Popup)
        self.out = out
        self.setObjectName("queuepop")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.on = QCheckBox("Equalizer on")
        self.on.toggled.connect(self._toggled)
        self.preset = QComboBox()
        self.preset.addItems(list(PRESETS) + ["Custom"])
        self.preset.activated.connect(self._preset)
        reset = QPushButton("Reset")
        reset.clicked.connect(lambda: self._apply("Flat"))
        top.addWidget(self.on)
        top.addStretch(1)
        top.addWidget(self.preset)
        top.addWidget(reset)
        lay.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.sliders: list[QSlider] = []
        self.vals: list[QLabel] = []
        for i, name in enumerate(LABELS):
            col = QVBoxLayout()
            col.setSpacing(3)
            v = QLabel("0")
            v.setObjectName("muted")
            v.setAlignment(Qt.AlignCenter)
            s = QSlider(Qt.Vertical)
            s.setRange(-RANGE_DB, RANGE_DB)
            s.setFixedHeight(130)
            s.setTickPosition(QSlider.TicksRight)
            s.setTickInterval(6)
            s.setToolTip(f"{name} Hz")
            s.valueChanged.connect(lambda val, i=i: self._moved(i, val))
            lab = QLabel(name)
            lab.setObjectName("muted")
            lab.setAlignment(Qt.AlignCenter)
            col.addWidget(v)
            col.addWidget(s, 1, Qt.AlignHCenter)
            col.addWidget(lab)
            row.addLayout(col)
            self.sliders.append(s)
            self.vals.append(v)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.setFixedWidth(470)

    def _toggled(self, on: bool) -> None:
        self.out.set_on(on)
        self._note()

    def _note(self) -> None:
        c = self.out.ctl
        if c.is_video:
            self.note.setText("The equalizer works on music. Video plays unchanged.")
        elif self.out.on and not self.out.eq.active():
            self.note.setText("All sliders are at 0, so the sound is unchanged. Pick a preset or move a slider.")
        else:
            self.note.setText("Drag the sliders (±12 dB) or pick a preset.")

    def _apply(self, name: str) -> None:
        g = PRESETS[name]
        self._set_sliders(g)
        self.out.set_gains(g, name)
        if name != "Flat":
            self.on.setChecked(True)
        self.preset.setCurrentText(name)
        self._note()

    def _preset(self, _i: int) -> None:
        name = self.preset.currentText()
        if name in PRESETS:
            self._apply(name)

    def _moved(self, i: int, val: int) -> None:
        self.vals[i].setText(f"{val:+d}" if val else "0")
        if self._loading:
            return
        g = [s.value() for s in self.sliders]
        match = next((n for n, p in PRESETS.items() if list(p) == g), "Custom")
        self.out.set_gains(g, match)
        self.preset.setCurrentText(match)
        if any(g) and not self.on.isChecked():
            self.on.setChecked(True)
        self._note()

    _loading = False

    def _set_sliders(self, gains) -> None:
        self._loading = True
        for s, v in zip(self.sliders, gains):
            s.setValue(int(round(v)))
        self._loading = False

    def show_above(self, anchor: QWidget) -> None:
        self._set_sliders(self.out.gains)
        self.on.blockSignals(True)
        self.on.setChecked(self.out.on)
        self.on.blockSignals(False)
        self.preset.setCurrentText(self.out.preset if self.out.preset in PRESETS else "Custom")
        self._note()
        self.adjustSize()
        top_right = anchor.mapToGlobal(anchor.rect().topRight())
        self.move(top_right.x() - self.width() + 1, top_right.y() - self.height() - 8)
        self.show()


__all__ = ["EqOutput", "EqPopup", "BANDS"]
