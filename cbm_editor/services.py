from .timeline import *
from .video import *
from .network import open_url
from .bass_audio import MP3_OUTPUT_PRIMING_MS, mp3_priming_ms
from .update_archives import extract_linux_appimage_archive, extract_windows_executable_archive
from .versioning import parse_release_tag, release_tag_from_filename, select_available_update
import html
import urllib.error
import uuid
import time
import weakref
from PyQt6.QtCore import QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QSizeF, QVariantAnimation
from PyQt6.QtGui import QMovie
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QTextBrowser

register_shared_globals(globals())

class AnimatedSplashScreen(QWidget):
    finished = pyqtSignal()
    
    def __init__(self, icon_path, target_x=None, target_y=None):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowOpacity(0.0)
        
        self.pixmap = QPixmap(icon_path) if icon_path else QPixmap()
        if self.pixmap.isNull():
            self.pixmap = QPixmap(256, 256)
            self.pixmap.fill(Qt.GlobalColor.transparent)
        
        self.pixmap = self.pixmap.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.setFixedSize(400, 400)
        
        if target_x is not None and target_y is not None:
            target_screen = None
            for screen in QApplication.screens():
                geom = screen.geometry()
                if geom.contains(target_x, target_y):
                    target_screen = screen
                    break
            
            if target_screen:
                screen_geom = target_screen.geometry()
                self.move(screen_geom.x() + (screen_geom.width() - self.width()) // 2,
                         screen_geom.y() + (screen_geom.height() - self.height()) // 2)
            else:
                screen = QApplication.primaryScreen().geometry()
                self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)
        else:
            screen = QApplication.primaryScreen().geometry()
            self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)
        
        self.start_time = QElapsedTimer()
        self.duration = 3000
        self.fade_in_duration = 800
        self.fade_duration = 500
        self.animation_complete = False
        self.animation_started = False
        self.startup_ready = True
        self.status_text = ""
        
        self.timer = QTimer(self)
        self.timer.setInterval(max(1, int(1000 / max(1, TARGET_FPS))))
        self.timer.timeout.connect(self.update_animation)

        self.boot_sound = None
        self.boot_channel = None
        self._boot_sound_prepared = False

    def load_boot_sound(self):
        base_path = get_base_path()
        sound_path = None
        
        internal_boot = os.path.join(base_path, "sounds", "boot.wav")
        if not os.path.exists(internal_boot):
             internal_boot = os.path.join(base_path, "boot.wav")
        
        target_boot_path = None
        ui_volume = 1.0
        res_dir = get_chart_editor_resources_directory(create=True)
        target_boot_path = res_dir / "boot.wav"
        if not target_boot_path.exists() and os.path.exists(internal_boot):
             try: shutil.copy2(internal_boot, target_boot_path)
             except: pass

        config_path = res_dir / "editor_config.json"
        if config_path.exists():
             try:
                 with open(config_path, 'r') as f:
                     config_data = json.load(f)
                     ui_volume = config_data.get("settings", {}).get("ui_volume", 1.0)
             except: pass
        
        if target_boot_path and target_boot_path.exists():
             sound_path = str(target_boot_path)
        elif os.path.exists(internal_boot):
             sound_path = internal_boot

        if sound_path:
            try:
                with OutputSuppressor():
                    self.boot_sound = get_audio_engine().load_sound(sound_path)
                    self.boot_sound.set_volume(ui_volume)
            except:
                pass

    def set_status(self, text):
        self.status_text = text
        self.update()

    def start_animation(self, play_sound=True):
        if self.animation_started or not self.startup_ready:
            return
        if play_sound:
            self.prepare_animation()
        self.animation_started = True
        self.start_time.start()
        self.timer.start()
        if play_sound:
            self.start_boot_sound()

    def prepare_animation(self):
        if not self._boot_sound_prepared:
            self.load_boot_sound()
            self._boot_sound_prepared = True

    def start_boot_sound(self):
        self.prepare_animation()
        if self.boot_sound:
            try:
                self.boot_channel = self.boot_sound.play()
            except Exception:
                pass

    def update_animation(self):
        elapsed = self.start_time.elapsed()
        if elapsed >= self.duration:
            if not self.startup_ready:
                self.setWindowOpacity(1.0)
                return
            if not self.animation_complete:
                self.animation_complete = True
                self.timer.stop()
                self.setWindowOpacity(0.0)
                self.finished.emit()
            return
        
        if elapsed < self.fade_in_duration:
            opacity = elapsed / self.fade_in_duration
            self.setWindowOpacity(min(1.0, opacity))
        elif self.startup_ready and elapsed > self.duration - self.fade_duration:
             opacity = 1.0 - ((elapsed - (self.duration - self.fade_duration)) / self.fade_duration)
             self.setWindowOpacity(max(0.0, opacity))
        else:
             self.setWindowOpacity(1.0)
             
        self.update()
    
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        
        elapsed = self.start_time.elapsed() if self.animation_started else 0
        progress = min(1.0, elapsed / self.duration)
        scale = 1.0 + (0.3 * progress)
        
        w = self.pixmap.width() * scale
        h = self.pixmap.height() * scale
        
        x = (self.width() - w) / 2
        y = (self.height() - h) / 2
        
        target_rect = QRectF(x, y, w, h)
        p.drawPixmap(target_rect, self.pixmap, QRectF(self.pixmap.rect()))
        if self.status_text:
            p.setPen(QColor("white"))
            p.drawText(QRectF(20, 350, 360, 40), Qt.AlignmentFlag.AlignCenter, self.status_text)

class AudioSynchronizerDialog(QDialog):
    OFFSET_LIMIT_MS = 5000

    def paintEvent(self, event):
        if self.property('embedded_popup'):
            window = self.window()
            paint_embedded_flyout(self, getattr(window, 'ui_brightness', 60), getattr(window, 'global_scale', 1.0))
        else:
            super().paintEvent(event)

    def showEvent(self, event):
        apply_shadows_to_container(self)
        if hasattr(super(), "showEvent"): super().showEvent(event)

    def __init__(self, parent, audio_path, bpm, offset, metronome_path):
        super().__init__(parent)
        scale = widget_global_scale(self)
        self.setWindowTitle("Offset Audio")
        self.audio_path = audio_path
        self.project_folder = Path(getattr(parent, "project_folder", Path(audio_path).parent))
        self.saved_audio_offset_ms = load_media_settings(self.project_folder)["audio_offset_ms"]
        self.is_mp3 = Path(audio_path).suffix.lower() == ".mp3"
        backup_path = self.audio_source_path()
        source_path = backup_path if backup_path.is_file() else Path(audio_path)
        self.active_priming_ms = mp3_priming_ms(audio_path)
        self.source_priming_ms = mp3_priming_ms(source_path)
        self.preview_waveform_source = backup_path if self.is_mp3 and self.saved_audio_offset_ms and backup_path.is_file() else None
        self.bpm = bpm
        self.offset = offset
        self.metronome_path = metronome_path
        self.playing = False
        self.preview_stream = None
        self.preview_wait_until = 0.0
        self.preview_seek_ms = 0.0
        self.timeline = parent.timeline if hasattr(parent, 'timeline') else None
        self.save_worker = None
        self.save_temp_path = None
        self.save_offset_ms = None
        self.save_progress_dialog = None
        
        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        layout.setContentsMargins(20, 10, 20, 18)
        layout.setSpacing(9)
        title = QLabel("Offset Audio")
        title.setStyleSheet(scale_stylesheet_dimensions("font-size: 14pt; font-weight: 600;", scale))
        layout.addWidget(title)

        form = QFormLayout()
        self.spin_delay = QSpinBox()
        self.spin_delay.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin_delay.setRange(-self.OFFSET_LIMIT_MS, self.OFFSET_LIMIT_MS)
        self.spin_delay.setSuffix(" ms")
        self.spin_delay.setToolTip("Total offset from the original audio. Positive values add silence; negative values cut the beginning.")
        if self.is_mp3:
            self.spin_delay.setToolTip(
                "Negative values trim audio after the red MP3 padding. Positive values add silence after it."
            )
        self.spin_delay.setValue(self.saved_audio_offset_ms)
        self.spin_delay.valueChanged.connect(self.on_delay_changed)
        form.addRow("Total delay:", self.spin_delay)
        layout.addLayout(form)
        
        self.lbl_status = QLabel("Ready")
        layout.addWidget(self.lbl_status)
        
        btn_layout = QHBoxLayout()
        self.btn_play = QPushButton("Play Preview")
        self.btn_play.clicked.connect(self.toggle_play)
        btn_layout.addWidget(self.btn_play, 1)
        
        self.btn_reset = QPushButton("Reset")
        self.btn_reset.clicked.connect(self.reset_offset)
        btn_layout.addWidget(self.btn_reset, 1)

        self.btn_save = QPushButton("Save && Close")
        self.btn_save.clicked.connect(self.save)
        btn_layout.addWidget(self.btn_save, 1)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel, 1)
        
        layout.addLayout(btn_layout)
        
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(400)
        self.preview_timer.timeout.connect(self.restart_preview)
        
        self.start_time = 0
        self.beat_interval = 60000 / self.bpm if self.bpm > 0 else 500
        
        try:
            self.click_sound = get_audio_engine().load_sound(self.metronome_path)
        except:
            self.click_sound = None
        apply_layout_scale(self, scale)
        button_height = max(32, int(round(42 * scale)))
        for button in (self.btn_play, self.btn_reset, self.btn_save, self.btn_cancel):
            button.setMinimumHeight(button_height)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def reset_offset(self):
        try:
            audio_path = Path(self.audio_path)
            backup_path = self.audio_source_path()
            
            if backup_path.exists():
                self.stop(release=True)
                temporary = audio_path.with_name(
                    f".{audio_path.stem}.restore-{time.time_ns()}.tmp{audio_path.suffix}"
                )
                shutil.copy2(backup_path, temporary)
                os.replace(temporary, audio_path)
                update_media_offset(self.project_folder, "audio_offset_ms", 0)
                self.saved_audio_offset_ms = 0
                self.lbl_status.setText("Audio reset from backup!")
                
                if self.timeline:
                    self.timeline.temp_waveform_offset = 0
                    self.timeline.update()
                
                self.accept()
                return

            else:
                self.lbl_status.setText("No backup found.")
        except Exception as e:
            self.lbl_status.setText(f"Reset Error: {e}")

        self.on_delay_changed()

    def preview_priming_ms(self, delay):
        if not self.is_mp3:
            return 0.0
        if delay == self.saved_audio_offset_ms:
            return self.active_priming_ms
        if delay == 0:
            return self.source_priming_ms
        return MP3_OUTPUT_PRIMING_MS

    def on_delay_changed(self):
        if self.timeline:
            delay = self.spin_delay.value()
            offset = delay - self.saved_audio_offset_ms
            if self.is_mp3:
                priming_ms = self.preview_priming_ms(delay)
                self.timeline.preview_waveform_priming_ms = priming_ms
                if self.preview_waveform_source is not None:
                    offset = delay + priming_ms - self.source_priming_ms
                else:
                    offset += priming_ms - self.active_priming_ms
            self.timeline.temp_waveform_offset = offset
            self.timeline.update()
        
        if self.playing:
            self.stop()
            self.lbl_status.setText("Updating preview...")
            self.preview_timer.start()

    def restart_preview(self):
        self.play()

    def toggle_play(self):
        if self.playing:
            self.stop()
        else:
            self.play()
            
    def stop(self, release=False):
        self.preview_timer.stop()
        if self.preview_stream:
            self.preview_stream.stop()
            if release:
                self.preview_stream.free()
                self.preview_stream = None
        self.timer.stop()
        self.playing = False
        self.preview_wait_until = 0.0
        self.btn_play.setText("Play Preview")
        self.lbl_status.setText("Stopped.")

    def play(self):
        if not os.path.exists(self.audio_path): return
        
        self.lbl_status.setText("Starting preview...")
        delay = self.spin_delay.value()
        source_path = self.audio_source_path()
        if not source_path.exists():
            source_path = Path(self.audio_path)
        
        try:
            if self.preview_stream is None:
                self.preview_stream = get_audio_engine().load_stream(source_path)
            else:
                self.preview_stream.stop()
            self.start_time = time.perf_counter() * 1000.0
            self.preview_seek_ms = self.source_priming_ms + max(0, -delay)
            preview_wait_ms = self.preview_priming_ms(delay) + max(0, delay)
            if preview_wait_ms > 0:
                self.preview_wait_until = self.start_time + preview_wait_ms
            else:
                self.preview_stream.play_from_ms(self.preview_seek_ms)
            
            if self.timeline:
                start_beats = self.timeline.ms_to_visual_beats(0)
                self.next_beat = math.ceil(start_beats)
            else:
                self.next_beat = self.offset
                
            self.timer.start(10)
            self.playing = True
            self.btn_play.setText("Stop")
            self.lbl_status.setText("Playing...")
            
        except Exception as e:
            self.lbl_status.setText(f"Error: {e}")

    def tick(self):
        if not self.preview_stream:
            self.stop()
            return

        now = time.perf_counter() * 1000.0
        if self.preview_wait_until > 0.0:
            if now >= self.preview_wait_until:
                self.preview_wait_until = 0.0
                self.preview_stream.play_from_ms(self.preview_seek_ms)
        elif not self.preview_stream.get_busy():
            self.stop()
            return
            
        current_pos = now - self.start_time
        
        if self.timeline:
            current_beats = self.timeline.ms_to_visual_beats(current_pos)
            
            if current_beats >= self.next_beat:
                if self.click_sound:
                    try:
                        self.click_sound.play()
                    except: pass
                self.next_beat = math.ceil(current_beats + 0.001)
        else:
            if current_pos >= self.next_beat:
                if self.click_sound:
                    try:
                        self.click_sound.play()
                    except: pass
                self.next_beat += self.beat_interval

    def save(self):
        self.spin_delay.interpretText()
        delay = self.spin_delay.value()
        if delay == self.saved_audio_offset_ms:
            self.accept()
            return

        self.stop(release=True)
        suffix = Path(self.audio_path).suffix.lower()
        if suffix not in {".mp3", ".wav"}:
            self.lbl_status.setText("Save Error: physical offset saving supports MP3 and WAV.")
            return
        self.lbl_status.setText("Saving audio offset...")
        self.spin_delay.setEnabled(False)
        self.btn_play.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self.btn_save.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        audio_path = Path(self.audio_path)
        try:
            source_path = self.ensure_audio_source()
        except Exception as error:
            self.on_save_failed(str(error))
            return
        if delay == 0:
            try:
                self.save_temp_path = audio_path.with_name(
                    f".{audio_path.stem}.offset-{time.time_ns()}.tmp{suffix}"
                )
                shutil.copy2(source_path, self.save_temp_path)
                os.replace(self.save_temp_path, audio_path)
                self.save_temp_path = None
                update_media_offset(self.project_folder, "audio_offset_ms", 0)
                self.saved_audio_offset_ms = 0
                if self.timeline:
                    self.timeline.temp_waveform_offset = 0
                    self.timeline.update()
                self.accept()
            except Exception as error:
                self.on_save_failed(str(error))
            return
        self.save_offset_ms = delay
        self.save_temp_path = audio_path.with_name(f"{audio_path.name}.offset.tmp{suffix}")
        if not self.property('embedded_popup'):
            self.save_progress_dialog = AudioConversionProgressDialog(
                "Save Audio Offset",
                "Saving audio offset...",
                self,
            )
        self.save_worker = AudioConversionWorker(
            source_path,
            self.save_temp_path,
            output_format=suffix[1:],
            leading_silence_ms=delay if delay > 0 else 0,
            trim_start_ms=self.source_priming_ms + max(0, -delay),
            parent=self,
            preserve_mp3_delay=self.is_mp3,
        )
        self.save_worker.progress_changed.connect(self.on_save_progress)
        self.save_worker.conversion_ready.connect(self.on_save_ready)
        self.save_worker.conversion_failed.connect(self.on_save_failed)
        self.save_worker.finished.connect(self.save_worker.deleteLater)
        if self.save_progress_dialog:
            show_in_main_window(self.save_progress_dialog)
        self.save_worker.start()

    def on_save_progress(self, value):
        if self.save_progress_dialog:
            self.save_progress_dialog.set_progress(value)
        else:
            self.lbl_status.setText(f"Saving audio offset... {value}%")

    def on_save_ready(self, output_path, result):
        try:
            os.replace(output_path, self.audio_path)
            update_media_offset(
                self.project_folder,
                "audio_offset_ms",
                self.save_offset_ms,
            )
            self.saved_audio_offset_ms = self.save_offset_ms
            if self.timeline:
                self.timeline.temp_waveform_offset = 0
                self.timeline.update()
            if self.save_worker:
                self.save_worker.wait()
            if self.save_progress_dialog:
                self.save_progress_dialog.accept()
            self.save_worker = None
            self.save_temp_path = None
            self.save_offset_ms = None
            self.save_progress_dialog = None
            self.accept()
        except Exception as e:
            self.on_save_failed(str(e))

    def on_save_failed(self, message):
        if self.save_worker:
            self.save_worker.wait()
        if self.save_temp_path:
            try:
                Path(self.save_temp_path).unlink(missing_ok=True)
            except OSError:
                pass
        self.save_worker = None
        self.save_temp_path = None
        self.save_offset_ms = None
        if self.save_progress_dialog:
            self.save_progress_dialog.reject()
        self.save_progress_dialog = None
        self.spin_delay.setEnabled(True)
        self.btn_play.setEnabled(True)
        self.btn_reset.setEnabled(True)
        self.btn_save.setEnabled(True)
        self.btn_cancel.setEnabled(True)
        self.lbl_status.setText(f"Save Error: {message}")

    def audio_source_path(self):
        audio_path = Path(self.audio_path)
        return self.project_folder / "cbm_files" / f"{audio_path.stem}_backup{audio_path.suffix}"

    def ensure_audio_source(self):
        source_path = self.audio_source_path()
        if source_path.exists():
            return source_path
        if self.saved_audio_offset_ms != 0:
            raise RuntimeError("The original audio backup is missing.")
        source_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.audio_path, source_path)
        return source_path

    def release_audio_resources(self):
        self.stop(release=True)
        if self.click_sound:
            self.click_sound.free()
            self.click_sound = None

    def accept(self):
        self.release_audio_resources()
        if self.timeline:
            self.timeline.temp_waveform_offset = 0
            self.timeline.preview_waveform_priming_ms = None
            self.timeline.update()
        host = self.parentWidget()
        if isinstance(host, EmbeddedPopupHost) and not getattr(self, '_embedded_finishing', False):
            host.dismiss_dialog(self, QDialog.DialogCode.Accepted)
        else:
            super().accept()

    def reject(self):
        if self.save_worker and self.save_worker.isRunning():
            return
        self.release_audio_resources()
        if self.timeline:
            self.timeline.temp_waveform_offset = 0
            self.timeline.preview_waveform_priming_ms = None
            self.timeline.update()
        host = self.parentWidget()
        if isinstance(host, EmbeddedPopupHost) and not getattr(self, '_embedded_finishing', False):
            host.dismiss_dialog(self, QDialog.DialogCode.Rejected)
        else:
            super().reject()

    def closeEvent(self, e):
        if self.save_worker and self.save_worker.isRunning():
            e.ignore()
            return
        self.release_audio_resources()
        if self.click_sound:
            self.click_sound.free()
            self.click_sound = None
        if self.timeline:
            self.timeline.temp_waveform_offset = 0
            self.timeline.preview_waveform_priming_ms = None
            self.timeline.update()
        super().closeEvent(e)

class SidebarVisualizerViewport(QWidget):
    def __init__(self, visualizer, parent=None):
        super().__init__(parent)
        self.visualizer = visualizer
        self.display_mode = "Visualizer"
        self.media_path = None
        self.media_pixmap = QPixmap()
        self.movie = None
        self.setObjectName("SidebarVisualizerViewport")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(0)
        visualizer.setParent(self)
        visualizer._clip_viewport = self
        visualizer.show()

    def release_media(self):
        if self.movie is not None:
            self.movie.stop()
            self.movie.setFileName("")
            self.movie.deleteLater()
            self.movie = None
        self.media_pixmap = QPixmap()
        self.media_path = None

    def set_display(self, mode, media_path=None):
        normalized_mode = mode if mode in ("Visualizer", "None", "Image/GIF") else "Visualizer"
        normalized_path = str(media_path) if media_path and Path(media_path).is_file() else None
        if self.display_mode == normalized_mode and self.media_path == normalized_path:
            return
        self.release_media()
        self.display_mode = normalized_mode
        self.visualizer.setVisible(normalized_mode == "Visualizer")
        self.visualizer.update()
        if normalized_mode != "Image/GIF" or normalized_path is None:
            self.repaint()
            return
        self.media_path = normalized_path
        reader = QImageReader(normalized_path)
        reader.setAutoTransform(True)
        if bytes(reader.format()).lower() == b"gif":
            self.movie = QMovie(normalized_path, parent=self)
            self.movie.frameChanged.connect(self.update)
            self.movie.start()
        else:
            self.media_pixmap = QPixmap.fromImage(reader.read())
        self.update()

    def _draw_media(self, painter):
        pixmap = self.movie.currentPixmap() if self.movie is not None else self.media_pixmap
        if pixmap.isNull() or self.width() <= 0 or self.height() <= 0:
            return
        source_size = QSizeF(pixmap.width() / pixmap.devicePixelRatio(), pixmap.height() / pixmap.devicePixelRatio())
        target_size = source_size.scaled(QSizeF(self.size()), Qt.AspectRatioMode.KeepAspectRatio)
        target = QRectF(
            (self.width() - target_size.width()) / 2.0,
            (self.height() - target_size.height()) / 2.0,
            target_size.width(),
            target_size.height(),
        )
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        window = self.window()
        background_value = get_ui_background_brightness(getattr(window, "ui_brightness", 60))
        painter.fillRect(self.rect(), QColor(background_value, background_value, background_value))
        surface_getter = getattr(window, "ensure_ui_background_surface", None)
        window_background = surface_getter() if callable(surface_getter) else None
        if window_background:
            origin = self.mapTo(window, QPoint(0, 0))
            painter.drawPixmap(QPointF(-origin.x(), -origin.y()), window_background)
        if self.display_mode == "Image/GIF":
            self._draw_media(painter)
        painter.end()

    def resizeEvent(self, event):
        self.visualizer.setGeometry(self.rect())
        self.update()
        super().resizeEvent(event)

    def hideEvent(self, event):
        if self.movie is not None:
            self.movie.setPaused(True)
        super().hideEvent(event)

    def showEvent(self, event):
        if self.movie is not None:
            self.movie.setPaused(False)
        super().showEvent(event)

class SidebarVisualizer(QOpenGLWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        surface_format = self.format()
        surface_format.setSamples(0)
        surface_format.setSwapInterval(0)
        self.setFormat(surface_format)
        self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.NoPartialUpdate)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.bands = [0.0] * 31
        self.target_bands = [0.0] * 31
        self.peak_bands = [0.0] * 31
        self.peak_velocities = [0.0] * 31
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(0)
        self.last_anim_time = time.perf_counter()
        self.active = False
        self._background_cache = None
        self._background_cache_signature = None
        self._clip_viewport = None

    def _visible_size(self):
        viewport = self._clip_viewport
        if viewport is not None:
            return viewport.width(), viewport.height()
        return self.width(), self.height()

    def invalidate_background_cache(self):
        self._background_cache = None
        self._background_cache_signature = None
        if self._clip_viewport is not None:
            self._clip_viewport.update()
        self.update()

    def set_active(self, active):
        if active == self.active:
            return
        if active:
            self.last_anim_time = time.perf_counter()
        self.active = active
        if not active:
             self.target_bands = [0.0] * 31
             self.peak_bands = [0.0] * 31

    def reset(self):
        self.set_active(False)
        count = len(self.bands)
        self.bands = [0.0] * count
        self.target_bands = [0.0] * count
        self.peak_bands = [0.0] * count
        self.peak_velocities = [0.0] * count
        self.update()

    def set_visible_based_on_height(self, window_height):
        visibility_target = self._clip_viewport or self
        if window_height < 600:
            if not visibility_target.isHidden():
                visibility_target.hide()
        else:
            if visibility_target.isHidden():
                visibility_target.show()

    def needs_animation(self):
        return (
            self.isVisible()
            and (
                self.active
                or max(self.bands, default=0.0) >= 0.0001
                or max(self.peak_bands, default=0.0) >= 0.0001
            )
        )

    def animate(self):
        current_time = time.perf_counter()
        dt = current_time - self.last_anim_time
        self.last_anim_time = current_time
        dt_factor = dt * 60.0
        f_up = min(1.0, 0.4 * dt_factor)
        f_down = min(1.0, 0.15 * dt_factor)
        count = len(self.bands)
        for i in range(count):
            target = self.target_bands[i] if i < len(self.target_bands) else 0.0
            current = self.bands[i]
            
            if target > current:
                self.bands[i] = current + (target - current) * f_up
            else:
                self.bands[i] = current + (target - current) * f_down
                
            if self.bands[i] >= self.peak_bands[i]:
                self.peak_bands[i] = self.bands[i]
                self.peak_velocities[i] = 0.0
            else:
                self.peak_velocities[i] += 0.001 * dt_factor
                self.peak_bands[i] -= self.peak_velocities[i] * dt_factor
            if self.peak_bands[i] < self.bands[i]:
                self.peak_bands[i] = self.bands[i]
                self.peak_velocities[i] = 0.0

        if not self.active and max(self.bands, default=0.0) < 0.0001 and max(self.peak_bands, default=0.0) < 0.0001:
            self.bands = [0.0] * count
            self.peak_bands = [0.0] * count
            self.peak_velocities = [0.0] * count
        self.update()

    def set_bands(self, bands):
        if len(bands) != len(self.target_bands):
            self.bands = [0.0] * len(bands)
            self.target_bands = [0.0] * len(bands)
            self.peak_bands = [0.0] * len(bands)
            self.peak_velocities = [0.0] * len(bands)
        self.target_bands = bands

    def _visual_rects(self):
        visible_width, visible_height = self._visible_size()
        count = len(self.bands)
        if count == 0 or visible_width <= 0 or visible_height < 20:
            return (), ()
        sf = max(0.1, float(getattr(self.window(), 'global_scale', 1.0)))
        bar_width = visible_width / float(count)
        rect_width = bar_width - 2.0 * sf
        if rect_width <= 0.0:
            return (), ()
        bars = []
        peaks = []
        for index in range(count):
            value = min(1.0, max(0.0, self.bands[index]))
            bar_height = value * value * visible_height
            if bar_height > 0.01:
                bars.append(QRectF(
                    index * bar_width + sf,
                    visible_height - bar_height,
                    rect_width,
                    bar_height,
                ))
            peak_value = min(1.0, max(0.0, self.peak_bands[index]))
            peak_y = visible_height - peak_value * peak_value * visible_height
            if peak_y < visible_height - 2.0 * sf:
                peaks.append(QRectF(
                    index * bar_width + sf,
                    peak_y - 2.0 * sf,
                    rect_width,
                    2.0 * sf,
                ))
        return tuple(bars), tuple(peaks)

    def paintGL(self):
        paint_gl_frame(self, self.draw_visualizer)

    def draw_visualizer(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        window = self.window()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        visible_width, visible_height = self._visible_size()
        origin = self.mapTo(window, QPoint(0, 0))
        surface_getter = getattr(window, "ensure_ui_background_surface", None)
        window_background = surface_getter() if callable(surface_getter) else None
        background_key = window_background.cacheKey() if window_background else 0
        background_signature = (
            max(1, int(math.ceil(self.width() * dpr))),
            max(1, int(math.ceil(self.height() * dpr))),
            round(dpr, 3),
            origin.x(),
            origin.y(),
            background_key,
        )
        if not window_background:
            self._background_cache = None
            self._background_cache_signature = None
        elif self._background_cache_signature != background_signature:
            self._background_cache_signature = background_signature
            background_cache = QPixmap(background_signature[0], background_signature[1])
            background_cache.setDevicePixelRatio(dpr)
            background_value = get_ui_background_brightness(getattr(window, "ui_brightness", 60))
            background_cache.fill(QColor(background_value, background_value, background_value))
            if window_background:
                background_painter = QPainter(background_cache)
                background_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                background_painter.drawPixmap(
                    QPointF(-origin.x(), -origin.y()),
                    window_background,
                )
                background_painter.end()
            self._background_cache = background_cache

        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        if self._background_cache is not None:
            p.drawPixmap(QPointF(), self._background_cache)
        else:
            value = get_ui_background_brightness(getattr(window, "ui_brightness", 60))
            p.fillRect(self.rect(), QColor(value, value, value))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setPen(Qt.PenStyle.NoPen)
        base_col = QColor(ACCENT_COLOR)
        p.setBrush(base_col)
        bar_rects, peak_rects = self._visual_rects()
        if bar_rects:
            p.drawRects(bar_rects)
        if peak_rects:
            p.drawRects(peak_rects)

class UpdateChecker(QThread):
    checked = pyqtSignal(str, str)
    failed = pyqtSignal(str, str)

    def __init__(self, channel="Stable", parent=None):
        super().__init__(parent)
        self.channel = "Preview" if str(channel).casefold() == "preview" else "Stable"

    def run(self):
        try:
            url = "https://api.github.com/repos/Splash02/CBM-Editor/tags?per_page=100"
            req = urllib.request.Request(url, headers={'User-Agent': 'CBM-Editor'})
            with open_url(req, timeout=3) as response:
                tags = json.loads(response.read().decode())
            tag_names = [tag.get("name", "") for tag in tags if isinstance(tag, dict)]
            installed_channel = "Preview" if PREVIEW_VERSION else "Stable"
            application_path = get_application_executable_path()
            installed_tag = release_tag_from_filename(application_path.name if application_path else "") or VERSION_NUMBER
            update = select_available_update(
                tag_names,
                self.channel,
                installed_tag,
                installed_channel,
            )
            self.checked.emit(update.tag if update is not None else "", self.channel)
        except Exception as error:
            self.failed.emit(str(error), self.channel)

class ReleaseChangelogWorker(QThread):
    loaded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, version, parent=None):
        super().__init__(parent)
        self.version = str(version)

    def run(self):
        try:
            tag = urllib.parse.quote(self.version, safe="")
            url = f"https://api.github.com/repos/Splash02/CBM-Editor/releases/tags/{tag}"
            request = urllib.request.Request(url, headers={"User-Agent": "CBM-Editor", "Accept": "application/vnd.github+json"})
            with open_url(request, timeout=10) as response:
                release = json.loads(response.read().decode("utf-8"))
            self.loaded.emit(str(release.get("body") or "No changelog was provided for this release."))
        except Exception as error:
            self.failed.emit(str(error))

class UpdateDownloadWorker(QThread):
    progress = pyqtSignal(int)
    downloaded = pyqtSignal(str)
    failed = pyqtSignal(str)
    blocked = pyqtSignal(str)

    def __init__(self, tag, asset_name, destination, parent=None):
        super().__init__(parent)
        self.tag = str(tag)
        self.asset_name = str(asset_name)
        self.destination = Path(destination)
        self.download_size = 0
        self.download_sha256 = ""

    def _download_asset(self, asset_name, destination):
        safe_tag = urllib.parse.quote(self.tag, safe="")
        safe_asset = urllib.parse.quote(asset_name, safe="")
        url = f"https://github.com/Splash02/CBM-Editor/releases/download/{safe_tag}/{safe_asset}"
        request = urllib.request.Request(url, headers={"User-Agent": "CBM-Editor"})
        digest = hashlib.sha256()
        with open_url(request, timeout=30) as response, destination.open("xb") as output:
            content_type = str(response.headers.get("Content-Type", "")).lower()
            if "text/html" in content_type:
                raise RuntimeError("GitHub did not return an application file.")
            total = int(response.headers.get("Content-Length", 0) or 0)
            received = 0
            while True:
                if self.isInterruptionRequested():
                    raise InterruptedError()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                if total > 0:
                    self.progress.emit(min(98, int(received * 98 / total)))
            output.flush()
            os.fsync(output.fileno())
        if total > 0 and received != total:
            raise RuntimeError("The update download was incomplete.")
        return received, digest.hexdigest()

    def _cleanup_downloads(self, archive_path):
        for path in (self.destination, archive_path):
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass

    def run(self):
        archive_path = self.destination.with_name(f"{self.destination.name}.archive")
        try:
            self.destination.parent.mkdir(parents=True, exist_ok=True)
            junction_check = getattr(self.destination.parent, "is_junction", None)
            if self.destination.parent.is_symlink() or (junction_check and junction_check()):
                raise RuntimeError("The update staging folder redirects to another location.")
            for path in (self.destination, archive_path):
                if path.exists() or path.is_symlink():
                    if path.is_dir() and not path.is_symlink():
                        raise RuntimeError("The update download path is invalid.")
                    path.unlink()

            windows_archive = sys.platform.startswith("win") and self.asset_name.casefold().endswith(".zip")
            linux_archive = sys.platform.startswith("linux") and self.asset_name.endswith(".AppImage.tar.gz")
            selected_asset = self.asset_name
            version_name = self.tag if self.tag.casefold().startswith("v") else f"v{self.tag}"
            if windows_archive:
                self._download_asset(selected_asset, archive_path)
                expected_name = f"CBM_Editor_{version_name}.exe"
                received, digest = extract_windows_executable_archive(
                    archive_path,
                    self.destination,
                    expected_name,
                    self.isInterruptionRequested,
                )
                archive_path.unlink(missing_ok=True)
                self.progress.emit(99)
            elif linux_archive:
                try:
                    self._download_asset(selected_asset, archive_path)
                except urllib.error.HTTPError as error:
                    archive_path.unlink(missing_ok=True)
                    if error.code != 404:
                        raise
                    selected_asset = self.asset_name[:-len(".tar.gz")]
                    received, digest = self._download_asset(selected_asset, self.destination)
                else:
                    expected_name = f"CBM_Editor_{version_name}.AppImage"
                    received, digest = extract_linux_appimage_archive(
                        archive_path,
                        self.destination,
                        expected_name,
                        self.isInterruptionRequested,
                    )
                    archive_path.unlink(missing_ok=True)
                    self.progress.emit(99)
            else:
                received, digest = self._download_asset(selected_asset, self.destination)

            if not self.destination.is_file():
                raise FileNotFoundError("Security software removed the downloaded update file.")

            if self.destination.stat().st_size < 1024 * 1024:
                raise RuntimeError("The downloaded application file is unexpectedly small.")
            with open(self.destination, "rb") as downloaded_file:
                header = downloaded_file.read(4)
            if sys.platform.startswith("win") and not header.startswith(b"MZ"):
                raise RuntimeError("The downloaded Windows file is not a valid executable.")
            if sys.platform.startswith("linux") and header != b"\x7fELF":
                raise RuntimeError("The downloaded Linux file is not a valid executable.")
            self.download_size = received
            self.download_sha256 = digest
            self.progress.emit(100)
            self.downloaded.emit(str(self.destination))
        except InterruptedError:
            self._cleanup_downloads(archive_path)
        except Exception as error:
            self._cleanup_downloads(archive_path)
            winerror = getattr(error, "winerror", None)
            blocked = isinstance(error, (FileNotFoundError, PermissionError)) or winerror in (5, 225, 226)
            if blocked:
                self.blocked.emit("The update file was removed or blocked by the operating system.")
            else:
                self.failed.emit(str(error))

class BackgroundDownloadWorker(QThread):
    progress = pyqtSignal(int)
    downloaded = pyqtSignal(list)
    failed = pyqtSignal(str)

    TREE_URL = "https://api.github.com/repos/Splash02/CBM-Editor/git/trees/{branch}?recursive=1"
    RAW_URL = "https://raw.githubusercontent.com/Splash02/CBM-Editor/{branch}/{path}"
    ALLOWED_BRANCHES = {"dev", "main"}
    ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg"}
    MAX_MANIFEST_SIZE = 8 * 1024 * 1024
    MAX_FILE_SIZE = 64 * 1024 * 1024
    MAX_TOTAL_SIZE = 256 * 1024 * 1024

    def __init__(self, destination, branch, parent=None):
        super().__init__(parent)
        self.destination = Path(destination)
        self.branch = str(branch).strip().casefold()
        if self.branch not in self.ALLOWED_BRANCHES:
            raise ValueError("Unsupported background source branch.")

    @staticmethod
    def _is_redirecting_directory(path):
        junction_check = getattr(path, "is_junction", None)
        return path.is_symlink() or bool(junction_check and junction_check())

    @classmethod
    def _validate_download_url(cls, value):
        url = str(value or "").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
            raise RuntimeError("GitHub returned an invalid background download URL.")
        if not parsed.path.casefold().startswith("/splash02/cbm-editor/"):
            raise RuntimeError("GitHub returned a background URL from an unexpected repository.")
        return urllib.parse.quote(url, safe=":/?=&%")

    def _load_manifest(self):
        tree_url = self.TREE_URL.format(branch=urllib.parse.quote(self.branch, safe=""))
        request = urllib.request.Request(
            tree_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "CBM-Editor",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with open_url(request, timeout=15) as response:
            payload = response.read(self.MAX_MANIFEST_SIZE + 1)
        if len(payload) > self.MAX_MANIFEST_SIZE:
            raise RuntimeError("The GitHub background list is unexpectedly large.")
        data = json.loads(payload.decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
            raise RuntimeError("GitHub did not return a repository file list.")
        if data.get("truncated"):
            raise RuntimeError("The GitHub repository file list is incomplete.")
        tree = data["tree"]
        background_folders = []
        for item in tree:
            if not isinstance(item, dict) or item.get("type") != "tree":
                continue
            path = str(item.get("path") or "")
            parts = path.split("/")
            if len(parts) >= 2 and [part.casefold() for part in parts[-2:]] == ["sounds", "backgrounds"]:
                background_folders.append(path)
        if not background_folders:
            raise RuntimeError(f"No sounds/backgrounds folder was found on the {self.branch} branch.")
        if len(background_folders) > 1:
            raise RuntimeError(f"Multiple sounds/backgrounds folders were found on the {self.branch} branch.")
        folder_prefix = f"{background_folders[0]}/"
        files = []
        names = set()
        total_size = 0
        for item in tree:
            if not isinstance(item, dict) or item.get("type") != "blob":
                continue
            path = str(item.get("path") or "")
            if not path.startswith(folder_prefix):
                continue
            name = path[len(folder_prefix):]
            if "/" in name:
                continue
            suffix = Path(name).suffix.casefold()
            if suffix not in self.ALLOWED_SUFFIXES:
                continue
            if not name or Path(name).name != name or name in {".", ".."}:
                raise RuntimeError("GitHub returned an invalid background filename.")
            folded_name = name.casefold()
            if folded_name in names:
                raise RuntimeError("GitHub returned duplicate background filenames.")
            names.add(folded_name)
            try:
                size = int(item.get("size"))
            except (TypeError, ValueError):
                raise RuntimeError(f"GitHub returned an invalid size for {name}.")
            if size <= 0 or size > self.MAX_FILE_SIZE:
                raise RuntimeError(f"The background {name} has an invalid size.")
            total_size += size
            if total_size > self.MAX_TOTAL_SIZE:
                raise RuntimeError("The GitHub background pack is unexpectedly large.")
            sha = str(item.get("sha") or "").casefold()
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                raise RuntimeError(f"GitHub returned an invalid checksum for {name}.")
            files.append({
                "name": name,
                "size": size,
                "sha": sha,
                "url": self._validate_download_url(self.RAW_URL.format(
                    branch=urllib.parse.quote(self.branch, safe=""),
                    path=urllib.parse.quote(path, safe="/"),
                )),
            })
        if not files:
            raise RuntimeError("No background images were found on GitHub.")
        files.sort(key=lambda item: item["name"].casefold())
        return files, total_size

    @staticmethod
    def _validate_image_signature(path, suffix):
        with path.open("rb") as handle:
            header = handle.read(8)
        if suffix == ".png" and header != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError(f"{path.name} is not a valid PNG image.")
        if suffix in {".jpg", ".jpeg"} and not header.startswith(b"\xff\xd8\xff"):
            raise RuntimeError(f"{path.name} is not a valid JPEG image.")

    def _download_file(self, item, path, completed_size, total_size):
        request = urllib.request.Request(item["url"], headers={"User-Agent": "CBM-Editor"})
        digest = hashlib.sha1()
        digest.update(f"blob {item['size']}\0".encode("ascii"))
        received = 0
        with open_url(request, timeout=30) as response, path.open("xb") as output:
            content_type = str(response.headers.get("Content-Type", "")).casefold()
            if "text/html" in content_type or "application/json" in content_type:
                raise RuntimeError(f"GitHub did not return the image {item['name']}.")
            while True:
                if self.isInterruptionRequested():
                    raise InterruptedError()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                if received > item["size"]:
                    raise RuntimeError(f"The download for {item['name']} is larger than expected.")
                self.progress.emit(min(99, int((completed_size + received) * 100 / total_size)))
            output.flush()
            os.fsync(output.fileno())
        if received != item["size"]:
            raise RuntimeError(f"The download for {item['name']} is incomplete.")
        if digest.hexdigest().casefold() != item["sha"]:
            raise RuntimeError(f"The checksum for {item['name']} does not match GitHub.")
        self._validate_image_signature(path, Path(item["name"]).suffix.casefold())

    def run(self):
        temporary = None
        try:
            files, total_size = self._load_manifest()
            self.destination.mkdir(parents=True, exist_ok=True)
            if not self.destination.is_dir() or self._is_redirecting_directory(self.destination):
                raise RuntimeError("The backgrounds folder is not a regular directory.")
            temporary = self.destination / f".cbm-backgrounds-{uuid.uuid4().hex}"
            temporary.mkdir()
            completed_size = 0
            for item in files:
                if self.isInterruptionRequested():
                    raise InterruptedError()
                target = temporary / item["name"]
                self._download_file(item, target, completed_size, total_size)
                completed_size += item["size"]
            for item in files:
                os.replace(temporary / item["name"], self.destination / item["name"])
            self.progress.emit(100)
            self.downloaded.emit([item["name"] for item in files])
        except InterruptedError:
            pass
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)

class DiscordRPCWorker(QThread):
    connected = pyqtSignal()

    def __init__(self, client_id, parent=None):
        super().__init__(parent)
        self.client_id = client_id
        self.condition = threading.Condition()
        self.pending = None
        self.has_pending = False
        self.running = True

    def set_presence(self, payload):
        with self.condition:
            self.pending = payload
            self.has_pending = True
            self.condition.notify()

    def stop(self):
        with self.condition:
            self.running = False
            self.condition.notify()
        self.wait(3000)

    def run(self):
        rpc = None
        try:
            from pypresence import Presence
            rpc = Presence(self.client_id)
            rpc.connect()
            self.connected.emit()
            while True:
                with self.condition:
                    while self.running and not self.has_pending:
                        self.condition.wait()
                    if not self.running:
                        break
                    payload = self.pending
                    self.pending = None
                    self.has_pending = False
                try:
                    if payload is None:
                        rpc.clear()
                    else:
                        rpc.update(**payload)
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            if rpc:
                try:
                    rpc.close()
                except Exception:
                    pass

class VisualizerWorker(QThread):
    result_ready = pyqtSignal(object, list, float)

    def __init__(self):
        super().__init__()
        self.pending_stream = None
        self.pending_include_rms = True
        self.running = True
        self.wait_cond = QWaitCondition()
        self.mutex = QMutex()
        self.vis_auto_gain = 1.0
        self._band_cache_key = None
        self._band_indices = None
        self._band_boosts = np.geomspace(1.0, 8.0, 31)

    def request_analysis(self, stream, include_rms=True):
        self.mutex.lock()
        self.pending_stream = stream
        self.pending_include_rms = bool(include_rms)
        self.wait_cond.wakeAll()
        self.mutex.unlock()

    def stop(self):
        self.mutex.lock()
        self.running = False
        self.pending_stream = None
        self.wait_cond.wakeAll()
        self.mutex.unlock()
        self.wait()

    def run(self):
        while True:
            self.mutex.lock()
            while self.running and self.pending_stream is None:
                self.wait_cond.wait(self.mutex)
            
            if not self.running:
                self.mutex.unlock()
                break
                
            stream = self.pending_stream
            include_rms = self.pending_include_rms
            self.pending_stream = None
            self.mutex.unlock()
            
            if stream is None: continue

            try:
                snapshot = stream.get_visualizer_snapshot(include_rms=include_rms)
                if snapshot is None:
                    continue
                fft_data, rate, rms = snapshot
                fft_arr = np.frombuffer(fft_data, dtype=np.float32)
                if len(fft_arr) > 10:
                    band_count = 31
                    min_freq = 40
                    max_freq = min(15000.0, rate / 2.0 * 0.95)

                    cache_key = (len(fft_arr), rate)
                    if self._band_cache_key != cache_key:
                        freqs = np.geomspace(min_freq, max_freq, band_count)
                        indices = np.rint(freqs * 2048.0 / rate).astype(np.int64)
                        for i in range(1, band_count):
                            if indices[i] <= indices[i - 1]:
                                indices[i] = indices[i - 1] + 1
                        self._band_cache_key = cache_key
                        self._band_indices = indices

                    mags = np.zeros(band_count, dtype=np.float64)
                    valid = self._band_indices < len(fft_arr)
                    mags[valid] = fft_arr[self._band_indices[valid]]
                    vis_bands = np.log10(1.0 + mags * self._band_boosts * 1200.0) * 1.2
                    current_max = max(0.01, float(vis_bands.max()))
                        
                    if current_max > self.vis_auto_gain:
                        self.vis_auto_gain = self.vis_auto_gain * 0.9 + current_max * 0.1
                    else:
                        self.vis_auto_gain = self.vis_auto_gain * 0.99 + current_max * 0.01
                        
                    if self.vis_auto_gain < 0.1: self.vis_auto_gain = 0.1
                    
                    norm_bands = vis_bands / self.vis_auto_gain
                    norm_bands /= 1.0 + norm_bands * 0.1
                    np.minimum(norm_bands, 1.0, out=norm_bands)
                    self.result_ready.emit(stream, norm_bands.tolist(), rms)
            except Exception as e:
                pass

class EmbeddedPopupHost(QWidget):
    closed = pyqtSignal()

    def __init__(self, parent, shade=True, return_focus=None):
        super().__init__(parent)
        self.shade = shade
        self._return_focus = weakref.ref(return_focus) if return_focus is not None else None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._dialogs = []
        self._shade_opacity = 0.0
        self._closing = False
        self._shade_animation = QVariantAnimation(self)
        self._shade_animation.valueChanged.connect(self.update_shade)
        self._shade_animation.finished.connect(self.finish_shade)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.hide()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        if self.shade:
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(0, 0, 0, int(round(155 * self._shade_opacity))))

    def update_shade(self, value):
        self._shade_opacity = float(value)
        self.update()

    def animate_shade(self, target):
        self._shade_animation.stop()
        self._shade_animation.setDuration(150)
        self._shade_animation.setStartValue(self._shade_opacity)
        self._shade_animation.setEndValue(target if self.shade else 0.0)
        self._shade_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._shade_animation.start()

    def finish_shade(self):
        if self._closing and not self._dialogs:
            self.hide()
            self.parentWidget().removeEventFilter(self)
            focus_target = self._return_focus() if self._return_focus is not None else None
            if focus_target is not None:
                try:
                    if focus_target.isVisible() and focus_target.isEnabled():
                        focus_target.setFocus(Qt.FocusReason.OtherFocusReason)
                except RuntimeError:
                    pass
            self.closed.emit()
            self.deleteLater()

    def resizeEvent(self, event):
        for dialog, _ in self._dialogs:
            self.position_dialog(dialog)
        super().resizeEvent(event)

    def position_dialog(self, dialog):
        if hasattr(dialog, 'fit_to_host'):
            dialog.fit_to_host()
        dialog.move((self.width() - dialog.width()) // 2, (self.height() - dialog.height()) // 2)

    def prepare_dialog_animation(self, dialog):
        effect = getattr(dialog, '_embedded_opacity_effect', None)
        if effect is None:
            effect = QGraphicsOpacityEffect(dialog)
            dialog.setGraphicsEffect(effect)
            dialog._embedded_opacity_effect = effect
        effect.setEnabled(True)
        effect.setOpacity(0.0)
        self.position_dialog(dialog)
        dialog.move(dialog.pos() + QPoint(0, max(6, int(round(12 * widget_global_scale(self))))))
        dialog._embedded_closing = False

    def animate_dialog(self, dialog, opening, result=None):
        if not self._dialogs or self._dialogs[-1][0] is not dialog or opening and getattr(dialog, '_embedded_closing', False):
            return
        previous = getattr(dialog, '_embedded_animation', None)
        if previous is not None:
            previous.stop()
            previous.deleteLater()
        effect = dialog._embedded_opacity_effect
        effect.setEnabled(True)
        animation = QParallelAnimationGroup(dialog)
        position_animation = QPropertyAnimation(dialog, b'pos', animation)
        opacity_animation = QPropertyAnimation(effect, b'opacity', animation)
        animation.addAnimation(position_animation)
        animation.addAnimation(opacity_animation)
        duration = 190 if opening else 140
        position_animation.setDuration(duration)
        position_animation.setStartValue(dialog.pos())
        if opening:
            target = QPoint((self.width() - dialog.width()) // 2, (self.height() - dialog.height()) // 2)
        else:
            target = dialog.pos() + QPoint(0, -max(5, int(round(8 * widget_global_scale(self)))))
        position_animation.setEndValue(target)
        position_animation.setEasingCurve(QEasingCurve.Type.OutCubic if opening else QEasingCurve.Type.InCubic)
        opacity_animation.setDuration(duration)
        opacity_animation.setStartValue(effect.opacity())
        opacity_animation.setEndValue(1.0 if opening else 0.0)
        opacity_animation.setEasingCurve(QEasingCurve.Type.OutCubic if opening else QEasingCurve.Type.InCubic)
        animation.finished.connect(lambda current=dialog, is_opening=opening, code=result: self.finish_dialog_animation(current, is_opening, code))
        dialog._embedded_animation = animation
        animation.start()

    def finish_dialog_animation(self, dialog, opening, result):
        if opening:
            dialog._embedded_opacity_effect.setOpacity(1.0)
            dialog._embedded_opacity_effect.setEnabled(False)
        else:
            dialog._embedded_finishing = True
            dialog.done(result.value if isinstance(result, QDialog.DialogCode) else result)

    def dismiss_dialog(self, dialog, result):
        if not self._dialogs or self._dialogs[-1][0] is not dialog or getattr(dialog, '_embedded_closing', False):
            return
        dialog._embedded_closing = True
        self.animate_dialog(dialog, False, result)

    def present(self, dialog, on_finished=None):
        first_dialog = not self._dialogs
        self._closing = False
        if self._dialogs:
            previous = self._dialogs[-1][0]
            previous_animation = getattr(previous, '_embedded_animation', None)
            if previous_animation is not None:
                previous_animation.stop()
            previous.hide()
        dialog.setParent(self, Qt.WindowType.Widget)
        if not dialog.objectName():
            dialog.setObjectName('EmbeddedPopup')
            dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        dialog.setProperty('embedded_popup', True)
        dialog.setModal(False)
        dialog.ensurePolished()
        dialog.adjustSize()
        self._dialogs.append((dialog, on_finished))
        dialog.finished.connect(lambda result, current=dialog: self.finish_dialog(current, result))
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.prepare_dialog_animation(dialog)
        dialog.show()
        dialog.raise_()
        dialog.setFocus()
        if first_dialog:
            QTimer.singleShot(0, lambda: self.animate_shade(1.0) if self._dialogs and not self._closing else None)
        QTimer.singleShot(0, lambda current=dialog: self.animate_dialog(current, True))

    def finish_dialog(self, dialog, result):
        if not self._dialogs or self._dialogs[-1][0] is not dialog:
            return
        _, callback = self._dialogs.pop()
        animation = getattr(dialog, '_embedded_animation', None)
        if animation is not None:
            animation.stop()
        for combo in dialog.findChildren(QComboBox):
            popup = getattr(combo, '_popup', None)
            if popup is not None:
                popup.hide()
                popup.setParent(combo, Qt.WindowType.Widget)
        dialog.hide()
        dialog.deleteLater()
        if self._dialogs:
            previous = self._dialogs[-1][0]
            self.prepare_dialog_animation(previous)
            previous.show()
            previous.setFocus()
            QTimer.singleShot(0, lambda current=previous: self.animate_dialog(current, True))
        else:
            self._closing = True
            if self.shade:
                self.animate_shade(0.0)
            else:
                self.finish_shade()
        if callback is not None:
            callback(result)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._dialogs:
            self._dialogs[-1][0].reject()
        else:
            event.accept()

class EmbeddedPopupDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('EmbeddedPopup')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        window = parent.window() if parent is not None else self.window()
        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, getattr(window, 'global_scale', 1.0), getattr(window, 'ui_brightness', 60)))

    def paintEvent(self, event):
        window = self.window()
        paint_embedded_flyout(self, getattr(window, 'ui_brightness', 60), getattr(window, 'global_scale', 1.0))

    def accept(self):
        host = self.parentWidget()
        if isinstance(host, EmbeddedPopupHost) and not getattr(self, '_embedded_finishing', False):
            host.dismiss_dialog(self, QDialog.DialogCode.Accepted)
        else:
            super().accept()

    def reject(self):
        host = self.parentWidget()
        if isinstance(host, EmbeddedPopupHost) and not getattr(self, '_embedded_finishing', False):
            host.dismiss_dialog(self, QDialog.DialogCode.Rejected)
        else:
            super().reject()

    def configure_layout(self, layout):
        configure_popup_layout(layout)

    def title_label(self, title, font_size=14):
        label = QLabel(title)
        label.setIndent(0)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        label.setContentsMargins(0, 0, 0, 0)
        label.setStyleSheet(scale_stylesheet_dimensions(f'font-size: {font_size}pt; font-weight: 600; padding: 0px; margin: 0px; border: none;', widget_global_scale(self)))
        return label

class EmbeddedNoticeDialog(EmbeddedPopupDialog):
    def __init__(self, title, message, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        layout.addWidget(self.title_label(title))
        label = QLabel(message)
        label.setWordWrap(True)
        layout.addWidget(label)
        button = HoverButton('OK')
        button.clicked.connect(self.accept)
        layout.addWidget(button)
        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.ensurePolished()
        self.setFixedWidth(max(180, int(round(380 * scale))))
        self.setFixedHeight(self.sizeHint().height())

class ProjectExportProgressDialog(EmbeddedPopupDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.worker = None
        self.complete = False
        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        self.title = self.title_label("Export Project")
        layout.addWidget(self.title)
        self.message = QLabel("Saving beatmaps…")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        layout.addWidget(self.progress)
        self.button = HoverButton("Cancel")
        self.button.setEnabled(False)
        self.button.clicked.connect(self.reject)
        layout.addWidget(self.button)
        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.setFixedWidth(max(180, int(round(380 * scale))))

    def start_export(self, worker):
        self.worker = worker
        self.message.setText("Creating ZIP archive…")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.button.setEnabled(True)

    def set_progress(self, value):
        self.progress.setValue(value)

    def show_result(self, title, message):
        self.worker = None
        self.complete = True
        self.title.setText(title)
        self.message.setText(message)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progress.hide()
        self.button.setText("OK")
        self.button.setEnabled(True)
        self.adjustSize()
        self.parentWidget().position_dialog(self)
        self.button.setFocus()

    def reject(self):
        if self.complete:
            super().reject()
        elif self.worker is not None and self.button.isEnabled():
            self.worker.requestInterruption()
            self.button.setEnabled(False)
            self.message.setText("Cancelling export…")

class ReleaseChangelogDialog(EmbeddedPopupDialog):
    def __init__(self, version, parent=None):
        super().__init__(parent)
        version_text = str(version).lstrip("vV")
        parsed_version = parse_release_tag(version_text)
        if parsed_version is not None:
            version_text = f"{parsed_version.base} Preview {parsed_version.preview}" if parsed_version.preview is not None else str(parsed_version.base)
        self.setWindowTitle(f"Version {version_text}")
        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        self.heading = self.title_label(self.windowTitle(), font_size=18)
        layout.addWidget(self.heading)
        self.content = QTextBrowser(self)
        self.content.setOpenExternalLinks(True)
        self.content.setMarkdown("Loading changelog...")
        self.content.setStyleSheet("QTextBrowser { border: none; border-radius: 6px; padding: 8px; }")
        content_font = QFont(self.content.font())
        content_font.setPointSizeF(max(14.0, 15.0 * widget_global_scale(self)))
        self.content.setFont(content_font)
        self.content.document().setDefaultFont(content_font)
        layout.addWidget(self.content, 1)
        close_button = HoverButton("Close")
        close_button.clicked.connect(self.reject)
        layout.addWidget(close_button)
        apply_layout_scale(self, widget_global_scale(self))
        self.fit_to_host()

    def fit_to_host(self):
        host = self.parentWidget()
        if host is None:
            return
        scale = widget_global_scale(self)
        self.setFixedSize(
            min(int(round(700 * scale)), max(250, host.width() - 48)),
            min(int(round(520 * scale)), max(220, host.height() - 48)),
        )

    def show_content(self, markdown):
        body = markdown.lstrip("\ufeff \t\r\n")
        title_match = re.search(
            r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?[ \t]*(Version[ \t]+\d[^\r\n*]*)(?:\*\*)?[ \t]*(?:\r?\n|$)",
            body[:500],
        )
        if title_match:
            title = title_match.group(1).strip()
            if title:
                self.setWindowTitle(title)
                self.heading.setText(title)
                body = body[title_match.end():].lstrip("\r\n")
        body_lines = body.splitlines()
        changes_index = next((index for index, line in enumerate(body_lines) if re.sub(r"[^\w]", "", re.sub(r"<[^>]+>", "", line)).casefold() == "changes"), None)
        full_changelog_pattern = r"(?im)^[ \t]*(?:\*\*)?Full Changelog(?:\*\*)?:[^\r\n]*"
        comparison_pattern = r"https?://github\.com/Splash02/CBM-Editor/compare/[^\s)\]>\"']+"

        def comparison_url(text):
            urls = re.findall(comparison_pattern, text, re.IGNORECASE)
            return urls[-1].rstrip('.,') if urls else None

        if changes_index is not None:
            remainder = "\n".join(body_lines[changes_index + 1:])
            full_match = re.search(full_changelog_pattern, remainder)
            changes = remainder[:full_match.start()] if full_match else remainder
            trailing = remainder[full_match.end():] if full_match else ""
            item_indent = max(1, int(round(8 * widget_global_scale(self))))
            detail_indent = max(1, int(round(20 * widget_global_scale(self))))
            parts = ['<h3 style="margin:0 0 10px 0;">Changes</h3>']
            for raw_item in changes.splitlines():
                item = re.sub(r"^(?:[-*•][ \t]*)+", "", raw_item.strip()).strip()
                if item:
                    parts.append(f'<p style="margin:0 0 3px {item_indent}px;">&#8226;&nbsp;{html.escape(item)}</p>')
            if full_match:
                url = comparison_url(full_match.group(0))
                if url:
                    url = html.escape(url, quote=True)
                    parts.append(f'<p style="margin:10px 0 0 {detail_indent}px;"><b>Full Changelog:</b> <a href="{url}">Open comparison on GitHub</a></p>')
                else:
                    parts.append(f'<p style="margin:10px 0 0 {detail_indent}px;">{html.escape(full_match.group(0))}</p>')
            if trailing.strip():
                parts.append(f'<p style="margin:10px 0 0 {detail_indent}px;">{html.escape(trailing.strip())}</p>')
            self.content.setHtml("".join(parts))
        else:
            lines = []
            for line in body.splitlines():
                stripped = line.strip()
                if re.fullmatch(r"#{1,6}[ \t]+-Changes-", stripped, re.IGNORECASE):
                    lines.append("### Changes")
                    continue
                item_match = re.match(r"-([^\s-].*)", stripped)
                lines.append(f"- {item_match.group(1)}" if item_match else line)
            body = "\n".join(lines)

            def format_full_changelog(match):
                url = comparison_url(match.group(0))
                return f"**Full Changelog:** [Open comparison on GitHub]({url})" if url else match.group(0)

            body = re.sub(full_changelog_pattern, format_full_changelog, body)
            self.content.setMarkdown(body)
        self.content.verticalScrollBar().setValue(0)

class BackupRestoreConfirmationDialog(EmbeddedPopupDialog):
    def __init__(self, difficulty, backup_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Restore From Backup")

        year, month, day, hour, minute, second = get_beatmap_backup_timestamp_parts(backup_path)
        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        layout.addWidget(self.title_label('Restore From Backup'))
        self.lbl_message = QLabel(
            f"This will overwrite the current {difficulty} beatmap with the state from the "
            f"{day}.{month}.{year} at {hour}:{minute}:{second}"
        )
        self.lbl_message.setWordWrap(True)
        self.lbl_message.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.lbl_message)

        self.button_layout = QHBoxLayout()
        self.button_layout.setContentsMargins(0, 0, 0, 0)
        self.btn_yes = HoverButton("Yes")
        self.btn_yes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_yes.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_yes.clicked.connect(self.accept)
        self.btn_no = HoverButton("No")
        self.btn_no.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_no.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_no.clicked.connect(self.reject)
        self.button_layout.addWidget(self.btn_yes, 1)
        self.button_layout.addWidget(self.btn_no, 1)
        layout.addLayout(self.button_layout)

        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.ensurePolished()
        self.setFixedWidth(max(190, int(round(380 * scale))))
        self.setFixedHeight(self.sizeHint().height())

class BackupRestoreSuccessDialog(EmbeddedPopupDialog):
    def __init__(self, difficulty, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Backup Applied")

        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        layout.addWidget(self.title_label('Backup Applied'))
        self.lbl_message = QLabel(f"The {difficulty} beatmap was restored successfully.")
        self.lbl_message.setWordWrap(True)
        self.lbl_message.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.lbl_message)

        self.btn_ok = HoverButton("OK")
        self.btn_ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ok.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_ok.clicked.connect(self.accept)
        layout.addWidget(self.btn_ok)

        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.ensurePolished()
        self.setFixedWidth(max(180, int(round(360 * scale))))
        self.setFixedHeight(self.sizeHint().height())

class BackupWindow(EmbeddedPopupDialog):
    def __init__(self, editor, parent=None):
        super().__init__(parent or editor)
        self.editor = editor
        self.setWindowTitle("Restore From Backup")

        layout = QVBoxLayout(self)
        self.configure_layout(layout)
        layout.addWidget(self.title_label('Restore From Backup'))

        layout.addWidget(QLabel("Difficulty"))
        self.combo_difficulty = QComboBox()
        self.combo_difficulty.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_difficulty.currentTextChanged.connect(self.refresh_backups)
        layout.addWidget(self.combo_difficulty)

        layout.addWidget(QLabel("Backup"))
        self.combo_backup = QComboBox()
        self.combo_backup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_backup.currentIndexChanged.connect(self.update_apply_state)
        layout.addWidget(self.combo_backup)

        button_layout = QHBoxLayout()
        self.btn_apply = HoverButton("Apply")
        self.btn_apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_apply.clicked.connect(self.apply_backup)
        button_layout.addWidget(self.btn_apply)
        self.btn_close = HoverButton("Close")
        self.btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_close.clicked.connect(self.reject)
        button_layout.addWidget(self.btn_close)
        layout.addLayout(button_layout)

        self.refresh_difficulties()
        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.ensurePolished()
        self.setFixedWidth(max(210, int(round(420 * scale))))
        self.setFixedHeight(self.sizeHint().height())

    def showEvent(self, event):
        if not getattr(self, '_shadows_applied', False):
            apply_shadows_to_container(self)
            self._shadows_applied = True
        super().showEvent(event)

    def refresh_difficulties(self):
        selected = self.combo_difficulty.currentText()
        current_difficulty = getattr(getattr(self.editor, 'current_chart', None), 'difficulty_key', "")
        self.combo_difficulty.blockSignals(True)
        self.combo_difficulty.clear()
        for difficulty in DIFFICULTIES:
            chart = self.editor.beatmaps.get(difficulty)
            if chart and chart.created:
                self.combo_difficulty.addItem(difficulty)
        target = selected or current_difficulty
        index = self.combo_difficulty.findText(target)
        if index >= 0:
            self.combo_difficulty.setCurrentIndex(index)
        self.combo_difficulty.blockSignals(False)
        self.refresh_backups(self.combo_difficulty.currentText())

    def refresh_backups(self, difficulty):
        self.combo_backup.blockSignals(True)
        self.combo_backup.clear()
        project_folder = getattr(self.editor, 'project_folder', None)
        backups = list_beatmap_backups(project_folder, difficulty) if project_folder and difficulty else []
        duplicate_labels = {}
        for backup_path in backups:
            base_label = format_beatmap_backup_timestamp(backup_path)
            duplicate_labels[base_label] = duplicate_labels.get(base_label, 0) + 1
            label = base_label
            if duplicate_labels[base_label] > 1:
                label = f"{base_label} ({duplicate_labels[base_label]})"
            self.combo_backup.addItem(label, str(backup_path))
        self.combo_backup.blockSignals(False)
        self.update_apply_state()

    def update_apply_state(self):
        self.btn_apply.setEnabled(bool(self.combo_backup.currentData()))

    def apply_backup(self):
        difficulty = self.combo_difficulty.currentText()
        backup_value = self.combo_backup.currentData()
        if not difficulty or not backup_value:
            return
        host = self.parentWidget()
        confirmation = BackupRestoreConfirmationDialog(difficulty, Path(backup_value), host)
        host.present(
            confirmation,
            lambda result: self.finish_backup_confirmation(result, difficulty, Path(backup_value)),
        )

    def finish_backup_confirmation(self, result, difficulty, backup_path):
        if result != QDialog.DialogCode.Accepted:
            return
        success, error = self.editor.restore_beatmap_backup(difficulty, backup_path)
        host = self.parentWidget()
        if not success:
            host.present(EmbeddedNoticeDialog('Backup Restore Failed', error, host))
            return
        host.present(BackupRestoreSuccessDialog(difficulty, host), lambda result: self.accept())

class ResourcesWindow(QDialog):
    def reject(self):
        if self is getattr(self.editor, '_flyout_panel', None):
            self.editor.close_flyout()
            return
        super().reject()

    def paintEvent(self, event):
        if self.objectName() == "EmbeddedFlyout":
            paint_embedded_flyout(self, self.editor.ui_brightness, self.editor.global_scale)
        else:
            super().paintEvent(event)

    def sync_display_style(self):
        b = self.editor.ui_brightness if hasattr(self.editor, 'ui_brightness') else 60
        scale = self.editor.global_scale if hasattr(self.editor, 'global_scale') else 1.0
        style_key = (scale, b, ACCENT_COLOR)
        if getattr(self, '_shown_style_key', None) != style_key:
            self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, scale, b))
            self.resource_title_label.setStyleSheet(scale_stylesheet_dimensions("font-size: 14pt; font-weight: 600; padding: 2px 4px;", scale))
            apply_layout_scale(self, scale)
            self.apply_resource_styles()
            self._shown_style_key = style_key

    def showEvent(self, event):
        self.sync_display_style()
        self.update_video_state()
        self.update_preview_time_state()
        self.connect_preview_time_updates()
        if hasattr(super(), "showEvent"):
            super().showEvent(event)
        self.reset_action_hover_states()
        if not getattr(self, '_shadows_applied', False):
            apply_shadows_to_container(self)
            self._shadows_applied = True

    def reset_action_hover_states(self):
        cursor = __import__("PyQt6.QtGui", fromlist=["QCursor"]).QCursor.pos()
        for button in (
            self.btn_video_configuration,
            self.btn_reset_video,
            self.btn_backups,
            self.btn_set_preview_time,
        ):
            if hasattr(button, "_hover_progress"):
                hovered = button.isEnabled() and button.rect().contains(
                    button.mapFromGlobal(cursor)
                )
                button._hover_progress = 1.0 if hovered else 0.0
                button._hover_target = button._hover_progress
                button._action_pulse = 0.0
                button.update()

    def get_group_style(self):
        brightness = getattr(self.editor, 'ui_brightness', 60)
        panel_value = max(0, brightness - 26)
        panel_color = f"#{panel_value:02x}{panel_value:02x}{panel_value:02x}"
        style = (
            f"QGroupBox {{ background-color: {panel_color}; margin-top: 15px; font-weight: bold; border: none; border-radius: 10px; }}"
            f"QGroupBox::title {{ background-color: {panel_color}; font-size: 24pt; subcontrol-origin: margin; left: 10px; padding: 2px 5px; border-radius: 4px; }}"
        )
        return scale_stylesheet_dimensions(style, getattr(self.editor, 'global_scale', 1.0))

    def apply_resource_styles(self):
        brightness = getattr(self.editor, 'ui_brightness', 60)
        background_value = max(0, brightness - 30)
        background_color = f"#{background_value:02x}{background_value:02x}{background_value:02x}"
        if hasattr(self, 'content_widget'):
            self.content_widget.setStyleSheet(scale_stylesheet_dimensions(
                f"QWidget#ResourcesContent {{ background-color: {background_color}; border-radius: 12px; }}",
                getattr(self.editor, 'global_scale', 1.0),
            ))
        group_style = self.get_group_style()
        for group in getattr(self, 'resource_groups', []):
            group.setStyleSheet(group_style)

    def __init__(self, editor, audio_label, cover_label, video_label, embedded=False):
        super().__init__(editor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if embedded:
            self.setObjectName("EmbeddedFlyout")
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.editor = editor
        self.setWindowTitle("Map Resources")
        self.setModal(False)
        self.video_label = video_label
        self.preview_time_timer = QTimer(self)
        self.preview_time_timer.setInterval(250)
        self.preview_time_timer.timeout.connect(self.update_preview_time_state)

        b = self.editor.ui_brightness if hasattr(self.editor, 'ui_brightness') else 60
        scale = self.editor.global_scale if hasattr(self.editor, 'global_scale') else 1.0
        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, scale, b))

        main_layout = QVBoxLayout(self)
        self.resource_title_label = QLabel("Resources")
        main_layout.addWidget(self.resource_title_label)
        self.content_widget = QWidget()
        self.content_widget.setObjectName("ResourcesContent")
        content_layout = QVBoxLayout(self.content_widget)

        self.audio_group = QGroupBox("Audio")
        audio_inner = QVBoxLayout()
        audio_inner.setContentsMargins(10, 5, 10, 10)
        audio_inner.addWidget(audio_label)
        preview_time_row = QHBoxLayout()
        self.lbl_preview_time_title = QLabel("Preview Time")
        self.lbl_preview_time_value = QLabel("Not Set")
        self.lbl_preview_time_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        preview_time_row.addWidget(self.lbl_preview_time_title)
        preview_time_row.addStretch()
        preview_time_row.addWidget(self.lbl_preview_time_value)
        audio_inner.addLayout(preview_time_row)
        self.btn_set_preview_time = HoverButton("Set Preview Time To 0:00")
        self.btn_set_preview_time.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_set_preview_time.clicked.connect(self.set_preview_time)
        audio_inner.addWidget(self.btn_set_preview_time)
        self.audio_group.setLayout(audio_inner)
        content_layout.addWidget(self.audio_group)

        self.cover_group = QGroupBox("Cover Art")
        cover_inner = QVBoxLayout()
        cover_inner.setContentsMargins(10, 5, 10, 10)
        cover_inner.addWidget(cover_label)
        self.cover_group.setLayout(cover_inner)
        content_layout.addWidget(self.cover_group)

        self.video_group = QGroupBox("Video Background")
        video_inner = QVBoxLayout()
        video_inner.setContentsMargins(10, 5, 10, 10)
        video_inner.addWidget(video_label)
        self.btn_video_configuration = HoverButton("Video Configuration")
        self.btn_video_configuration.setToolTip("Configure video preview, offset and compression")
        self.btn_video_configuration.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_video_configuration.clicked.connect(self.open_video_configuration)
        video_inner.addWidget(self.btn_video_configuration)
        self.btn_reset_video = HoverButton("Reset Video")
        self.btn_reset_video.setToolTip("Remove currently selected video")
        self.btn_reset_video.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_reset_video.clicked.connect(self.reset_video)
        video_inner.addWidget(self.btn_reset_video)
        self.video_group.setLayout(video_inner)
        content_layout.addWidget(self.video_group)

        self.backups_group = QGroupBox("Backups")
        backups_layout = QVBoxLayout()
        backups_layout.setContentsMargins(10, 5, 10, 10)
        self.btn_backups = HoverButton("Restore From Backup")
        self.btn_backups.setToolTip("Browse and restore saved beatmap versions")
        self.btn_backups.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_backups.clicked.connect(self.open_backups)
        backups_layout.addWidget(self.btn_backups)
        self.backups_group.setLayout(backups_layout)
        content_layout.addWidget(self.backups_group)

        self.resource_groups = [
            self.audio_group,
            self.cover_group,
            self.video_group,
            self.backups_group,
        ]
        self.apply_resource_styles()
        self.update_video_state()
        self.update_preview_time_state()
        scroll_area = SmoothScrollArea()
        self.resource_scroll_area = scroll_area
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(self.content_widget)
        main_layout.addWidget(scroll_area)

        scale = widget_global_scale(self)
        apply_layout_scale(self, scale)
        self.adjustSize()
        if not embedded:
            self.setFixedSize(max(225, int(round(450 * scale))), self.sizeHint().height())

    def connect_preview_time_updates(self):
        if self.isVisible():
            self.preview_time_timer.start()

    def disconnect_preview_time_updates(self):
        self.preview_time_timer.stop()

    def preview_time_seconds(self):
        chart = getattr(self.editor, "current_chart", None)
        start_screen = getattr(self.editor, "start_screen", None)
        if not chart or (start_screen is not None and start_screen.isVisible()):
            return None
        value = getattr(chart.metadata, "PreviewTime", None)
        if isinstance(value, bool):
            return None
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(numeric) or numeric < 0 or not numeric.is_integer():
            return None
        seconds = int(numeric)
        duration = float(getattr(chart.metadata, "ActualAudioLength", 0.0) or 0.0)
        if math.isfinite(duration) and duration > 0 and seconds > int(duration):
            return None
        return seconds

    def current_playhead_seconds(self):
        chart = getattr(self.editor, "current_chart", None)
        timeline = getattr(self.editor, "timeline", None)
        start_screen = getattr(self.editor, "start_screen", None)
        if not chart or not timeline or (start_screen is not None and start_screen.isVisible()):
            return None
        try:
            audio_ms = float(timeline.visual_to_audio_ms(timeline.current_time))
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(audio_ms):
            return None
        seconds = max(0, int(audio_ms / 1000.0))
        duration = float(getattr(chart.metadata, "ActualAudioLength", 0.0) or 0.0)
        if math.isfinite(duration) and duration > 0:
            seconds = min(seconds, int(duration))
        return seconds

    def format_preview_time(self, seconds):
        return format_editor_timestamp(
            seconds * 1000,
            force_hours=seconds >= 3600,
            pad_minutes=False,
        )

    def update_preview_time_state(self):
        saved_seconds = self.preview_time_seconds()
        saved_text = "Not Set" if saved_seconds is None else self.format_preview_time(saved_seconds)
        if self.lbl_preview_time_value.text() != saved_text:
            self.lbl_preview_time_value.setText(saved_text)
        playhead_seconds = self.current_playhead_seconds()
        enabled = playhead_seconds is not None
        if self.btn_set_preview_time.isEnabled() != enabled:
            self.btn_set_preview_time.setEnabled(enabled)
        button_text = (
            f"Set Preview Time To {self.format_preview_time(playhead_seconds)}"
            if playhead_seconds is not None
            else "Set Preview Time"
        )
        if self.btn_set_preview_time.text() != button_text:
            self.btn_set_preview_time.setText(button_text)

    def set_preview_time(self):
        chart = getattr(self.editor, "current_chart", None)
        seconds = self.current_playhead_seconds()
        if not chart or seconds is None:
            return
        if hasattr(self.editor, "set_project_preview_time"):
            self.editor.set_project_preview_time(seconds, persist=True)
        else:
            chart.metadata.PreviewTime = seconds
        self.update_preview_time_state()

    def hideEvent(self, event):
        clear_panel_reveal(self)
        self.disconnect_preview_time_updates()
        super().hideEvent(event)

    def open_backups(self):
        self.disconnect_preview_time_updates()
        host = EmbeddedPopupHost(self.editor.centralWidget(), return_focus=self)
        host.closed.connect(self.connect_preview_time_updates)
        host.present(BackupWindow(self.editor, host))

    def update_video_state(self):
        has_video = find_project_video(getattr(self.editor, "project_folder", None)) is not None
        self.btn_video_configuration.setEnabled(has_video)
        self.btn_reset_video.setEnabled(has_video)

    def open_video_configuration(self):
        self.editor.close_flyout(on_closed=self.editor.open_video_configuration)

    def reset_video(self):
        if not self.editor.project_folder:
            return
        removed = False
        controller = getattr(self.editor, "video_controller", None)
        if controller:
            controller.release()
        for name in ("video.mp4", "video.webm"):
            f = self.editor.project_folder / name
            if not f.exists():
                continue
            try:
                os.remove(f)
                removed = True
            except:
                pass
        cache_directory = self.editor.project_folder / "cbm_files"
        if cache_directory.is_dir():
            cache_paths = list(cache_directory.glob("video_preview_720_*.mp4"))
            cache_paths.append(cache_directory / "previewcache.mp4")
            for cache_path in cache_paths:
                try:
                    if cache_path.is_file():
                        cache_path.unlink()
                except OSError:
                    pass
        if removed:
            self.video_label.set_empty()
        self.update_video_state()

